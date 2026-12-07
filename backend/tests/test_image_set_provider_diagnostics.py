from __future__ import annotations

import json
from base64 import b64encode

import httpx
import pytest
from helpers import _make_demo_image_bytes
from sqlalchemy import select
from test_image_set_analysis import client as client
from test_image_set_analysis import count_calls
from test_image_set_generation import finish_image, round_detail, start
from test_image_set_native import native_ready as native_ready

from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.execution_models import ExecutionEvent, ModelCall
from productflow_backend.infrastructure.db.models import ProviderBinding, ProviderProfile
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.storage import LocalStorage


@pytest.fixture
def real_image_provider(client, native_ready, monkeypatch):
    monkeypatch.setattr(get_settings(), "execution_stub_only", False)
    monkeypatch.setattr(get_settings(), "image_set_real_request_limit", 10)
    with get_session_factory()() as session, session.begin():
        profile = ProviderProfile(
            name="offline receipt fixture", api_key="private-image-fixture-key", base_url="https://provider.invalid/v1",
            capabilities_json=["image_images"], default_models_json={},
        )
        session.add(profile)
        session.flush()
        binding = session.scalar(select(ProviderBinding).where(ProviderBinding.purpose == "image"))
        binding.provider_kind, binding.provider_profile_id = "openai_images", profile.id
        binding.model_settings_json = {"model": "gpt-image-2.6-sunburst"}
    return native_ready


@pytest.mark.parametrize("mode", ["success", "body_id", "missing", "decode", "timeout", "disconnect"])
def test_receipts_and_diagnostics_persist_without_reissuing(
    client, real_image_provider, monkeypatch, caplog, mode,
):
    root = real_image_provider
    caplog.set_level("INFO")
    requests = []
    content = _make_demo_image_bytes()

    def respond(request):
        requests.append(request)
        if mode == "timeout":
            raise httpx.ReadTimeout("fixture read timeout", request=request)
        if mode == "disconnect":
            reset_message = "reset private-image-fixture-key"
            try:
                raise ConnectionResetError(10054, reset_message)
            except ConnectionResetError as exc:
                raise httpx.ReadError("connection reset", request=request) from exc
        body = {"data": [{"b64_json": b64encode(content).decode()}], "id": "body-receipt"}
        if mode == "missing":
            body = {"data": []}
        if mode == "decode":
            body = {"data": [{"b64_json": "not-valid-base64!"}]}
        return httpx.Response(
            200, json=body, headers={"request-id": "header-receipt", "set-cookie": "private-cookie"}
            if mode != "body_id" else {},
        )

    monkeypatch.setattr(
        "productflow_backend.infrastructure.image.images_provider.single_request_http_client",
        lambda *args: httpx.Client(transport=httpx.MockTransport(respond)),
    )
    generation = start(client, root).json()
    operation_id = generation["items"][0]["operation"]["id"]
    finish_image(operation_id)
    finish_image(operation_id)
    assert len(requests) == 1
    outcome = "succeeded" if mode in {"success", "body_id"} else (
        "unknown" if mode in {"timeout", "disconnect"} else "failed"
    )
    operation = round_detail(client, root, generation)["items"][0]["operation"]
    assert operation["state"] == outcome
    expected_id = None if outcome == "unknown" else ("body-receipt" if mode == "body_id" else "header-receipt")
    assert operation["request_id"] == expected_id
    assert operation["cost_state"] == "unconfirmed" and operation["cost_actual"] is None
    if outcome == "failed":
        assert "供应商已返回响应" in operation["error"] and "不会自动重试" in operation["error"]
        assert "可能已计费" in operation["error"] and operation["wait_closed"] is False
    with get_session_factory()() as session:
        call = session.scalar(select(ModelCall).where(ModelCall.modality == "image"))
        assert call.outcome == outcome and call.cost_state == "unconfirmed" and call.cost_actual is None
        assert call.provider_request_id == expected_id
        if outcome == "succeeded":
            receipt = json.loads(LocalStorage().resolve(call.response_path + ".json").read_bytes())
            assert receipt["request_id"] == expected_id
        else:
            reason = "transport_outcome_unknown" if outcome == "unknown" else "provider_response_processing_failed"
            event = session.scalar(select(ExecutionEvent).where(
                ExecutionEvent.operation_id == operation_id, ExecutionEvent.event_type == reason,
            ))
            details = event.payload_json
            assert set(details) >= {
                "exception_type", "exception_message", "cause_type", "cause_code", "http_status",
                "provider_request_id", "response_headers", "elapsed_ms", "transport_phase",
            }
            assert details["elapsed_ms"] >= 0 and details["provider_request_id"] == expected_id
            if outcome == "failed":
                assert details["http_status"] == 200 and "response_structure" in details
            else:
                assert details["transport_phase"] == "request"
                assert details["exception_type"] in {"APITimeoutError", "APIConnectionError"}
                assert details["cause_type"] == ("ReadTimeout" if mode == "timeout" else "ConnectionResetError")
                assert details["cause_code"] == ("10054" if mode == "disconnect" else None)
            assert "private-image-fixture-key" not in json.dumps(details)
            assert any(record.levelname == "ERROR" and record.exc_info for record in caplog.records)
    assert "private-image-fixture-key" not in caplog.text and "private-cookie" not in caplog.text


def test_unknown_slot_releases_capacity_but_pending_still_blocks(client, native_ready):
    from test_image_set_analysis import stages

    from productflow_backend.application.execution.dispatch import (
        authorize_dispatch,
        claim_stage,
        consume_transport_permit,
    )
    from productflow_backend.application.execution.result_store import record_failure

    generation = start(client, native_ready).json()
    first, second = [item["operation"]["id"] for item in generation["items"]]
    settings = get_settings()
    stage = stages(first, "model_image")[0]
    token = claim_stage(stage.id, stage.schedule_generation, settings.execution_environment_id,
                        settings.execution_release_id)
    assert token and authorize_dispatch(stage.id, token)
    assert consume_transport_permit(stage.id, token)
    finish_image(second)
    assert count_calls() == 2  # Planning plus pending first slot; sibling has no request.
    record_failure(stage.id, "unknown", "transport_outcome_unknown")
    finish_image(second)
    finish_image(first)
    result = round_detail(client, native_ready, generation)
    assert [item["operation"]["state"] for item in result["items"]] == ["unknown", "succeeded"]
    assert count_calls() == 3  # No implicit retry of unknown.
    with get_session_factory()() as session:
        call = session.scalar(select(ModelCall).where(ModelCall.stage_id == stage.id))
        assert call.outcome == "unknown" and call.wait_closed_at is None


def test_unexpected_transport_error_has_safe_stack_and_event(client, native_ready, caplog):
    caplog.set_level("INFO")
    generation = start(client, native_ready).json()
    operation_id = generation["items"][0]["operation"]["id"]

    class BrokenTransport:
        message = "unexpected token=private-secret https://private.example/?key=hidden"

        def send(self, permit):
            raise ValueError(self.message)

    finish_image(operation_id, BrokenTransport())
    with get_session_factory()() as session:
        event = session.scalar(select(ExecutionEvent).where(
            ExecutionEvent.operation_id == operation_id, ExecutionEvent.event_type == "transport_outcome_unknown",
        ))
        assert event.payload_json["exception_type"] == "ValueError"
        assert "unexpected" in event.payload_json["exception_message"]
        assert event.payload_json["elapsed_ms"] >= 0
    assert "private-secret" not in caplog.text and "key=hidden" not in caplog.text
    assert "Traceback" in caplog.text


@pytest.mark.parametrize(
    ("http_status", "error_code", "long_text"),
    [
        (400, "content_policy_violation", False),
        (400, "invalid_image_file", False),
        (400, "invalid_value", False),
        (400, None, True),
        (429, "rate_limit_exceeded", False),
        (408, "request_timeout", False),
        (500, "upstream_error", False),
    ],
)
def test_image_refusal_retains_private_diagnostics_without_retry(
    client, native_ready, monkeypatch, caplog, http_status, error_code, long_text,
):
    key = "private-image-fixture-key"
    monkeypatch.setattr(get_settings(), "execution_stub_only", False)
    monkeypatch.setattr(get_settings(), "image_set_real_request_limit", 2)
    with get_session_factory()() as session, session.begin():
        profile = ProviderProfile(
            name="offline diagnostic fixture", api_key=key, base_url="https://provider.invalid/v1",
            capabilities_json=["image_images"], default_models_json={},
        )
        session.add(profile)
        session.flush()
        binding = session.scalar(select(ProviderBinding).where(ProviderBinding.purpose == "image"))
        binding.provider_kind, binding.provider_profile_id = "openai_images", profile.id
        binding.model_settings_json = {"model": "gpt-image-2.6-sunburst"}

    requests = []
    body = (f"Gateway error for {key}: " + "x" * 70000 if long_text else json.dumps({
        "error": {"code": error_code, "message": f"Provider explanation for {key}", "param": "image"},
    }))

    def respond(request):
        requests.append(request)
        return httpx.Response(http_status, text=body, headers={"x-request-id": "image-diagnostic-request"})

    monkeypatch.setattr(
        "productflow_backend.infrastructure.image.images_provider.single_request_http_client",
        lambda *args: httpx.Client(transport=httpx.MockTransport(respond)),
    )
    accepted = start(client, native_ready)
    assert accepted.status_code == 202, accepted.text
    generation = accepted.json()
    operation_id = generation["items"][0]["operation"]["id"]
    finish_image(operation_id)
    finish_image(operation_id)
    assert len(requests) == 1 and count_calls() == 2  # Stub planning + one intercepted image request.
    result = round_detail(client, native_ready, generation)["items"][0]
    assert result["operation"]["state"] == ("unknown" if http_status in {408, 500} else "failed")
    assert result["composite"] is None and key not in json.dumps(result) and key not in caplog.text
    with get_session_factory()() as session:
        call = session.scalar(select(ModelCall).where(ModelCall.modality == "image"))
        assert call.cost_state == "unconfirmed" and call.cost_actual is None
        assert call.provider_request_id == "image-diagnostic-request"
        if http_status in {408, 500}:
            assert call.outcome == "unknown" and call.response_path is None
        else:
            assert call.outcome == "failed"
            raw = json.loads(LocalStorage().resolve(call.response_path).read_bytes())
            assert raw["http_status"] == http_status
            retained = raw["provider_response"]
            assert key not in retained["body"] and "[redacted]" in retained["body"]
            assert retained["truncated"] is long_text
            assert retained["body"] == body.replace(key, "[redacted]")[:65536]
            if not long_text:
                assert json.loads(retained["body"])["error"]["code"] == error_code
