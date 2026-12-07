from __future__ import annotations

import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from test_image_set_analysis import act, count_calls, ready, run_local, run_model, status
from test_image_set_analysis import client as client
from test_image_set_analysis import submit as submit_analysis
from test_image_sets import create, headers, upload

from productflow_backend.application.execution.ports import TransportResult
from productflow_backend.application.execution.recovery import scan_deadlines
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionArtifact,
    ExecutionOperation,
    LocalRecoveryExecution,
    ModelCall,
)
from productflow_backend.infrastructure.db.image_set_models import ImageSetPlanVersion
from productflow_backend.infrastructure.db.models import ProviderBinding, ProviderProfile
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.storage import LocalStorage
from productflow_backend.infrastructure.text.image_set_analysis import ImageSetAnalysisTransport
from productflow_backend.infrastructure.text.image_set_planning import mock_plan


def current(client, root):
    return client.get(f"/api/image-sets/{root['id']}").json()


def plan(client, root, language="zh"):
    result = client.get(f"/api/image-sets/{root['id']}/plans", params={"language": language})
    assert result.status_code == 200, result.text
    return result.json()


def history(client, root, language="zh"):
    return client.get(f"/api/image-sets/{root['id']}/plans/history", params={"language": language}).json()


def submit(client, root, **kwargs):
    return client.post(f"/api/image-sets/{root['id']}/planning", headers=kwargs.pop("headers", headers()),
                       json={"expected_row_version": root["row_version"], **kwargs})


def save(client, root, entries, **kwargs):
    previous = plan(client, root, root["draft"]["language"])["version"]
    return client.post(f"/api/image-sets/{root['id']}/plans", headers=kwargs.pop("headers", headers()), json={
        "expected_row_version": root["row_version"],
        "expected_plan_id": previous["id"] if previous else None,
        "edits": {"language": root["draft"]["language"], "items": entries}, **kwargs,
    })


def edit_entry(entry, **changes):
    return {"kind": entry["kind"], "number": entry["number"],
            **{key: entry[key]["text"] for key in ("purpose", "copy", "prompt")}, **changes}


def update(client, root, **changes):
    result = client.patch(f"/api/image-sets/{root['id']}", headers=headers(), json={
        "expected_row_version": root["row_version"], "draft": {**root["draft"], **changes},
    })
    assert result.status_code == 200, result.text
    return result.json()


def choose(client, root, version_id, **kwargs):
    previous = plan(client, root, root["draft"]["language"])["version"]
    return client.post(f"/api/image-sets/{root['id']}/plan-selection", headers=kwargs.pop("headers", headers()), json={
        "expected_row_version": root["row_version"], "expected_plan_id": previous["id"] if previous else None,
        "selected_version_id": version_id, **kwargs,
    })


def complete(client, root):
    previous = plan(client, root, root["draft"]["language"])["version"]
    response = submit(client, root)
    assert response.status_code == 202, response.text
    operation_id = response.json()["operation_id"]
    run_model(operation_id)
    run_local(operation_id)
    assert status(client, root)["operation"]["state"] == "succeeded"
    assert plan(client, root, root["draft"]["language"])["version"] == previous
    candidate = next(version for version in history(client, root, root["draft"]["language"])
                     if version["operation_id"] == operation_id)
    assert choose(client, current(client, root), candidate["id"]).status_code == 200
    return operation_id


def test_direct_planning_uses_copy_model_one_request_and_preserves_analysis_input(client):
    root = ready(client)
    with get_session_factory()() as session, session.begin():
        binding = session.scalar(select(ProviderBinding).where(ProviderBinding.purpose == "text"))
        binding.model_settings_json = {"brief_model": "analysis-only", "copy_model": "planning-only"}
    key = headers()
    response = submit(client, root, headers=key)
    assert response.status_code == 202, response.text
    assert submit(client, root, headers=key).json() == response.json()
    state = response.json()["status"]
    assert state["operation"]["text_task"] == "planning"
    assert state["operation"]["model"] == "planning-only"
    assert state["active_analysis_operation_id"] is None
    assert state["active_planning_operation_id"] == response.json()["operation_id"]
    assert count_calls() == 0
    operation_id = response.json()["operation_id"]
    run_model(operation_id)
    run_model(operation_id)
    run_local(operation_id)
    run_local(operation_id)
    assert count_calls() == 1
    saved = current(client, root)
    assert saved["latest_analysis"] is None and saved["draft"] == root["draft"]
    assert saved["draft_revision"] == root["draft_revision"]
    assert saved["active_planning_operation_id"] is None
    result = plan(client, root)
    assert result["version"] is None
    candidate = history(client, root)[0]
    assert choose(client, saved, candidate["id"]).status_code == 200
    result = plan(client, root)
    assert result["stale"] is False
    assert len(result["version"]["document"]["items"]) == 10
    assert result["version"]["document"]["render_mode"] == "native"
    assert result["version"]["document"]["style_brief"]
    assert all(entry["layout"] is None and entry["layout_origin"] == "empty"
               for entry in result["version"]["document"]["items"])
    assert len(history(client, root)) == 1
    with get_session_factory()() as session:
        accepted = session.get(ExecutionOperation, operation_id).input_snapshot_json
        assert accepted["assets"][0]["normalized_sha256"] and accepted["planning_instructions"]
        assert accepted["planning_prompt_version"] == 7
        assert accepted["creative_context"]["market"] == "ID"
        assert accepted["info_provenance"]["product_info_text"]["origin"] == "user_input"


def test_replanning_creates_full_candidate_without_changing_saved_manual_head(client):
    root = ready(client)
    complete(client, root)
    first = plan(client, root)["version"]
    edited = edit_entry(first["document"]["items"][0], copy="")
    key = headers()
    before = current(client, root)
    response = save(client, before, [edited], headers=key, expected_plan_id=first["id"])
    assert response.status_code == 200, response.text
    assert save(client, before, [edited], headers=key, expected_plan_id=first["id"]).json() == response.json()
    assert save(client, before, [edited]).status_code == 409
    locked = response.json()["version"]
    assert locked["document"]["items"][0]["copy"]["user_locked"] is False
    assert locked["parent_version_id"] == first["id"]
    assert current(client, root)["draft_revision"] == before["draft_revision"]
    assert count_calls() == 1
    assert save(client, current(client, root), [edited], expected_plan_id=first["id"]).status_code == 409
    operation_id = submit(client, current(client, root)).json()["operation_id"]
    run_model(operation_id)
    run_local(operation_id)
    replanned = next(version for version in history(client, root) if version["operation_id"] == operation_id)
    assert plan(client, root)["version"] == locked
    assert locked["document"]["items"][0]["copy"]["text"] == ""
    assert replanned["document"]["items"][0]["copy"]["text"] != ""
    assert choose(client, current(client, root), replanned["id"]).status_code == 200
    assert plan(client, root)["version"] == replanned
    assert len(history(client, root)) == 3 and count_calls() == 2
    assert client.get(f"/api/image-sets/{root['id']}/plans/{first['id']}").json() == first


def test_provider_preserving_manual_empty_field_with_its_source_materializes_successfully(client):
    root = ready(client)
    entry = {"kind": "selling", "number": 1, "purpose": "只展示可见正面", "copy": "占位文案", "prompt": ""}
    assert save(client, root, [entry]).status_code == 200
    entry["copy"] = ""
    assert save(client, current(client, root), [entry]).status_code == 200
    manual = plan(client, root)["version"]
    operation_id = submit(client, current(client, root)).json()["operation_id"]

    class PreserveManualSources:
        def send(self, permit):
            result = ImageSetAnalysisTransport.mock_result(permit)
            raw = json.loads(result.payload)
            suggestions = json.loads(raw["output"][0]["content"][0]["text"])
            for field in ("purpose", "copy"):
                saved = manual["document"]["items"][0][field]
                suggestions["items"][0][field] = {key: saved[key] for key in ("text", "sources", "unknowns")}
            raw["output"][0]["content"][0]["text"] = json.dumps(suggestions)
            return TransportResult("preserved-empty-plan", json.dumps(raw).encode(), "application/json", {})

    run_model(operation_id, PreserveManualSources())
    run_local(operation_id)
    run_local(operation_id)
    assert status(client, root)["operation"]["state"] == "succeeded" and count_calls() == 1
    assert plan(client, root)["version"] == manual
    version = next(version for version in history(client, root) if version["operation_id"] == operation_id)
    assert version["source"] == "ai" and len(version["document"]["items"]) == 10
    assert version["document"]["items"][0]["copy"]["text"] == ""
    assert version["document"]["items"][0]["copy"]["sources"] == manual["document"]["items"][0]["copy"]["sources"]
    assert version["suggestions"]["items"][0]["copy"]["text"] == ""
    assert current(client, root)["active_planning_operation_id"] is None
    assert len(history(client, root)) == 3


@pytest.mark.parametrize("language", ["ms", "id", "fil"])
def test_language_heads_and_actual_input_staleness(client, language):
    root = ready(client)
    complete(client, root)
    chinese = plan(client, root)["version"]
    root = update(client, current(client, root), language=language)
    assert plan(client, root, language)["version"] is None and count_calls() == 1
    complete(client, root)
    other = plan(client, root, language)["version"]
    assert other["language"] == language and other["id"] != chinese["id"]
    root = update(client, current(client, root), language="zh")
    assert plan(client, root)["version"] == chinese and not plan(client, root)["stale"]
    root = update(client, root, product_info_text="商品信息已变化")
    assert plan(client, root)["stale"]
    manual = edit_entry(chinese["document"]["items"][0], purpose="新人工用途")
    response = save(client, root, [manual])
    assert response.status_code == 200 and response.json()["stale"]
    assert count_calls() == 2  # Language changes and manual edits never dispatch.


def test_analysis_and_planning_are_mutually_exclusive_and_cancel_before_edit(client):
    root = ready(client)
    response = submit(client, root)
    assert response.status_code == 202
    root = current(client, root)
    assert submit_analysis(client, root).status_code == 409
    assert upload(client, root).status_code == 409
    assert save(client, root, []).status_code == 409
    assert act(client, root, "cancel").status_code == 200
    root = current(client, root)
    assert submit_analysis(client, root).status_code == 202
    root = current(client, root)
    assert submit(client, root).status_code == 409
    assert act(client, root, "cancel").status_code == 200
    assert count_calls() == 0


def test_cancelled_late_plan_is_history_only_and_cannot_replace_new_manual_head(client):
    root = ready(client)
    response = submit(client, root)
    operation_id = response.json()["operation_id"]

    class CancelDuringCall:
        def send(self, permit):
            assert act(client, root, "cancel").status_code == 200
            saved = save(client, current(client, root), [{
                "kind": "selling", "number": 1, "purpose": "取消后编辑", "copy": "我的文案", "prompt": "我的提示词",
            }])
            assert saved.status_code == 200, saved.text
            return ImageSetAnalysisTransport.mock_result(permit)

    run_model(operation_id, CancelDuringCall())
    run_local(operation_id)
    assert status(client, root)["operation"]["state"] == "cancelled"
    assert plan(client, root)["version"]["document"]["items"][0]["copy"]["text"] == "我的文案"
    versions = history(client, root)
    assert len(versions) == 2 and {version["source"] for version in versions} == {"ai", "manual"}
    assert count_calls() == 1


def test_invalid_plan_preserves_raw_evidence_and_old_head_and_retry_cannot_lose_new_edits(client):
    root = ready(client)
    complete(client, root)
    old = plan(client, root)["version"]
    operation_id = submit(client, current(client, root)).json()["operation_id"]

    class WrongPlan:
        def send(self, permit):
            result = ImageSetAnalysisTransport.mock_result(permit)
            raw = json.loads(result.payload)
            raw["output"][0]["content"][0]["text"] = json.dumps({"language": "zh", "items": []})
            return TransportResult("rejected-plan", json.dumps(raw).encode(), "application/json", {"output_tokens": 9})

    run_model(operation_id, WrongPlan())
    run_local(operation_id)
    assert status(client, root)["operation"]["state"] == "failed"
    assert "策划" in status(client, root)["operation"]["error"]
    assert plan(client, root)["version"] == old and len(history(client, root)) == 1
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(ExecutionArtifact)) == 2
    edited = edit_entry(old["document"]["items"][0], copy="保留新文案")
    assert save(client, current(client, root), [edited]).status_code == 200
    assert act(client, root, "retry").status_code == 409
    assert count_calls() == 2


def test_unknown_planning_result_is_not_reissued_and_requires_explicit_retry(client):
    root = ready(client)
    operation_id = submit(client, root).json()["operation_id"]

    class LostResponse:
        def send(self, permit):
            raise TimeoutError("possible dispatch")

    run_model(operation_id, LostResponse())
    scan_deadlines(utcnow() + timedelta(hours=1), source_kind="image_set")
    run_model(operation_id, LostResponse())
    assert count_calls() == 1 and status(client, root)["operation"]["state"] == "unknown"
    assert act(client, root, "close-wait").status_code == 200
    assert current(client, root)["active_planning_operation_id"] is None
    assert act(client, root, "retry").status_code == 409
    assert act(client, root, "retry", acknowledge_possible_duplicate_charge=True).status_code == 200
    assert status(client, root)["operation"]["text_task"] == "planning"
    assert count_calls() == 1


def test_plan_storage_recovery_reuses_original_request(client, monkeypatch):
    root = ready(client)
    operation_id = submit(client, root).json()["operation_id"]
    run_model(operation_id)
    original = LocalStorage.save_execution_bytes

    def fail(*args, **kwargs):
        raise OSError("simulated local storage failure")

    monkeypatch.setattr(LocalStorage, "save_execution_bytes", fail)
    run_local(operation_id)
    assert count_calls() == 1 and plan(client, root)["version"] is None
    with get_session_factory()() as session, session.begin():
        recovery = session.scalar(select(LocalRecoveryExecution))
        recovery.deadline_at = utcnow() - timedelta(seconds=1)
    scan_deadlines(source_kind="image_set")
    assert status(client, root)["operation"]["state"] == "awaiting_local_decision"
    monkeypatch.setattr(LocalStorage, "save_execution_bytes", original)
    assert act(client, root, "resume-local").status_code == 200
    run_local(operation_id)
    assert status(client, root)["operation"]["state"] == "succeeded"
    assert count_calls() == 1 and len(history(client, root)) == 1


def test_plan_requires_evidence_and_active_positions_and_keeps_other_roots_private(client):
    root = create(client)
    assert submit(client, root).status_code == 409
    root = upload(client, root).json()
    root = update(client, root, groups={"main": False, "detail": False})
    assert submit(client, root).status_code == 400
    root = update(client, root, groups={"main": True, "detail": True})
    complete(client, root)
    version = plan(client, root)["version"]
    another = create(client)
    assert client.get(f"/api/image-sets/{another['id']}/plans/{version['id']}").status_code == 404
    assert plan(client, another)["version"] is None
    client.delete("/api/auth/session")
    assert client.get(f"/api/image-sets/{root['id']}/plans", params={"language": "zh"}).status_code == 401
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(ImageSetPlanVersion)) == 1


@pytest.mark.parametrize("http_status", [200, 429, 500])
@pytest.mark.parametrize("accepted_version", [5, 6, 7])
def test_planning_sdk_uses_frozen_multimodal_prompt_and_never_retries(
    client, monkeypatch, http_status, accepted_version,
):
    import httpx

    from productflow_backend.presentation.routes import image_set_plans

    prepare = image_set_plans.prepare_planning

    def accepted_prepare(*args, **kwargs):
        snapshot = prepare(*args, **kwargs)
        assert snapshot["planning_prompt_version"] == 7
        snapshot["planning_prompt_version"] = accepted_version
        if accepted_version == 5:
            snapshot["planning_prompt_version"] = 5
            snapshot["planning_instructions"] = "Frozen accepted version-5 planning instructions."
            snapshot.pop("creative_context")
            snapshot["draft"].pop("market")
            snapshot["existing_plan"].pop("native_prompt_version")
        else:
            snapshot["creative_context"] = {**snapshot["creative_context"], "style_version": "frozen-accepted-style"}
        return snapshot

    monkeypatch.setattr(image_set_plans, "prepare_planning", accepted_prepare)
    monkeypatch.setattr(get_settings(), "execution_stub_only", False)
    monkeypatch.setattr(get_settings(), "image_set_real_request_limit", 1)
    with get_session_factory()() as session, session.begin():
        profile = ProviderProfile(name="planning HTTP fixture", api_key="fake-fixture-key",
            base_url="https://provider.invalid/v1", capabilities_json=["text_responses"], default_models_json={})
        session.add(profile)
        session.flush()
        binding = session.scalar(select(ProviderBinding).where(ProviderBinding.purpose == "text"))
        binding.provider_kind, binding.provider_profile_id = "openai", profile.id
        binding.model_settings_json = {"brief_model": "analysis-only", "copy_model": "planning-frozen"}
    root = ready(client)
    operation_id = submit(client, root).json()["operation_id"]
    with get_session_factory()() as session:
        snapshot = session.get(ExecutionOperation, operation_id).input_snapshot_json
    monkeypatch.setattr("productflow_backend.infrastructure.text.image_set_planning.PLANNING_INSTRUCTIONS", "changed")
    requests = []

    def invalid_strict_schema(node):
        if isinstance(node, dict):
            if node.get("type") == "object" and (
                set(node.get("properties", {})) != set(node.get("required", []))
                or node.get("additionalProperties") is not False
            ):
                return True
            return any(invalid_strict_schema(value) for value in node.values())
        return isinstance(node, list) and any(invalid_strict_schema(value) for value in node)

    def respond(request):
        requests.append(json.loads(request.content))
        if http_status != 200:
            return httpx.Response(http_status, json={"error": {"message": "fixture"}})
        if invalid_strict_schema(requests[-1]["text"]["format"]["schema"]):
            return httpx.Response(400, json={"error": {"code": "invalid_json_schema",
                "message": "Every property must be required in strict structured output."}})
        return httpx.Response(200, json={
            "id": "planning-response", "object": "response", "created_at": 1, "status": "completed",
            "model": "planning-frozen", "usage": {"input_tokens": 40, "output_tokens": 50, "total_tokens": 90},
            "output": [{"type": "message", "id": "msg", "role": "assistant", "status": "completed", "content": [
                {"type": "output_text", "text": json.dumps(mock_plan(snapshot)), "annotations": []},
            ]}],
        }, headers={"x-request-id": "planning-http-request"})

    monkeypatch.setattr("productflow_backend.infrastructure.text.image_set_analysis.single_request_http_client",
                        lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    run_model(operation_id)
    run_local(operation_id)
    run_model(operation_id)
    assert len(requests) == count_calls() == 1
    request = requests[0]
    assert request["model"] == "planning-frozen" and request["instructions"] == snapshot["planning_instructions"]
    assert request["text"]["format"]["name"] == "image_set_plan_v1" and request["text"]["format"]["strict"]
    assert request["text"]["format"]["schema"] == snapshot["response_schema"]
    assert request["store"] is False
    content = request["input"][0]["content"]
    assert content[1]["type"] == "input_image" and content[1]["image_url"].startswith("data:image/png;base64,")
    inputs = json.loads(content[0]["text"])
    assert inputs["positions"] == snapshot["positions"] and inputs["existing_plan"] == snapshot["existing_plan"]
    if accepted_version >= 6:
        assert inputs["creative_context"] == snapshot["creative_context"]
        assert "内衣" in inputs["creative_context"]["category"]
        assert inputs["creative_context"]["style_version"] == "frozen-accepted-style"
    else:
        assert "creative_context" not in inputs and "creative_context" not in snapshot
    assert status(client, root)["operation"]["state"] == {200: "succeeded", 429: "failed", 500: "unknown"}[http_status]
    with get_session_factory()() as session:
        assert session.get(ExecutionOperation, operation_id).input_snapshot_json == snapshot
        call = session.scalar(select(ModelCall))
        assert call.cost_actual is None and call.cost_state == "unconfirmed"
        if http_status == 200:
            assert call.usage_json["total_tokens"] == 90 and call.provider_request_id == "planning-response"
            raw = json.loads(LocalStorage().resolve(call.response_path).read_bytes())
            assert raw["http_request_id"] == "planning-http-request"
