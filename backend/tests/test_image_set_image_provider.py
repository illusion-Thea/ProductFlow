from __future__ import annotations

import base64
import io

import httpx
import pytest
from PIL import Image
from sqlalchemy import select
from test_composition_rendering import render_input as render_input
from test_image_set_analysis import client as client
from test_image_set_analysis import count_calls
from test_image_set_generation import finish_image, round_detail, start
from test_image_set_generation import generation_ready as generation_ready
from test_image_set_image_revisions import confirm, revision

from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.execution_models import ModelCall
from productflow_backend.infrastructure.db.models import ProviderBinding, ProviderProfile
from productflow_backend.infrastructure.db.session import get_session_factory


def images_binding(monkeypatch, *, style=None):
    monkeypatch.setattr(get_settings(), "execution_stub_only", False)
    monkeypatch.setattr(get_settings(), "prototype_execution_enabled", False)
    monkeypatch.setattr(get_settings(), "image_set_real_request_limit", 1)
    with get_session_factory()() as session, session.begin():
        profile = ProviderProfile(name="mock HTTP images only", api_key="not-a-real-key",
            base_url="https://provider.invalid/v1", capabilities_json=["image_images"],
            default_models_json={"image_model": "gpt-image-fixture"})
        session.add(profile)
        session.flush()
        binding = session.scalar(select(ProviderBinding).where(ProviderBinding.purpose == "image"))
        binding.provider_kind, binding.provider_profile_id = "openai_images", profile.id
        binding.model_settings_json = {"model": "gpt-image-fixture"}
        binding.config_json = {"images_quality": "medium", "images_style": style}
        return profile.id


@pytest.mark.parametrize("http_status", [200, 429, 500, 408])
def test_images_sdk_sends_original_once_keeps_usage_request_id_and_unknown_cost(
    client, generation_ready, monkeypatch, http_status,
):
    images_binding(monkeypatch)
    root = generation_ready
    response = start(client, root)
    assert response.status_code == 202, response.text
    generation = response.json()
    requests = []
    output = io.BytesIO()
    Image.new("RGB", (64, 96), (100, 80, 170)).save(output, format="PNG")

    def respond(request):
        requests.append(request)
        if http_status != 200:
            return httpx.Response(http_status, json={"error": {"message": "synthetic rejection"}},
                                  headers={"x-request-id": "req-image-fixture"})
        return httpx.Response(200, json={"created": 1, "data": [
            {"b64_json": base64.b64encode(output.getvalue()).decode()}],
            "usage": {"input_tokens": 20, "output_tokens": 30, "total_tokens": 50}},
            headers={"x-request-id": "req-image-fixture"})

    monkeypatch.setattr("productflow_backend.infrastructure.image.images_provider.single_request_http_client",
                        lambda seconds: httpx.Client(transport=httpx.MockTransport(respond),
                                                     timeout=httpx.Timeout(seconds, connect=10)))
    op_id = generation["items"][0]["operation"]["id"]
    finish_image(op_id)
    finish_image(op_id)
    assert len(requests) == count_calls() == 1
    request = requests[0]
    assert request.url.path == "/v1/images/edits"
    assert b'name="n"\r\n\r\n1\r\n' in request.content
    assert b'name="image"; filename="original-1.png"' in request.content
    assert b'name="quality"\r\n\r\nmedium\r\n' in request.content
    assert b'\x89PNG\r\n\x1a\n' in request.content
    assert b"Hello" not in request.content  # Copy is rendered locally, never sent for rasterized text.
    assert request.extensions["timeout"] == {"connect": 10, "read": 180, "write": 180, "pool": 180}
    item = round_detail(client, root, generation)["items"][0]
    expected = {200: "succeeded", 429: "failed", 500: "unknown", 408: "unknown"}[http_status]
    assert item["operation"]["state"] == expected
    with get_session_factory()() as session:
        call = session.scalar(select(ModelCall))
        assert call.provider_request_id == "req-image-fixture"
        assert call.cost_state == "unconfirmed" and call.cost_actual is None
        assert call.outcome == expected
        if http_status == 200:
            assert call.usage_json["total_tokens"] == 50 and item["composite"]["width"] == 800
        else:
            assert item["composite"] is None


def test_rejects_unsupported_style_before_acceptance_without_silent_parameter_drop(
    client, generation_ready, monkeypatch,
):
    images_binding(monkeypatch, style="vivid")
    response = start(client, generation_ready)
    assert response.status_code == 409 and "images_style" in response.text and count_calls() == 0


@pytest.mark.parametrize("revision_status", [200, 500])
def test_revision_sdk_uses_selected_jpeg_base_first_and_original_second_without_resend(
    client, generation_ready, monkeypatch, revision_status,
):
    images_binding(monkeypatch)
    monkeypatch.setattr(get_settings(), "image_set_real_request_limit", 2)
    original_output = io.BytesIO()
    Image.new("RGB", (64, 96), (170, 40, 80)).save(original_output, format="JPEG")
    requests = []

    def respond(request):
        requests.append(request)
        if len(requests) == 2 and revision_status != 200:
            return httpx.Response(revision_status, json={"error": {"message": "synthetic unknown"}})
        return httpx.Response(200, json={"created": 1, "data": [
            {"b64_json": base64.b64encode(original_output.getvalue()).decode()}]},
            headers={"x-request-id": f"req-revision-fixture-{len(requests)}"})

    monkeypatch.setattr("productflow_backend.infrastructure.image.images_provider.single_request_http_client",
                        lambda *args: httpx.Client(transport=httpx.MockTransport(respond)))
    root = generation_ready
    generation = start(client, root).json()
    finish_image(generation["items"][0]["operation"]["id"])
    source = round_detail(client, root, generation)["items"][0]["composite"]
    prefix, draft = revision(client, root, source)
    assert client.get(draft["source_base_url"]).headers["content-type"] == "image/jpeg"
    accepted = confirm(client, prefix, draft)
    assert accepted.status_code == 202, accepted.text
    finish_image(accepted.json()["operation_id"])
    finish_image(accepted.json()["operation_id"])
    assert len(requests) == count_calls() == 2
    content = requests[1].content
    assert content.index(b'filename="source-base.jpg"') < content.index(b'filename="original-1.png"')
    assert b"Content-Type: image/jpeg" in content and original_output.getvalue() in content
    assert content.count(b"filename=") == 2 and b'name="n"\r\n\r\n1\r\n' in content
    assert "商品事实只依据第二张".encode() in content and b"Hello" not in content
    result = round_detail(client, root, generation)["items"][0]
    assert result["operation"]["state"] == ("succeeded" if revision_status == 200 else "unknown")
    assert result["current_composite"] is None
