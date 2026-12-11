from __future__ import annotations

import hashlib
import json
from datetime import timedelta

import pytest
from sqlalchemy import select
from test_image_set_analysis import count_calls, run_local, run_model
from test_image_set_generation import finish_image, round_detail, start
from test_image_set_generation_recovery import act
from test_image_set_image_revisions import confirm, revision
from test_image_set_native import native_ready as native_ready
from test_image_set_reference_plans import plan_action
from test_image_set_workflow_execution import client as client
from test_image_set_workflow_execution import execution_client as execution_client
from test_image_set_workflow_execution import setup, submit
from test_image_set_workflow_persistence import draft_url, patch, wh

from productflow_backend.application.execution.recovery import scan_deadlines
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.composition_models import CompositeVersion
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionOperation,
    ModelCall,
    OutboxEvent,
)
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGeneration
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.storage import LocalStorage


def confirmed(client, url, draft):
    response = patch(client, url, draft, copy="", visual_prompt="商品居中，暖色背景，保留商品结构。")
    assert response.status_code == 200, response.text
    saved = response.json()
    response = plan_action(client, url, saved, saved["selected_prompt_version_id"], "plan-confirmations")
    assert response.status_code == 200, response.text
    return response.json()


def inputs(ctx, draft):
    return {"expected_draft_id": draft["id"], "expected_row_version": draft["row_version"],
            "expected_input_sha256": draft["input_sha256"], "prompt_version_id": draft["confirmed_prompt_version_id"],
            "selected_asset_ids": [ctx["snapshot"]["product_assets"][0]["asset_id"]]}


def preflight(client, ctx, url, draft):
    payload = inputs(ctx, draft)
    response = client.post(url.removesuffix("/draft") + "/generation/preflight", headers=wh(client), json=payload)
    assert response.status_code == 200, response.text
    return {**payload, "preflight_sha256": response.json()["input_sha256"]}, response.json()


def generate(client, url, payload, headers=None):
    return client.post(url.removesuffix("/draft") + "/generation/confirm", headers=headers or wh(client), json=payload)


def test_first_slot_then_other_slot_share_round_and_native_download_without_target(client):
    root, ctx, url, draft = setup(client)
    draft = confirmed(client, url, draft)
    payload, preview = preflight(client, ctx, url, draft)
    assert preview["compiler_version"] == "reference_rebuild_v1" and preview["copy"] == ""
    assert preview["image_count"] == 1 and preview["images"][0]["primary"]
    assert preview["images"][0]["byte_size"] == preview["image_total_bytes"] > 0
    assert count_calls() == 0
    key = wh(client)
    response = generate(client, url, payload, key)
    assert response.status_code == 202, response.text
    accepted = response.json()
    assert generate(client, url, payload, key).json() == accepted
    assert generate(client, url, payload).status_code == 409
    generation = accepted["generation"]
    assert generation["plan_version_id"] is None and generation["context_id"] == ctx["id"]
    assert generation["workflow_mode"] == "reference_guided"
    assert len([p for p in generation["items"] if p["operation"]]) == 1
    assert len(generation["items"]) == len(ctx["snapshot"]["items"])
    with get_session_factory()() as session:
        snapshot = session.get(ExecutionOperation, accepted["operation_id"]).input_snapshot_json
        assert snapshot["base_prompt"] == preview["compiled_prompt"]
        assert [a["id"] for a in snapshot["assets"]] == payload["selected_asset_ids"]
        assert draft["reference_asset_id"] not in [a["id"] for a in snapshot["assets"]]
        assert "style_brief" not in snapshot and "composition" not in snapshot
    other_url = draft_url(root, ctx, 1)
    other = patch(client, other_url, client.get(other_url).json(),
                  reference_asset_id=draft["reference_asset_id"]).json()
    analysis = submit(client, other_url, other)
    assert analysis.status_code == 202, analysis.text
    run_model(analysis.json()["operation_id"])
    run_local(analysis.json()["operation_id"])
    other = confirmed(client, other_url, other)
    second_payload, _ = preflight(client, ctx, other_url, other)
    second = generate(client, other_url, second_payload)
    assert second.status_code == 202, second.text
    assert second.json()["generation"]["id"] == generation["id"]
    assert count_calls() == 1
    finish_image(accepted["operation_id"])
    finish_image(accepted["operation_id"])
    result = round_detail(client, root, generation)
    first = next(item for item in result["items"] if item["id"] == accepted["generation_item_id"])
    composite = first["composite"]
    assert composite["render_mode"] == "native" and composite["feedback"] == "undecided"
    assert composite["copy"] == "" and first["current_composite"] is None
    image = client.get(composite["download_url"])
    assert image.status_code == 200 and hashlib.sha256(image.content).hexdigest() == composite["sha256"]
    assert client.get(composite["preview_url"]).content == image.content
    assert count_calls() == 2
    assert client.get(f"/api/image-sets/{root['id']}/generations").json()[0]["plan_version_id"] is None


@pytest.mark.parametrize("change", ["draft", "reference", "provider", "selection", "digest"])
def test_stale_preflight_never_enqueues(client, monkeypatch, change):
    _, ctx, url, draft = setup(client)
    draft = confirmed(client, url, draft)
    payload, _ = preflight(client, ctx, url, draft)
    if change == "draft":
        patch(client, url, draft, copy="后来修改")
    elif change == "reference":
        patch(client, url, draft, reference_asset_id=None)
    elif change == "provider":
        monkeypatch.setattr(get_settings(), "image_set_generation_timeout_seconds", 99)
    elif change == "selection":
        payload["selected_asset_ids"] = [draft["reference_asset_id"]]
    else:
        payload["preflight_sha256"] = "0" * 64
    response = generate(client, url, payload)
    assert response.status_code == 409, response.text
    with get_session_factory()() as session:
        assert session.scalar(select(ExecutionOperation.id)) is None
    assert count_calls() == 0


def test_feature_disable_replay_and_legacy_slot_paths_cannot_bypass_confirmation(client, monkeypatch):
    root, ctx, url, draft = setup(client)
    draft = confirmed(client, url, draft)
    payload, _ = preflight(client, ctx, url, draft)
    key = wh(client)
    response = generate(client, url, payload, key)
    assert response.status_code == 202, response.text
    receipt = response.json()
    pending = next(p for p in receipt["generation"]["items"] if not p["operation"])
    path = f"/api/image-sets/{root['id']}/generations/{receipt['generation']['id']}/items/{pending['id']}"
    assert client.patch(path, headers=wh(client), json={"expected_item_version": pending["row_version"],
                        "copy": "", "prompt": "bypass"}).status_code == 409
    assert client.post(path + "/confirm", headers=wh(client),
                       json={"expected_item_version": pending["row_version"]}).status_code == 409
    monkeypatch.setattr(get_settings(), "image_set_reference_workflow_enabled", False)
    assert generate(client, url, payload, key).json() == receipt
    assert generate(client, url, payload).status_code == 403
    finish_image(receipt["operation_id"])
    assert count_calls() == 1
    assert round_detail(client, root, receipt["generation"])["items"][0]["composite"]


def execution_ids():
    with get_session_factory()() as session:
        return {model.__tablename__: set(session.scalars(select(model.id))) for model in (
            ImageSetGeneration, ExecutionOperation, ExecutionAttempt, OutboxEvent, ModelCall, CompositeVersion,
        )}


@pytest.mark.parametrize("cancelled", [False, True])
def test_disabled_reference_workflow_rejects_legacy_image_revision_without_new_execution(
    client, monkeypatch, cancelled,
):
    root, ctx, url, draft = setup(client)
    payload, _ = preflight(client, ctx, url, confirmed(client, url, draft))
    accepted = generate(client, url, payload).json()
    generation = accepted["generation"]
    finish_image(accepted["operation_id"])
    detail = round_detail(client, root, generation)
    source = detail["items"][0]["composite"]
    if cancelled:
        response = client.post(f"/api/image-sets/{root['id']}/generations/{generation['id']}/cancel",
                               headers=wh(client), json={"expected_generation_version": detail["row_version"]})
        assert response.status_code == 200, response.text
    monkeypatch.setattr(get_settings(), "image_set_reference_workflow_enabled", False)
    prefix, revision_draft = revision(client, root, source)
    before = execution_ids()
    history = round_detail(client, root, generation)
    response = confirm(client, prefix, revision_draft)
    assert response.status_code == 403, response.text
    assert response.json()["detail"] == "单图参考工作流尚未启用"
    assert execution_ids() == before
    assert client.get(prefix).json() == revision_draft
    assert round_detail(client, root, generation) == history
    assert count_calls() == 1


@pytest.mark.parametrize("cancelled", [False, True])
def test_disabled_reference_workflow_keeps_planned_image_revisions(client, native_ready, monkeypatch, cancelled):
    root = native_ready
    generation = start(client, root).json()
    assert generation["workflow_mode"] == "planned"
    finish_image(generation["items"][0]["operation"]["id"])
    detail = round_detail(client, root, generation)
    source = detail["items"][0]["composite"]
    if cancelled:
        response = client.post(f"/api/image-sets/{root['id']}/generations/{generation['id']}/cancel",
                               headers=wh(client), json={"expected_generation_version": detail["row_version"]})
        assert response.status_code == 200, response.text
    monkeypatch.setattr(get_settings(), "image_set_reference_workflow_enabled", False)
    prefix, draft = revision(client, root, source)
    calls = count_calls()
    response = confirm(client, prefix, draft)
    assert response.status_code == 202, response.text
    accepted = response.json()
    finish_image(accepted["operation_id"])
    finish_image(accepted["operation_id"])
    result = round_detail(client, root, {"id": accepted["generation_id"]})
    assert result["workflow_mode"] == "planned"
    assert result["items"][0]["composite"]["id"] != source["id"]
    assert result["items"][0]["current_composite"] is None
    assert count_calls() == calls + 1


def test_accepted_reference_revision_replays_and_recovers_locally_after_disable(client, monkeypatch):
    root, ctx, url, draft = setup(client)
    payload, _ = preflight(client, ctx, url, confirmed(client, url, draft))
    first = generate(client, url, payload).json()
    generation = first["generation"]
    finish_image(first["operation_id"])
    source = round_detail(client, root, generation)["items"][0]["composite"]
    prefix, revision_draft = revision(client, root, source)
    key = wh(client)
    response = confirm(client, prefix, revision_draft, headers=key)
    assert response.status_code == 202, response.text
    accepted = response.json()
    before = execution_ids()
    monkeypatch.setattr(get_settings(), "image_set_reference_workflow_enabled", False)
    replay = confirm(client, prefix, revision_draft, headers=key)
    assert replay.status_code == 202 and replay.json() == accepted
    assert execution_ids() == before and count_calls() == 1
    original = LocalStorage.save_execution_bytes

    def fail(self, path, content):
        if path.startswith("artifacts/"):
            raise OSError("synthetic disk unavailable")
        return original(self, path, content)

    monkeypatch.setattr(LocalStorage, "save_execution_bytes", fail)
    identifier = accepted["operation_id"]
    finish_image(identifier)
    scan_deadlines(utcnow() + timedelta(hours=1), source_kind="image_set")
    assert round_detail(client, root, generation)["items"][0]["operation"]["state"] == "awaiting_local_decision"
    assert count_calls() == 2
    attempts = execution_ids()["execution_attempts"]
    monkeypatch.setattr(LocalStorage, "save_execution_bytes", original)
    response = act(client, root, generation, 0, "resume-local")
    assert response.status_code == 200, response.text
    finish_image(identifier)
    finish_image(identifier)
    result = round_detail(client, root, generation)
    assert result["items"][0]["operation"]["id"] == identifier
    assert result["items"][0]["operation"]["state"] == "succeeded"
    assert result["items"][0]["composite"]["id"] != source["id"]
    assert result["items"][0]["current_composite"] is None
    assert execution_ids()["execution_attempts"] == attempts and count_calls() == 2


def test_confirm_requires_exact_version_and_readable_asset_bytes(client):
    from productflow_backend.infrastructure.db.image_set_models import ImageSetAsset
    from productflow_backend.infrastructure.storage import LocalStorage

    _, ctx, url, draft = setup(client)
    draft = confirmed(client, url, draft)
    payload, _ = preflight(client, ctx, url, draft)
    with get_session_factory()() as session:
        asset = session.get(ImageSetAsset, payload["selected_asset_ids"][0])
        path = LocalStorage().resolve(asset.normalized_path)
    path.write_bytes(b"explicit corrupted test fixture")
    response = generate(client, url, payload)
    assert response.status_code == 409, response.text
    assert count_calls() == 0
    assert "normalized_path" not in response.text


def test_cancelled_round_remains_readable_and_does_not_implicitly_restart(client):
    root, ctx, url, draft = setup(client)
    draft = confirmed(client, url, draft)
    payload, _ = preflight(client, ctx, url, draft)
    receipt = generate(client, url, payload).json()
    generation = receipt["generation"]
    response = client.post(f"/api/image-sets/{root['id']}/generations/{generation['id']}/cancel",
                           headers=wh(client), json={"expected_generation_version": generation["row_version"]})
    assert response.status_code == 200, response.text
    assert generate(client, url, payload).status_code == 409
    assert round_detail(client, root, generation)["state"] == "cancelled"
    assert count_calls() == 0
    assert "reference_guided" in json.dumps(response.json())


@pytest.mark.parametrize("limit", ["prompt", "size", "image_bytes", "request_bytes"])
def test_complete_compiled_request_limits_fail_before_admission(client, monkeypatch, limit):
    from productflow_backend.application.image_sets import reference_generation

    _, ctx, url, draft = setup(client)
    draft = confirmed(client, url, draft)
    original = reference_generation.snapshot_image_set_provider

    def limited(session):
        provider = original(session)
        if limit == "prompt":
            # The user's prompt fits; the complete compiler instructions do not.
            provider["prompt_max_length"] = len(draft["visual_prompt"]) + 1
        elif limit == "size":
            provider["allowed_sizes"] = ["1x1"]
        else:
            provider["limits"]["image_input_max_bytes" if limit == "image_bytes" else "image_request_max_bytes"] = 1
        return provider

    monkeypatch.setattr(reference_generation, "snapshot_image_set_provider", limited)
    payload = inputs(ctx, draft)
    result = client.post(url.removesuffix("/draft") + "/generation/preflight", headers=wh(client), json=payload)
    assert result.status_code == 409, result.text
    result = generate(client, url, {**payload, "preflight_sha256": "0" * 64})
    assert result.status_code == 409, result.text
    with get_session_factory()() as session:
        assert session.scalar(select(ExecutionOperation.id)) is None
    assert count_calls() == 0


@pytest.mark.parametrize("http_status", [200, 500])
def test_actual_images_sdk_payload_excludes_target_and_sends_once(client, monkeypatch, http_status):
    import base64
    from email import policy
    from email.parser import BytesParser

    import httpx
    from test_image_sets import png

    from productflow_backend.infrastructure.db.models import ProviderBinding, ProviderProfile
    from productflow_backend.infrastructure.storage import LocalStorage

    monkeypatch.setattr(get_settings(), "execution_stub_only", False)
    monkeypatch.setattr(get_settings(), "image_set_real_request_limit", 1)
    with get_session_factory()() as session, session.begin():
        profile = ProviderProfile(name="isolated Images SDK fixture", api_key="fixture-key-never-real",
                                  base_url="https://provider.invalid/v1", capabilities_json=["image_images"],
                                  default_models_json={"image_model": "fixture-image-model"})
        session.add(profile)
        session.flush()
        binding = session.scalar(select(ProviderBinding).where(ProviderBinding.purpose == "image"))
        binding.provider_kind, binding.provider_profile_id = "openai_images", profile.id
    root, ctx, url, draft = setup(client)
    draft = confirmed(client, url, draft)
    payload, preview = preflight(client, ctx, url, draft)
    result = generate(client, url, payload)
    assert result.status_code == 202, result.text
    receipt = result.json()
    reference = client.get(f"/api/image-sets/{root['id']}/reference-assets/{draft['reference_asset_id']}").json()
    target_bytes = client.get(reference["content_url"]).content
    with get_session_factory()() as session:
        snapshot = session.get(ExecutionOperation, receipt["operation_id"]).input_snapshot_json
    original = LocalStorage().resolve(snapshot["assets"][0]["normalized_path"]).read_bytes()
    requests = []

    def respond(request):
        assert request.url.host == "provider.invalid" and request.url.path == "/v1/images/edits"
        body = request.read()
        requests.append(body)
        message = BytesParser(policy=policy.default).parsebytes(
            b"Content-Type: " + request.headers["content-type"].encode() + b"\r\n\r\n" + body
        )
        parts = list(message.iter_parts())
        images = [part.get_payload(decode=True) for part in parts if part.get_filename()]
        assert images == [original] and target_bytes not in body
        assert base64.b64encode(target_bytes) not in body and reference["content_url"].encode() not in body
        values = {part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
                  for part in parts if not part.get_filename()}
        assert values["prompt"].decode() == preview["compiled_prompt"] and values["n"] == b"1"
        assert values["size"].decode() == f"{preview['width']}x{preview['height']}"
        if http_status == 500:
            return httpx.Response(500, json={"error": {"message": "injected SDK failure"}})
        return httpx.Response(200, json={"created": 1, "data": [{"b64_json": base64.b64encode(png()).decode()}]},
                              headers={"x-request-id": "req-reference-image"})

    monkeypatch.setattr("productflow_backend.infrastructure.image.images_provider.single_request_http_client",
                        lambda *_: httpx.Client(transport=httpx.MockTransport(respond)))
    finish_image(receipt["operation_id"])
    finish_image(receipt["operation_id"])
    assert len(requests) == count_calls() == 1
    result = round_detail(client, root, receipt["generation"])
    operation = next(p["operation"] for p in result["items"] if p["id"] == receipt["generation_item_id"])
    assert operation["state"] == ("succeeded" if http_status == 200 else "unknown")
