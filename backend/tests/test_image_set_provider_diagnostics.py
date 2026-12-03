from __future__ import annotations

import json

import httpx
import pytest
from sqlalchemy import select
from test_image_set_analysis import client as client
from test_image_set_analysis import count_calls
from test_image_set_generation import finish_image, round_detail, start
from test_image_set_native import native_ready as native_ready

from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.execution_models import ModelCall
from productflow_backend.infrastructure.db.models import ProviderBinding, ProviderProfile
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.storage import LocalStorage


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
        lambda: httpx.Client(transport=httpx.MockTransport(respond)),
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
