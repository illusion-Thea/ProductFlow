from __future__ import annotations

import json
import socket
from base64 import b64encode
from types import SimpleNamespace

import httpx
import pytest
from helpers import _make_demo_image_bytes

from productflow_backend.infrastructure.image import images_provider, remote_output
from productflow_backend.infrastructure.image.images_provider import OpenAIImagesClient
from productflow_backend.infrastructure.model_gateway import ProviderResponseFailure, UnknownProviderOutcome
from productflow_backend.infrastructure.provider_config import ResolvedImageProviderConfig
from productflow_backend.infrastructure.provider_diagnostics import REQUEST_ID_HEADERS, request_id
from productflow_backend.infrastructure.provider_transport import single_request_http_client


def image_client(timeout=None):
    return OpenAIImagesClient(ResolvedImageProviderConfig(
        provider_kind="openai_images", model="gpt-image-2.6-sunburst", api_key="private-fixture-key",
        base_url="https://provider.invalid/v1", request_timeout_seconds=timeout,
    ))


def mock_api(monkeypatch, handler):
    requests = []

    def respond(request):
        requests.append(request)
        return handler(request)

    monkeypatch.setattr(images_provider, "single_request_http_client",
                        lambda seconds: httpx.Client(transport=httpx.MockTransport(respond),
                                                     timeout=httpx.Timeout(seconds, connect=10)))
    return requests


@pytest.mark.parametrize("header", REQUEST_ID_HEADERS)
@pytest.mark.parametrize("method", ["generate", "edit"])
def test_sdk_receipt_request_id_headers(configured_env, monkeypatch, header, method):
    content = _make_demo_image_bytes()
    calls = mock_api(monkeypatch, lambda _: httpx.Response(
        200, json={"data": [{"b64_json": b64encode(content).decode()}], "id": "body-fallback"},
        headers={header: "upstream-request", "set-cookie": "secret"},
    ))
    kwargs = {"image": content} if method == "edit" else {}
    result = getattr(image_client(), method)(prompt="private prompt", size="1024x1024", **kwargs)[0]
    assert len(calls) == 1 and result.bytes_data == content
    assert result.provider_output_json["request_id"] == "upstream-request"
    assert result.provider_output_json["response_id"] == "body-fallback"
    assert result.provider_output_json["http_status"] == 200
    assert "set-cookie" not in result.provider_output_json["response_headers"]


def test_request_id_precedence_and_absence():
    assert request_id(SimpleNamespace(_request_id="sdk", id="body"), {"Request-ID": "header"}) == "sdk"
    assert request_id({"id": "body"}, {"Request-ID": "header"}) == "header"
    assert request_id({"id": "body"}) == "body"
    assert request_id({}) is None  # Never invent an upstream ID.


@pytest.mark.parametrize("data,phase,reason", [
    (None, "response_parse", "image_response_data_missing_or_invalid"),
    ([], "response_parse", "image_response_data_missing_or_invalid"),
    ({}, "response_parse", "image_response_data_missing_or_invalid"),
    ([{}], "image_decode", "image_response_output_missing"),
    ([{"b64_json": 123}], "image_decode", "image_base64_type_invalid"),
    ([{"b64_json": "!!!!"}], "image_decode", "base64"),
    ([{"b64_json": "aGVsbG8="}], "image_validation", "cannot identify image"),
])
def test_200_invalid_output_retains_receipt(configured_env, monkeypatch, data, phase, reason):
    calls = mock_api(monkeypatch, lambda _: httpx.Response(
        200, json={"data": data}, headers={"request-id": "received-200", "authorization": "secret"},
    ))
    with pytest.raises(ProviderResponseFailure) as caught:
        image_client().generate(prompt="private prompt", size="1024x1024")
    error = caught.value
    assert not isinstance(error, UnknownProviderOutcome)
    assert error.__cause__ is not None and len(calls) == 1
    details = error.diagnostics
    assert details["provider_request_id"] == "received-200" and details["http_status"] == 200
    assert details["transport_phase"] == phase and reason in details["exception_message"]
    assert details["elapsed_ms"] >= 0 and "response_structure" in details
    assert "private prompt" not in json.dumps(details) and "authorization" not in details["response_headers"]


def test_200_malformed_json_keeps_header_id(configured_env, monkeypatch):
    calls = mock_api(monkeypatch, lambda _: httpx.Response(
        200, content=b'{"data":', headers={"x-requestid": "bad-json", "content-type": "application/json"},
    ))
    with pytest.raises(ProviderResponseFailure) as caught:
        image_client().generate(prompt="test", size="1024x1024")
    assert len(calls) == 1 and caught.value.request_id == "bad-json"
    assert caught.value.diagnostics["transport_phase"] == "response_parse"
    assert caught.value.diagnostics["exception_type"] == "JSONDecodeError"


def public_dns(monkeypatch, *addresses):
    lookups = []

    def resolve(host, port, **kwargs):
        lookups.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in addresses]

    monkeypatch.setattr(remote_output.socket, "getaddrinfo", resolve)
    return lookups


def test_url_output_pins_public_ip_and_uses_no_credentials(configured_env, monkeypatch, caplog):
    caplog.set_level("INFO")
    content = _make_demo_image_bytes()
    lookups = public_dns(monkeypatch, "93.184.216.34")
    downloads = []

    def fetch(request):
        downloads.append(request)
        assert request.url.host == "93.184.216.34"
        assert request.headers["host"] == "cdn.example"
        assert request.extensions["sni_hostname"] == "cdn.example"
        assert request.extensions["timeout"]["read"] <= remote_output.DOWNLOAD_TIMEOUT_SECONDS
        assert "authorization" not in request.headers and "cookie" not in request.headers
        return httpx.Response(200, content=content)

    monkeypatch.setattr(remote_output, "output_transport", lambda: httpx.MockTransport(fetch))
    calls = mock_api(monkeypatch, lambda _: httpx.Response(200, json={
        "id": "body-fallback", "data": [{"url": "https://cdn.example/image.png?token=private-signed-query"}],
    }))
    result = image_client().generate(prompt="private prompt", size="1024x1024")[0]
    assert result.bytes_data == content and result.mime_type == "image/png"
    assert result.provider_output_json["request_id"] == "body-fallback"
    assert lookups == ["cdn.example"] and len(downloads) == len(calls) == 1
    assert "private-signed-query" not in caplog.text
    assert "private-signed-query" not in json.dumps(result.provider_output_json)


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://cdn.example/a", "https://user:password@cdn.example/a",
    "https://cdn.example:8443/a", "https://cdn.example/a#fragment",
])
def test_unsafe_url_rejected_before_dns(monkeypatch, url):
    def forbidden(*args, **kwargs):
        pytest.fail("unsafe URL reached DNS")

    monkeypatch.setattr(remote_output.socket, "getaddrinfo", forbidden)
    with pytest.raises(ValueError):
        remote_output.public_image_url(url)


@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.0.0.1", "169.254.169.254", "192.168.1.1", "::1", "fc00::1",
    "fe80::1", "::ffff:127.0.0.1", "0.0.0.0", "224.0.0.1",
    "64:ff9b::7f00:1", "2002:7f00:1::", "2001::7f00:1",
])
def test_private_dns_answer_rejected_even_when_mixed(monkeypatch, address):
    public_dns(monkeypatch, "93.184.216.34", address)
    with pytest.raises(ValueError, match="not_public"):
        remote_output.public_image_url("https://cdn.example/a")


@pytest.mark.parametrize("failure", ["redirect", "oversized", "stream_oversized", "timeout", "invalid"])
def test_download_failure_is_received_response_failure(configured_env, monkeypatch, failure):
    public_dns(monkeypatch, "93.184.216.34")
    monkeypatch.setattr(remote_output, "MAX_IMAGE_BYTES", 100)
    downloads = []

    def fetch(request):
        downloads.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("timed out at https://cdn.example/a?token=secret")
        if failure == "redirect":
            return httpx.Response(302, headers={"location": "http://127.0.0.1/admin"})
        if failure == "oversized":
            return httpx.Response(200, headers={"content-length": "101"}, content=b"x")
        if failure == "stream_oversized":
            return httpx.Response(200, content=b"x" * 101, headers={"transfer-encoding": "chunked"})
        return httpx.Response(200, content=b"not an image")

    monkeypatch.setattr(remote_output, "output_transport", lambda: httpx.MockTransport(fetch))
    calls = mock_api(monkeypatch, lambda _: httpx.Response(
        200, json={"data": [{"url": "https://cdn.example/a"}]}, headers={"request-id": "download-receipt"},
    ))
    with pytest.raises(ProviderResponseFailure) as caught:
        image_client().generate(prompt="test", size="1024x1024")
    assert len(calls) == len(downloads) == 1
    assert caught.value.request_id == "download-receipt" and caught.value.diagnostics["http_status"] == 200
    assert caught.value.diagnostics["transport_phase"] == ("image_validation" if failure == "invalid"
                                                         else "image_download")
    assert "token=secret" not in json.dumps(caught.value.diagnostics)


@pytest.mark.parametrize("seconds", [240, 300, 75])
def test_http_client_timeout_matches_explicit_config(configured_env, seconds):
    with single_request_http_client(seconds) as http:
        assert http.timeout.read == http.timeout.write == http.timeout.pool == seconds
        assert http.timeout.connect == 10 and http.follow_redirects is False
    with image_client(seconds)._client() as sdk:
        assert sdk.max_retries == 0
        assert sdk.timeout == sdk._client.timeout
        assert sdk._client.timeout.read == sdk._client.timeout.write == sdk._client.timeout.pool == seconds


@pytest.mark.parametrize("method,seconds", [("generate", 300), ("edit", 240)])
def test_request_timeout_defaults_reach_transport(configured_env, monkeypatch, method, seconds):
    content = _make_demo_image_bytes()
    calls = mock_api(monkeypatch, lambda _: httpx.Response(
        200, json={"data": [{"b64_json": b64encode(content).decode()}]},
    ))
    getattr(image_client(), method)(prompt="test", size="1024x1024",
                                   **({"image": content} if method == "edit" else {}))
    assert calls[0].extensions["timeout"] == {"connect": 10, "read": seconds, "write": seconds, "pool": seconds}
