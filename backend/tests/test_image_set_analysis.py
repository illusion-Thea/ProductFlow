from __future__ import annotations

import json
import os
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from test_image_sets import create, headers, upload

from productflow_backend.application.execution.dispatch import execute_stage
from productflow_backend.application.execution.ports import TransportResult
from productflow_backend.application.execution.recovery import scan_deadlines
from productflow_backend.application.execution.result_store import execute_local
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionOperation,
    ExecutionStage,
    ModelCall,
)
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.text.image_set_analysis import ImageSetAnalysisTransport
from productflow_backend.presentation.api import create_app


@pytest.fixture()
def client(configured_env: Path, monkeypatch):
    monkeypatch.setenv("IMAGE_SET_EXECUTION_ENABLED", "true")
    if not os.environ.get("M101_MANIFEST"):
        monkeypatch.setenv("EXECUTION_ENVIRONMENT_ID", "image-set-unit")
        monkeypatch.setenv("EXECUTION_RELEASE_ID", "image-set-unit-v1")
        monkeypatch.setenv("EXECUTION_QUEUE_NAME", "image-set-unit")
        monkeypatch.setenv("EXECUTION_REDIS_NAMESPACE", "image-set-unit")
    get_settings.cache_clear()
    with TestClient(create_app()) as value:
        assert (
            value.post(
                "/api/auth/verified-session",
                json={"admin_key": "super-secret-access-key"},
            ).status_code
            == 200
        )
        yield value


def submit(client: TestClient, root: dict, **kwargs):
    return client.post(
        f"/api/image-sets/{root['id']}/analyses",
        headers=kwargs.pop("headers", headers()),
        json={"expected_row_version": root["row_version"], **kwargs},
    )


def ready(client: TestClient) -> dict:
    root = create(client, draft={"info": {"name": "人工输入商品"}})
    result = upload(client, root)
    assert result.status_code == 200, result.text
    return result.json()


def status(client: TestClient, root: dict) -> dict:
    return client.get(f"/api/image-sets/{root['id']}/status").json()


def act(client: TestClient, root: dict, action: str, **kwargs):
    state = status(client, root)
    return client.post(
        f"/api/image-sets/{root['id']}/operations/{state['operation']['id']}/{action}",
        headers=headers(),
        json={
            "expected_row_version": state["row_version"],
            "expected_operation_version": state["operation"]["row_version"],
            **kwargs,
        },
    )


def stages(operation_id: str, kind: str) -> list[ExecutionStage]:
    with get_session_factory()() as session:
        return list(
            session.scalars(
                select(ExecutionStage)
                .join(ExecutionAttempt)
                .where(
                    ExecutionAttempt.operation_id == operation_id,
                    ExecutionStage.kind == kind,
                )
            )
        )


def run_model(operation_id: str, transport=None):
    settings = get_settings()
    for stage in stages(operation_id, "model_text"):
        execute_stage(
            stage.id,
            stage.schedule_generation,
            settings.execution_environment_id,
            settings.execution_release_id,
            transport,
        )


def run_local(operation_id: str):
    for stage in stages(operation_id, "local_store"):
        execute_local(stage.id, stage.schedule_generation)


def count_calls() -> int:
    with get_session_factory()() as session:
        return session.scalar(select(func.count()).select_from(ModelCall))


def test_analysis_is_async_idempotent_and_autofills_once(client: TestClient):
    root = ready(client)
    key = headers()
    submitted = submit(client, root, headers=key)
    assert submitted.status_code == 202, submitted.text
    operation_id = submitted.json()["operation_id"]
    assert count_calls() == 0
    assert submit(client, root, headers=key).json() == submitted.json()
    current = client.get(f"/api/image-sets/{root['id']}").json()
    assert submit(client, current).status_code == 409
    assert (
        client.patch(
            f"/api/image-sets/{root['id']}",
            headers=headers(),
            json={
                "draft": current["draft"],
                "expected_row_version": current["row_version"],
            },
        ).status_code
        == 409
    )
    run_model(operation_id)
    run_model(operation_id)
    assert count_calls() == 1
    run_local(operation_id)
    run_local(operation_id)
    result = client.get(f"/api/image-sets/{root['id']}").json()
    assert "[产品名称]" in result["draft"]["product_info_text"]
    assert "模拟分析" in result["draft"]["product_info_text"]
    assert result["active_analysis_operation_id"] is None
    assert result["draft_revision"] == root["draft_revision"] + 1
    state = status(client, root)
    assert state["operation"]["state"] == "succeeded"
    assert state["operation"]["cost_state"] == "not_applicable"
    assert state["operation"]["is_mock"] is True
    history = client.get(f"/api/image-sets/{root['id']}/analyses").json()
    assert len(history) == 1 and history[0]["id"] == result["latest_analysis_id"]
    assert count_calls() == 1


def test_cancel_before_dispatch_unlocks_inputs_without_a_call(client: TestClient):
    root = ready(client)
    operation_id = submit(client, root).json()["operation_id"]
    assert act(client, root, "cancel").status_code == 200
    run_model(operation_id)
    assert count_calls() == 0
    current = client.get(f"/api/image-sets/{root['id']}").json()
    current["draft"]["product_info_text"] = "取消后修改"
    updated = client.patch(
        f"/api/image-sets/{root['id']}",
        headers=headers(),
        json={
            "expected_row_version": current["row_version"],
            "draft": current["draft"],
        },
    )
    assert updated.status_code == 200, updated.text
    assert submit(client, updated.json()).status_code == 202


def test_cancel_in_flight_archives_late_result_without_overwriting_new_draft(client: TestClient):
    root = ready(client)
    operation_id = submit(client, root).json()["operation_id"]
    successor = []

    class CancelDuringRequest:
        def send(self, permit):
            result = ImageSetAnalysisTransport.mock_result(permit)
            assert act(client, root, "cancel").status_code == 200
            current = client.get(f"/api/image-sets/{root['id']}").json()
            current["draft"]["product_info_text"] = "必须保留的新编辑"
            updated = client.patch(
                f"/api/image-sets/{root['id']}",
                headers=headers(),
                json={
                    "expected_row_version": current["row_version"],
                    "draft": current["draft"],
                },
            )
            assert updated.status_code == 200
            successor.append(submit(client, updated.json()).json()["operation_id"])
            return result

    run_model(operation_id, CancelDuringRequest())
    run_local(operation_id)
    current = client.get(f"/api/image-sets/{root['id']}").json()
    assert current["draft"]["product_info_text"] == "必须保留的新编辑"
    assert current["latest_analysis_id"] is None
    assert current["active_analysis_operation_id"] == successor[0]
    history = client.get(f"/api/image-sets/{root['id']}/analyses").json()
    assert len(history) == 1 and "模拟分析" in history[0]["product_info_text"]
    run_model(successor[0])
    run_local(successor[0])
    assert count_calls() == 2
    assert "模拟分析" in client.get(f"/api/image-sets/{root['id']}").json()["draft"]["product_info_text"]


def test_invalid_structure_preserves_raw_response_and_usage(client: TestClient):
    root = ready(client)
    operation_id = submit(client, root).json()["operation_id"]

    class InvalidResponse:
        def send(self, permit):
            return TransportResult("received-invalid", b"not JSON", "application/json", {"total_tokens": 91})

    run_model(operation_id, InvalidResponse())
    run_local(operation_id)
    assert status(client, root)["operation"]["state"] == "failed"
    with get_session_factory()() as session:
        call = session.scalar(select(ModelCall))
        assert call.outcome == "succeeded" and call.provider_request_id == "received-invalid"
        assert call.usage_json == {"total_tokens": 91}
        assert session.scalar(select(func.count()).select_from(ExecutionArtifact)) == 1
    current = client.get(f"/api/image-sets/{root['id']}").json()
    assert current["draft"] == root["draft"] and current["latest_analysis_id"] is None
    assert act(client, root, "retry").status_code == 200
    assert count_calls() == 1  # Explicit retry accepts a new operation; no synchronous request.


def test_unknown_result_never_automatically_reissues(client: TestClient):
    root = ready(client)
    operation_id = submit(client, root).json()["operation_id"]

    class LostResponse:
        calls = 0

        def send(self, permit):
            self.calls += 1
            raise TimeoutError("possible dispatch")

    transport = LostResponse()
    run_model(operation_id, transport)
    scan_deadlines(utcnow() + timedelta(hours=1), source_kind="image_set")
    run_model(operation_id, transport)
    assert status(client, root)["operation"]["state"] == "unknown"
    assert transport.calls == count_calls() == 1
    assert act(client, root, "retry").status_code == 409
    assert act(client, root, "close-wait").status_code == 200
    assert act(client, root, "retry").status_code == 409
    assert act(client, root, "retry", acknowledge_possible_duplicate_charge=True).status_code == 200


def test_worker_input_preflight_failure_reserves_no_request(client: TestClient, monkeypatch):
    root = ready(client)
    operation_id = submit(client, root).json()["operation_id"]

    def fail(snapshot):
        raise ValueError("missing original")

    monkeypatch.setattr("productflow_backend.infrastructure.text.image_set_analysis.read_analysis_images", fail)
    run_model(operation_id)
    assert status(client, root)["operation"]["state"] == "dispatch_blocked"
    assert count_calls() == 0
    assert act(client, root, "cancel").status_code == 200


def test_real_quota_shared_across_sets_and_unknown_not_refunded(client: TestClient, monkeypatch):
    from productflow_backend.infrastructure.db.models import ProviderBinding, ProviderProfile

    monkeypatch.setattr(get_settings(), "execution_stub_only", False)
    monkeypatch.setattr(get_settings(), "image_set_real_request_limit", 1)
    with get_session_factory()() as session, session.begin():
        profile = ProviderProfile(
            name="unit transport",
            api_key="not-a-real-key",
            capabilities_json=["text_responses"],
            default_models_json={},
        )
        session.add(profile)
        session.flush()
        binding = session.scalar(select(ProviderBinding).where(ProviderBinding.purpose == "text"))
        binding.provider_kind, binding.provider_profile_id = "openai", profile.id
    first, second = ready(client), ready(client)
    first_op = submit(client, first).json()["operation_id"]
    second_op = submit(client, second).json()["operation_id"]

    class LostResponse:
        def send(self, permit):
            raise TimeoutError("unknown")

    run_model(first_op, LostResponse())
    assert act(client, first, "cancel").status_code == 200
    run_model(second_op, LostResponse())
    assert count_calls() == 1
    assert status(client, second)["operation"]["state"] == "dispatch_blocked"
    with get_session_factory()() as session:
        call = session.scalar(select(ModelCall))
        assert call.transport_kind == "real" and call.cost_state == "unconfirmed" and call.cost_actual is None
        assert call.credential_revision_ref and "not-a-real-key" not in str(call.model_snapshot_json)
    current = client.get(f"/api/image-sets/{first['id']}").json()
    assert submit(client, current, acknowledge_possible_duplicate_charge=True).status_code == 409


@pytest.mark.parametrize("prompt_version", [2, 4])
def test_reanalysis_preserves_ai_provenance_and_versioned_source_policy(
    client: TestClient, monkeypatch, prompt_version,
):
    from productflow_backend.presentation.routes import image_sets

    prepare = image_sets.prepare_analysis

    def versioned_prepare(*args, **kwargs):
        # Reconstruct the frozen pre-upgrade snapshot, including its seven-field provenance.
        from productflow_backend.domain.image_sets import INFO_FIELDS, ProductAnalysis
        from productflow_backend.infrastructure.db.image_set_models import ImageSet, ImageSetAnalysis

        snapshot = prepare(*args, **kwargs)
        snapshot.pop("response_format")
        snapshot["analysis_prompt_version"] = prompt_version
        snapshot["response_schema"] = ProductAnalysis.model_json_schema()
        with get_session_factory()() as session:
            saved_root = session.get(ImageSet, snapshot["image_set_id"])
            previous = (session.get(ImageSetAnalysis, saved_root.latest_analysis_id)
                        if saved_root.latest_analysis_id else None)
            snapshot["info"] = {key: previous.result_json[key]["text"] if previous else "" for key in INFO_FIELDS}
            snapshot["info_provenance"] = {key: {
                "origin": "previous_analysis" if previous else "user_input",
                "previous_sources": previous.result_json[key]["sources"] if previous else [],
                "previous_unknowns": previous.result_json[key]["unknowns"] if previous else [],
            } for key in INFO_FIELDS}
        return snapshot

    monkeypatch.setattr(image_sets, "prepare_analysis", versioned_prepare)
    root = ready(client)
    first = submit(client, root).json()["operation_id"]
    run_model(first)
    run_local(first)
    current = client.get(f"/api/image-sets/{root['id']}").json()
    second = submit(client, current).json()["operation_id"]
    with get_session_factory()() as session:
        snapshot = session.get(ExecutionOperation, second).input_snapshot_json
        assert snapshot["info_provenance"]["styling"]["origin"] == "previous_analysis"
        assert snapshot["info_provenance"]["styling"]["previous_sources"][0]["kind"] == "unknown"

    class InventUserInput:
        def send(self, permit):
            result = ImageSetAnalysisTransport.mock_result(permit)
            raw = json.loads(result.payload)
            output = raw["output"][0]["content"][0]
            analysis = json.loads(output["text"])
            analysis["styling"]["sources"][0]["kind"] = "user_input"
            output["text"] = json.dumps(analysis)
            return TransportResult(result.request_id, json.dumps(raw).encode(), result.mime_type)

    run_model(second, InventUserInput())
    run_local(second)
    latest = client.get(f"/api/image-sets/{root['id']}").json()["latest_analysis_id"]
    if prompt_version == 2:
        assert status(client, root)["operation"]["state"] == "failed"
        assert latest == current["latest_analysis_id"]
    else:
        assert status(client, root)["operation"]["state"] == "succeeded"
        assert latest != current["latest_analysis_id"]
        result = client.get(f"/api/image-sets/{root['id']}/analyses/{latest}").json()["result"]
        assert result["styling"]["sources"][0]["kind"] == "ai_suggestion"
    assert count_calls() == 2


def test_local_storage_failure_recovers_original_attempt_without_model_call(client: TestClient, monkeypatch):
    from productflow_backend.infrastructure.db.execution_models import LocalRecoveryExecution
    from productflow_backend.infrastructure.storage import LocalStorage

    root = ready(client)
    operation_id = submit(client, root).json()["operation_id"]
    run_model(operation_id)
    original = LocalStorage.save_execution_bytes

    def fail(self, path, payload):
        raise OSError("isolated storage fault")

    monkeypatch.setattr(LocalStorage, "save_execution_bytes", fail)
    run_local(operation_id)
    with get_session_factory()() as session, session.begin():
        recovery = session.scalar(select(LocalRecoveryExecution))
        recovery.deadline_at = utcnow() - timedelta(seconds=1)
    scan_deadlines()  # The legacy/prototype scanner must not mutate this source.
    assert status(client, root)["operation"]["state"] == "running"
    scan_deadlines(source_kind="image_set")
    assert status(client, root)["operation"]["state"] == "awaiting_local_decision"
    assert count_calls() == 1
    monkeypatch.setattr(LocalStorage, "save_execution_bytes", original)
    assert act(client, root, "resume-local").status_code == 200
    run_local(operation_id)
    assert status(client, root)["operation"]["state"] == "succeeded"
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(ExecutionAttempt)) == 1
    assert count_calls() == 1


@pytest.mark.parametrize("http_status", [200, 400, 429, 500])
def test_multimodal_sdk_single_request_and_accounting(client: TestClient, monkeypatch, http_status):
    import httpx

    from productflow_backend.infrastructure.db.models import ProviderBinding, ProviderProfile

    monkeypatch.setattr(get_settings(), "execution_stub_only", False)
    monkeypatch.setattr(get_settings(), "image_set_real_request_limit", 1)
    with get_session_factory()() as session, session.begin():
        profile = ProviderProfile(
            name="mock HTTP only", api_key="not-a-real-key", base_url="https://provider.invalid/v1",
            capabilities_json=["text_responses"], default_models_json={"brief_model": "test-vision"},
        )
        session.add(profile)
        session.flush()
        binding = session.scalar(select(ProviderBinding).where(ProviderBinding.purpose == "text"))
        binding.provider_kind, binding.provider_profile_id = "openai", profile.id
    from test_image_set_planning import update

    root = update(client, ready(client), user_supplementary_input="莫代尔棉，不要强塑形")
    operation_id = submit(client, root).json()["operation_id"]
    requests = []
    monkeypatch.setattr("productflow_backend.infrastructure.text.image_set_analysis.ANALYSIS_INSTRUCTIONS",
                        "changed after acceptance; must not replace the accepted prompt")

    def respond(request):
        requests.append(json.loads(request.content))
        if http_status != 200:
            return httpx.Response(
                http_status, json={"error": {"code": "fixture_rejection",
                    "message": "fixture for not-a-real-key"}}, headers={"x-request-id": "req-1"},
            )
        text = "[产品名称]\n可编辑建议\n\n[拍摄禁忌]\n不要强塑形"
        return httpx.Response(200, json={
            "id": "resp-1", "object": "response", "created_at": 1, "status": "completed", "model": "test-vision",
            "output": [{"type": "message", "id": "msg-1", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": text, "annotations": []}]}],
            "usage": {"input_tokens": 20, "output_tokens": 30, "total_tokens": 50},
        }, headers={"x-request-id": "req-1"})

    monkeypatch.setattr(
        "productflow_backend.infrastructure.text.image_set_analysis.single_request_http_client",
        lambda: httpx.Client(transport=httpx.MockTransport(respond)),
    )
    run_model(operation_id)
    run_local(operation_id)
    run_model(operation_id)
    assert len(requests) == count_calls() == 1
    content = requests[0]["input"][0]["content"]
    assert content[1]["type"] == "input_image" and content[1]["image_url"].startswith("data:image/png;base64,")
    assert "人工输入商品" in json.loads(content[0]["text"])["product_info_text"]
    assert json.loads(content[0]["text"])["user_supplementary_input"] == "莫代尔棉，不要强塑形"
    context = json.loads(content[0]["text"])["creative_context"]
    assert context["market"] == "ID" and "内衣" in context["category"]
    assert requests[0]["text"]["format"] == {"type": "text"} and requests[0]["store"] is False
    assert requests[0]["instructions"].startswith("你是跨境电商商品分析")
    expected = {200: "succeeded", 400: "failed", 429: "failed", 500: "unknown"}
    assert status(client, root)["operation"]["state"] == expected[http_status]
    with get_session_factory()() as session:
        call = session.scalar(select(ModelCall))
        assert call.cost_state == "unconfirmed" and call.cost_actual is None
        if http_status == 200:
            assert call.provider_request_id == "resp-1" and call.usage_json["total_tokens"] == 50
            from productflow_backend.infrastructure.storage import LocalStorage

            assert json.loads(LocalStorage().resolve(call.response_path).read_bytes())["http_request_id"] == "req-1"
        if http_status == 429:
            assert call.outcome == "failed" and "限流" in status(client, root)["operation"]["error"]
        if http_status in {400, 429}:
            from productflow_backend.infrastructure.storage import LocalStorage

            evidence = LocalStorage().resolve(call.response_path).read_bytes()
            assert b"not-a-real-key" not in evidence
            raw = json.loads(evidence)
            assert raw["http_status"] == http_status and not raw["provider_response"]["truncated"]
            error = json.loads(raw["provider_response"]["body"])["error"]
            assert error == {"code": "fixture_rejection", "message": "fixture for [redacted]"}


def test_provider_rotation_blocks_before_dispatch(client: TestClient, monkeypatch):
    from productflow_backend.infrastructure.db.models import ProviderBinding, ProviderProfile

    monkeypatch.setattr(get_settings(), "execution_stub_only", False)
    monkeypatch.setattr(get_settings(), "image_set_real_request_limit", 1)
    with get_session_factory()() as session, session.begin():
        profile = ProviderProfile(
            name="rotated fixture", api_key="old-fixture-key",
            capabilities_json=["text_responses"], default_models_json={},
        )
        session.add(profile)
        session.flush()
        profile_id = profile.id
        binding = session.scalar(select(ProviderBinding).where(ProviderBinding.purpose == "text"))
        binding.provider_kind, binding.provider_profile_id = "openai", profile.id
    root = ready(client)
    operation_id = submit(client, root).json()["operation_id"]
    with get_session_factory()() as session, session.begin():
        session.get(ProviderProfile, profile_id).api_key = "new-fixture-key"
    run_model(operation_id)
    assert count_calls() == 0 and status(client, root)["operation"]["state"] == "dispatch_blocked"
