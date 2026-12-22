from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select
from test_image_set_analysis import count_calls, run_local, run_model
from test_image_set_workflow_execution import act, history, operation, setup, submit
from test_image_set_workflow_execution import client as client
from test_image_set_workflow_execution import execution_client as execution_client
from test_image_set_workflow_persistence import draft_url, wh
from workflow_execution_fixtures import native_history

from productflow_backend.application.execution.recovery import scan_deadlines
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.execution_models import ExecutionAttempt, ModelCall
from productflow_backend.infrastructure.db.image_set_result_models import ImageSetImageRevisionDraft
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.storage import LocalStorage


def sources(client):
    root, ctx, url, draft = setup(client)
    with get_session_factory()() as session, session.begin():
        composite_id, revision_id = native_history(session, ctx["id"], draft["id"])
    return root, ctx, url, client.get(url).json(), composite_id, revision_id


def rewrite(client, root, draft, revision_id):
    return client.post(
        f"/api/image-sets/{root['id']}/image-revisions/{revision_id}/prompt-rewrites",
        headers=wh(client),
        json={
            "expected_draft_id": draft["id"],
            "expected_draft_version": draft["row_version"],
            "expected_revision_version": 1,
        },
    )


def review(client, root, composite_id):
    return client.post(f"/api/image-sets/{root['id']}/composites/{composite_id}/reviews", headers=wh(client), json={})


def test_rewrite_preparation_and_exact_version_review_have_independent_scopes(client):
    root, _, url, draft, composite_id, revision_id = sources(client)
    rewritten = rewrite(client, root, draft, revision_id)
    assert rewritten.status_code == 202, rewritten.text
    assert submit(client, url, draft).status_code == 409
    checked = review(client, root, composite_id)
    assert checked.status_code == 202, checked.text
    assert review(client, root, composite_id).status_code == 409
    for response in (rewritten, checked):
        identifier = response.json()["operation_id"]
        run_model(identifier)
        run_local(identifier)
        assert operation(client, root, identifier)["state"] == "succeeded"
    assert count_calls() == 2
    candidates = history(client, url)
    assert candidates[0]["source"] == "prompt_rewrite" and candidates[0]["revision_draft_id"] == revision_id
    reports = client.get(f"/api/image-sets/{root['id']}/composites/{composite_id}/reviews").json()
    assert reports[0]["document"]["composite_id"] == composite_id
    assert reports[0]["document"]["items"][0]["status"] == "unverifiable"
    with get_session_factory()() as session:
        revision = session.get(ImageSetImageRevisionDraft, revision_id)
        assert revision.row_version == 1 and revision.prompt == "已有修改提示词"
        assert all(call.modality == "text" for call in session.scalars(select(ModelCall)))


def test_stale_rewrite_and_other_composite_review_cannot_overwrite_sources(client):
    from uuid import uuid4

    from productflow_backend.infrastructure.text.image_set_analysis import ImageSetAnalysisTransport

    root, _, url, draft, composite_id, revision_id = sources(client)
    rewritten = rewrite(client, root, draft, revision_id).json()["operation_id"]
    with get_session_factory()() as session, session.begin():
        revision = session.get(ImageSetImageRevisionDraft, revision_id)
        revision.natural_language_feedback, revision.row_version = "后来修改的要求", 2
    run_model(rewritten)
    run_local(rewritten)
    assert operation(client, root, rewritten)["state"] == "succeeded"
    with get_session_factory()() as session:
        assert session.get(ImageSetImageRevisionDraft, revision_id).natural_language_feedback == "后来修改的要求"
    identifier = review(client, root, composite_id).json()["operation_id"]

    class WrongComposite:
        def send(self, permit):
            return ImageSetAnalysisTransport.mock_response(
                permit,
                {
                    "composite_id": str(uuid4()),
                    "items": [
                        {"category": "text", "status": "passed", "evidence": "not this image", "suggestion": ""},
                    ],
                },
            )

    run_model(identifier, WrongComposite())
    run_local(identifier)
    assert operation(client, root, identifier)["state"] == "failed"
    assert client.get(f"/api/image-sets/{root['id']}/composites/{composite_id}/reviews").json() == []
    assert count_calls() == 2 and client.get(url).json() == draft


@pytest.mark.parametrize("end", [False, True])
def test_local_storage_recovery_retains_attempt_and_never_calls_model(client, monkeypatch, end):
    root, _, url, draft = setup(client)
    identifier = submit(client, url, draft).json()["operation_id"]
    run_model(identifier)
    with get_session_factory()() as session:
        attempt_id = session.scalar(select(ExecutionAttempt.id).where(ExecutionAttempt.operation_id == identifier))
    original = LocalStorage.save_execution_bytes

    def fail(self, path, content):
        if path.startswith("artifacts/"):
            raise OSError("synthetic disk unavailable")
        return original(self, path, content)

    monkeypatch.setattr(LocalStorage, "save_execution_bytes", fail)
    run_local(identifier)
    scan_deadlines(utcnow() + timedelta(hours=1), source_kind="image_set")
    assert operation(client, root, identifier)["state"] == "awaiting_local_decision"
    monkeypatch.setattr(LocalStorage, "save_execution_bytes", original)
    monkeypatch.setattr(get_settings(), "image_set_reference_workflow_enabled", False)
    response = act(client, root, identifier, "end-local" if end else "resume-local")
    assert response.status_code == 200, response.text
    run_local(identifier)
    assert operation(client, root, identifier)["state"] == ("failed" if end else "succeeded")
    assert count_calls() == 1
    with get_session_factory()() as session:
        assert (
            session.scalar(select(ExecutionAttempt.id).where(ExecutionAttempt.operation_id == identifier)) == attempt_id
        )
    assert len(history(client, url)) == (0 if end else 1)


def real_text_binding(monkeypatch, limit):
    from productflow_backend.infrastructure.db.models import ProviderBinding, ProviderProfile

    monkeypatch.setattr(get_settings(), "execution_stub_only", False)
    monkeypatch.setattr(get_settings(), "image_set_real_request_limit", limit)
    with get_session_factory()() as session, session.begin():
        profile = ProviderProfile(
            name="mock transport quota",
            api_key="not-a-real-key",
            capabilities_json=["text_responses"],
            default_models_json={},
        )
        session.add(profile)
        session.flush()
        binding = session.scalar(select(ProviderBinding).where(ProviderBinding.purpose == "text"))
        binding.provider_kind, binding.provider_profile_id = "openai", profile.id


@pytest.mark.parametrize("task", ["analysis", "rewrite", "review"])
def test_cancelled_unknown_requires_acknowledgement_only_in_its_scope(client, monkeypatch, task):
    from test_image_set_reference_generation import execution_ids

    root, ctx, url, draft, composite, revision = sources(client)
    real_text_binding(monkeypatch, 3)
    prefix = f"/api/image-sets/{root['id']}"
    path = url.removesuffix("/draft") + "/analyses"
    payload = {"expected_draft_id": draft["id"], "expected_draft_version": draft["row_version"]}
    if task == "rewrite":
        path = f"{prefix}/image-revisions/{revision}/prompt-rewrites"
        payload["expected_revision_version"] = 1
    if task == "review":
        path, payload = f"{prefix}/composites/{composite}/reviews", {}

    class Lost:
        def send(self, permit):
            raise TimeoutError("injected")

    first = client.post(path, headers=wh(client), json=payload)
    assert first.status_code == 202, first.text
    original = first.json()["operation_id"]
    run_model(original, Lost())
    assert act(client, root, original, "cancel").status_code == 200
    item = client.get(f"{prefix}/workflow-contexts/{ctx['id']}/status").json()["items"][0]
    risk = {"can_submit": True, "requires_acknowledgement": True}
    safe = {"can_submit": True, "requires_acknowledgement": False}
    assert item["preparation_admission"] == item["rewrite_admission"] == (safe if task == "review" else risk)
    check = client.get(f"{prefix}/composites/{composite}/review-status").json()
    assert check["admission"] == (risk if task == "review" else safe)
    before = execution_ids()
    assert client.post(path, headers=wh(client), json=payload).status_code == 409
    assert execution_ids() == before
    key = wh(client)
    payload["acknowledge_possible_duplicate_charge"] = True
    accepted = client.post(path, headers=key, json=payload)
    assert accepted.status_code == 202, accepted.text
    assert client.post(path, headers=key, json=payload).json() == accepted.json()
    for _ in range(2):
        run_model(accepted.json()["operation_id"], Lost())
    assert count_calls() == 2
    summary = operation(client, root, original)
    assert (summary["state"], summary["request_outcome"], summary["cost_state"]) == (
        "cancelled", "unknown", "unconfirmed"
    )


def test_quota_is_shared_across_slots_and_unknown_is_not_refunded(client, monkeypatch):
    real_text_binding(monkeypatch, 1)
    root, ctx, url, draft = setup(client)
    first = submit(client, url, draft).json()["operation_id"]
    other_url = draft_url(root, ctx, 1)
    from test_image_set_workflow_persistence import patch

    other = patch(
        client, other_url, client.get(other_url).json(), reference_asset_id=draft["reference_asset_id"]
    ).json()
    second = submit(client, other_url, other).json()["operation_id"]

    class Lost:
        def send(self, permit):
            raise TimeoutError("mock response lost")

    run_model(first, Lost())
    assert act(client, root, first, "cancel").status_code == 200
    run_model(second, Lost())
    assert operation(client, root, second)["state"] == "dispatch_blocked" and count_calls() == 1
    with get_session_factory()() as session:
        call = session.scalar(select(ModelCall))
        assert call.cost_state == "unconfirmed" and call.cost_actual is None


def test_worker_protocol_fences_legacy_messages_and_duplicate_delivery(client, monkeypatch):
    from productflow_backend.image_set_worker import execute
    from productflow_backend.infrastructure import outbox

    root, _, url, draft = setup(client)
    identifier = submit(client, url, draft).json()["operation_id"]
    messages = []

    class Broker:
        def enqueue(self, message):
            messages.append(message)

    monkeypatch.setattr(outbox, "execution_broker", lambda *args: Broker())
    assert outbox.publish_one(source_kind="image_set")
    original = messages[0].args
    assert original[-1] == "image-set-workflow-v1" and messages[0].options["max_retries"] == 0
    execute(*original[:-1], "image-sets-v1")
    assert count_calls() == 0
    execute(*original)
    execute(*original)
    run_local(identifier)
    assert count_calls() == 1 and operation(client, root, identifier)["state"] == "succeeded"
