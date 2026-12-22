from __future__ import annotations

import base64
import hashlib
import json
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select
from test_image_set_analysis import count_calls, run_local, run_model
from test_image_set_workflow_execution import client as client
from test_image_set_workflow_execution import execution_client as execution_client
from test_image_set_workflow_execution import operation, setup, submit
from test_image_set_workflow_failures import review, rewrite, sources

from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation, ModelCall
from productflow_backend.infrastructure.db.models import ProviderBinding, ProviderProfile
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.text.image_set_workflow import ImageSetWorkflowTransport


@pytest.mark.parametrize("task", ["reference_analysis", "prompt_rewrite", "result_review"])
@pytest.mark.parametrize("http_status", [200, 500])
def test_sdk_receives_exact_role_images_schema_and_only_one_request(client, monkeypatch, task, http_status):
    monkeypatch.setattr(get_settings(), "execution_stub_only", False)
    monkeypatch.setattr(get_settings(), "image_set_real_request_limit", 1)
    with get_session_factory()() as session, session.begin():
        profile = ProviderProfile(
            name="isolated HTTP mock",
            api_key="fixture-key-never-real",
            base_url="https://provider.invalid/v1",
            capabilities_json=["text_responses"],
            default_models_json={"brief_model": "fixture-vision"},
        )
        session.add(profile)
        session.flush()
        binding = session.scalar(select(ProviderBinding).where(ProviderBinding.purpose == "text"))
        binding.provider_kind, binding.provider_profile_id = "openai", profile.id
    if task == "reference_analysis":
        root, _, url, draft = setup(client)
        accepted = submit(client, url, draft)
    else:
        root, _, _, draft, composite_id, revision_id = sources(client)
        accepted = (
            rewrite(client, root, draft, revision_id)
            if task == "prompt_rewrite"
            else review(client, root, composite_id)
        )
    assert accepted.status_code == 202, accepted.text
    identifier = accepted.json()["operation_id"]
    with get_session_factory()() as session:
        snapshot = session.get(ExecutionOperation, identifier).input_snapshot_json
    assert len({asset["normalized_sha256"] for asset in snapshot["assets"]}) == 2
    mock = ImageSetWorkflowTransport.mock_result(SimpleNamespace(snapshot=snapshot, call_id="synthetic-response"))
    mock_output = json.loads(mock.payload)["output"]
    monkeypatch.setattr(
        "productflow_backend.infrastructure.text.image_set_workflow.INSTRUCTIONS", {task: "changed later"}
    )
    requests = []

    def respond(request):
        assert request.url.host == "provider.invalid"
        requests.append(json.loads(request.content))
        if http_status == 500:
            return httpx.Response(500, json={"error": {"message": "synthetic server failure"}})
        return httpx.Response(
            200,
            json={
                "id": "resp-scoped",
                "object": "response",
                "created_at": 1,
                "status": "completed",
                "model": "fixture-vision",
                "output": mock_output,
                "usage": {"input_tokens": 10, "output_tokens": 12, "total_tokens": 22},
            },
            headers={"x-request-id": "req-scoped"},
        )

    monkeypatch.setattr(
        "productflow_backend.infrastructure.text.image_set_analysis.single_request_http_client",
        lambda: httpx.Client(transport=httpx.MockTransport(respond)),
    )
    run_model(identifier)
    run_model(identifier)
    run_local(identifier)
    assert len(requests) == count_calls() == 1
    request = requests[0]
    assert request["instructions"] == snapshot["workflow_instructions"]
    assert request["text"]["format"]["schema"] == snapshot["response_schema"]
    assert request["text"]["format"]["name"] == f"slot_{task}_v1" and request["store"] is False
    content = request["input"][0]["content"]
    information = json.loads(content[0]["text"])
    roles = [asset["role"] for asset in information["images"]]
    assert roles == ["product_original", "target_reference" if task == "reference_analysis" else "selected_composite"]
    for source, image in zip(snapshot["assets"], content[1:], strict=True):
        assert image["type"] == "input_image"
        assert (
            hashlib.sha256(base64.b64decode(image["image_url"].split(",", 1)[1])).hexdigest()
            == source["normalized_sha256"]
        )
    assert information["copy"] == snapshot["copy"] and information["feedback"] == snapshot["feedback"]
    assert "normalized_path" not in content[0]["text"]
    assert operation(client, root, identifier)["state"] == ("succeeded" if http_status == 200 else "unknown")
    with get_session_factory()() as session:
        call = session.scalar(select(ModelCall))
        assert call.modality == "text" and call.cost_state == "unconfirmed" and call.cost_actual is None
        assert "fixture-key-never-real" not in json.dumps(call.model_snapshot_json)
        if http_status == 200:
            assert call.provider_request_id == "resp-scoped" and call.usage_json["total_tokens"] == 22
