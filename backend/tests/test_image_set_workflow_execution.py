from __future__ import annotations

import json
from datetime import timedelta

import pytest
from sqlalchemy import select
from test_image_set_analysis import client as execution_client  # noqa: F401
from test_image_set_analysis import count_calls, run_local, run_model, stages
from test_image_set_workflow_persistence import context, draft_url, patch, ready, ref, wh
from test_image_sets import png

from productflow_backend.application.execution.recovery import scan_deadlines
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionEvent,
    ExecutionOperation,
    ExecutionStage,
    ModelCall,
    OutboxEvent,
)
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.model_gateway import UnknownProviderOutcome
from productflow_backend.infrastructure.text.image_set_analysis import ImageSetAnalysisTransport


@pytest.fixture()
def client(execution_client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("IMAGE_SET_REFERENCE_WORKFLOW_ENABLED", "true")
    get_settings.cache_clear()
    yield execution_client


def setup(client, index=0):
    root = ready(client)
    ctx = context(client, root)
    url = draft_url(root, ctx, index)
    reference = ref(client, root, png(40, 50)).json()
    saved = patch(client, url, client.get(url).json(), reference_asset_id=reference["id"])
    assert saved.status_code == 200, saved.text
    return root, ctx, url, saved.json()


def submit(client, url, draft, headers=None, **extra):
    return client.post(
        url.removesuffix("/draft") + "/analyses",
        headers=headers or wh(client),
        json={
            "expected_draft_id": draft["id"],
            "expected_draft_version": draft["row_version"],
            **extra,
        },
    )


def operation(client, root, identifier):
    response = client.get(f"/api/image-sets/{root['id']}/workflow-operations/{identifier}")
    assert response.status_code == 200, response.text
    return response.json()["operation"]


def act(client, root, identifier, action, **extra):
    current = operation(client, root, identifier)
    return client.post(
        f"/api/image-sets/{root['id']}/workflow-operations/{identifier}/{action}",
        headers=wh(client),
        json={"expected_operation_version": current["row_version"], **extra},
    )


def history(client, url):
    response = client.get(url.removesuffix("/draft") + "/prompt-versions")
    assert response.status_code == 200, response.text
    return response.json()


def test_two_slots_execute_without_root_pointers_and_delivery_is_idempotent(client):
    root, ctx, url, draft = setup(client)
    key = wh(client)
    first = submit(client, url, draft, key)
    assert first.status_code == 202, first.text
    assert submit(client, url, draft, key).json() == first.json()
    assert submit(client, url, draft).status_code == 409
    other_url = draft_url(root, ctx, 1)
    other = patch(
        client, other_url, client.get(other_url).json(), reference_asset_id=draft["reference_asset_id"]
    ).json()
    second = submit(client, other_url, other)
    assert second.status_code == 202, second.text
    assert count_calls() == 0
    before = client.get(f"/api/image-sets/{root['id']}").json()
    assert before["active_analysis_operation_id"] is before["active_planning_operation_id"] is None
    assert client.get(f"/api/image-sets/{root['id']}/status").json()["operation"] is None
    for response in (first, second):
        identifier = response.json()["operation_id"]
        with get_session_factory()() as session:
            row = session.get(ExecutionOperation, identifier)
            assert row.image_set_generation_id is None and row.image_set_context_id == ctx["id"]
            stage = stages(identifier, "model_text")[0]
            assert session.scalar(select(OutboxEvent.id).where(OutboxEvent.stage_id == stage.id))
        run_model(identifier)
        run_model(identifier)
        run_local(identifier)
        run_local(identifier)
        assert operation(client, root, identifier)["state"] == "succeeded"
    assert count_calls() == 2
    assert client.get(f"/api/image-sets/{root['id']}").json() == before
    assert client.get(url).json() == draft
    assert len(history(client, url)) == len(history(client, other_url)) == 1
    status = client.get(f"/api/image-sets/{root['id']}/workflow-contexts/{ctx['id']}/status")
    assert status.status_code == 200, status.text
    data = status.json()
    assert data["items"][0]["artifact_revision"] == 1
    assert data["items"][0]["preparation"]["state"] == "succeeded"
    assert not any(key in json.dumps(data) for key in ("visual_prompt", "normalized_path", "provider", "result_json"))
    with get_session_factory()() as session:
        assert set(session.scalars(select(ExecutionArtifact.asset_kind))) == {"workflow_reference_analysis"}


def test_changed_draft_keeps_only_historical_candidate(client):
    root, _, url, draft = setup(client)
    identifier = submit(client, url, draft).json()["operation_id"]
    changed = patch(client, url, draft, copy="后来保存的文字", reference_asset_id=None).json()
    run_model(identifier)
    run_local(identifier)
    assert client.get(url).json() == changed
    assert history(client, url)[0]["operation_id"] == identifier
    with get_session_factory()() as session:
        event = session.scalar(
            select(ExecutionEvent).where(ExecutionEvent.dedupe_key == f"workflow-result:{identifier}")
        )
        assert event.event_type == "workflow_result_historical"


def test_cancel_before_send_and_late_received_result_are_separate(client):
    root, _, url, draft = setup(client)
    cancelled_id = submit(client, url, draft).json()["operation_id"]
    assert act(client, root, cancelled_id, "cancel").status_code == 200
    run_model(cancelled_id)
    assert count_calls() == 0
    identifier = submit(client, url, draft).json()["operation_id"]

    class Late:
        def send(self, permit):
            assert act(client, root, identifier, "cancel").status_code == 200
            from productflow_backend.infrastructure.text.image_set_workflow import ImageSetWorkflowTransport

            return ImageSetWorkflowTransport.mock_result(permit)

    run_model(identifier, Late())
    run_local(identifier)
    assert operation(client, root, identifier)["state"] == "cancelled"
    assert len(history(client, url)) == 1 and client.get(url).json() == draft
    assert count_calls() == 1
    assert act(client, root, identifier, "retry").status_code == 409


def test_unknown_is_never_resent_and_retry_requires_closed_wait(client):
    root, _, url, draft = setup(client)
    identifier = submit(client, url, draft).json()["operation_id"]

    class Unknown:
        def send(self, permit):
            raise UnknownProviderOutcome("injected")

    run_model(identifier, Unknown())
    run_model(identifier)
    scan_deadlines(source_kind="image_set")
    assert count_calls() == 1 and operation(client, root, identifier)["state"] == "unknown"
    assert act(client, root, identifier, "retry", acknowledge_possible_duplicate_charge=True).status_code == 409
    assert act(client, root, identifier, "close-wait").status_code == 200
    assert act(client, root, identifier, "retry").status_code == 409
    retried = act(client, root, identifier, "retry", acknowledge_possible_duplicate_charge=True)
    assert retried.status_code == 202, retried.text
    new_id = retried.json()["operation_id"]
    run_model(new_id)
    run_local(new_id)
    assert count_calls() == 2
    with get_session_factory()() as session:
        previous = session.scalar(select(ExecutionAttempt).where(ExecutionAttempt.operation_id == identifier))
        current = session.scalar(select(ExecutionAttempt).where(ExecutionAttempt.operation_id == new_id))
        assert current.previous_attempt_id == previous.id and previous.initial_outcome == "unknown"


def test_closed_unknown_admission_tracks_older_requests_after_input_changes(client):
    root, ctx, url, draft = setup(client)
    identifier = submit(client, url, draft).json()["operation_id"]

    class Unknown:
        def send(self, permit):
            raise UnknownProviderOutcome("injected")

    def admission():
        response = client.get(f"/api/image-sets/{root['id']}/workflow-contexts/{ctx['id']}/status")
        assert response.status_code == 200, response.text
        return response.json()["items"][0]["preparation_admission"]

    run_model(identifier, Unknown())
    assert not admission()["can_submit"]
    assert act(client, root, identifier, "close-wait").status_code == 200
    changed = patch(client, url, draft, copy="关闭等待后修改输入").json()
    assert admission() == {"can_submit": True, "requires_acknowledgement": True}
    assert "retry" not in operation(client, root, identifier)["allowed_actions"]
    assert submit(client, url, changed).status_code == 409
    key = wh(client)
    accepted = submit(client, url, changed, key, acknowledge_possible_duplicate_charge=True)
    assert accepted.status_code == 202, accepted.text
    assert submit(client, url, changed, key, acknowledge_possible_duplicate_charge=True).json() == accepted.json()
    new_id = accepted.json()["operation_id"]
    run_model(new_id)
    run_model(new_id)
    run_local(new_id)
    assert count_calls() == 2
    assert admission() == {"can_submit": True, "requires_acknowledgement": True}
    assert operation(client, root, identifier)["state"] == "unknown"


def test_disabled_workflow_preserves_receipt_and_accepted_execution(client, monkeypatch):
    root, _, url, draft = setup(client)
    key = wh(client)
    accepted = submit(client, url, draft, key)
    identifier = accepted.json()["operation_id"]
    monkeypatch.setenv("IMAGE_SET_REFERENCE_WORKFLOW_ENABLED", "false")
    get_settings.cache_clear()
    assert submit(client, url, draft, key).json() == accepted.json()
    assert submit(client, url, draft).status_code == 403
    run_model(identifier)
    run_local(identifier)
    assert operation(client, root, identifier)["state"] == "succeeded" and count_calls() == 1


def test_invalid_received_result_preserves_raw_response_and_cost_ledger(client):
    root, _, url, draft = setup(client)
    identifier = submit(client, url, draft).json()["operation_id"]

    class Invalid:
        def send(self, permit):
            return ImageSetAnalysisTransport.mock_response(permit, {"unexpected": "invalid"})

    run_model(identifier, Invalid())
    run_local(identifier)
    run_model(identifier)
    assert operation(client, root, identifier)["state"] == "failed" and count_calls() == 1
    assert not history(client, url) and client.get(url).json() == draft
    with get_session_factory()() as session:
        assert session.scalar(select(ModelCall)).response_hash
        assert session.scalar(select(ExecutionArtifact)).availability == "available"


def test_expired_claim_can_recover_but_dispatch_intent_never_redelivers_model(client):
    from productflow_backend.application.execution.dispatch import authorize_dispatch, claim_stage

    root, _, url, draft = setup(client)
    identifier = submit(client, url, draft).json()["operation_id"]
    stage = stages(identifier, "model_text")[0]
    settings = get_settings()
    assert claim_stage(stage.id, 1, settings.execution_environment_id, settings.execution_release_id)
    with get_session_factory()() as session, session.begin():
        row = session.get(ExecutionStage, stage.id)
        row.claim_deadline_at = utcnow() - timedelta(seconds=1)
    scan_deadlines(source_kind="image_set")
    recovered = stages(identifier, "model_text")[0]
    token = claim_stage(
        stage.id, recovered.schedule_generation, settings.execution_environment_id, settings.execution_release_id
    )
    assert token and authorize_dispatch(stage.id, token)
    with get_session_factory()() as session, session.begin():
        session.get(ExecutionStage, stage.id).deadline_at = utcnow() - timedelta(seconds=1)
        session.scalar(select(ModelCall).where(ModelCall.stage_id == stage.id)).wait_deadline_at = utcnow() - timedelta(
            seconds=1
        )
    scan_deadlines(source_kind="image_set")
    run_model(identifier)
    assert operation(client, root, identifier)["state"] == "unknown" and count_calls() == 1


def test_failed_retry_still_requires_earlier_unknown_acknowledgement(client):
    root, _, url, draft = setup(client)

    class Lost:
        def send(self, permit):
            raise UnknownProviderOutcome("injected")

    class Invalid:
        def send(self, permit):
            return ImageSetAnalysisTransport.mock_response(permit, {"invalid": True})

    original = submit(client, url, draft).json()["operation_id"]
    run_model(original, Lost())
    assert act(client, root, original, "close-wait").status_code == 200
    second = submit(client, url, draft, acknowledge_possible_duplicate_charge=True).json()["operation_id"]
    run_model(second, Invalid())
    run_local(second)
    assert operation(client, root, second)["state"] == "failed"
    assert act(client, root, second, "retry").status_code == 409
    accepted = act(client, root, second, "retry", acknowledge_possible_duplicate_charge=True)
    assert accepted.status_code == 202 and accepted.json()["operation"]["parent_operation_id"] == second
    run_model(accepted.json()["operation_id"])
    assert count_calls() == 3
