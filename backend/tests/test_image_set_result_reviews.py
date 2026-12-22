from __future__ import annotations

import base64
import hashlib
import json
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import func, select
from test_image_set_analysis import count_calls, run_local, run_model
from test_image_set_reference_revisions import completed
from test_image_set_workflow_execution import client as client
from test_image_set_workflow_execution import execution_client as execution_client
from test_image_set_workflow_persistence import patch, wh

from productflow_backend.config import get_settings
from productflow_backend.domain.image_set_result_reviews import REVIEW_RULES_VERSION
from productflow_backend.domain.image_set_workflow_execution import OUTPUTS
from productflow_backend.domain.model_execution import canonical_hash
from productflow_backend.infrastructure.db.execution_models import ExecutionArtifact, ExecutionOperation, ModelCall
from productflow_backend.infrastructure.db.models import ProviderBinding, ProviderProfile
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.text.image_set_workflow import ImageSetWorkflowTransport


def review_url(root, source):
    return f"/api/image-sets/{root['id']}/composites/{source['id']}"


@pytest.mark.parametrize("include_reference", [False, True])
def test_review_pins_real_source_and_reports_files_separately(client, include_reference):
    root, context, url, draft, _, source = completed(client)
    assert patch(client, url, draft, copy="后改草稿文字", visual_prompt="后改画面").status_code == 200
    prefix = review_url(root, source)
    status = client.get(prefix + "/review-status").json()
    assert status["composite_id"] == source["id"] and status["admission"]["can_submit"]
    assert status["reference_available"] and count_calls() == 1
    key, payload = wh(client), {"include_reference": include_reference}
    accepted = client.post(prefix + "/reviews", headers=key, json=payload)
    assert accepted.status_code == 202, accepted.text
    assert client.post(prefix + "/reviews", headers=key, json=payload).json() == accepted.json()
    assert client.post(prefix + "/reviews", headers=wh(client), json=payload).status_code == 409
    identifier = accepted.json()["operation_id"]
    with get_session_factory()() as session:
        snapshot = session.get(ExecutionOperation, identifier).input_snapshot_json
    assert snapshot["copy"] == source["copy"] and snapshot["visual_prompt"] == source["prompt"]
    assert snapshot["context_id"] == context["id"] and snapshot["review_source_operation_id"]
    assert snapshot["rules_version"] == REVIEW_RULES_VERSION
    assert [a["role"] for a in snapshot["assets"]] == (
        ["product_original", "target_reference", "selected_composite"]
        if include_reference
        else ["product_original", "selected_composite"]
    )
    facts = snapshot["review_file_facts"]
    assert facts["sha256"] == hashlib.sha256(client.get(source["download_url"]).content).hexdigest()
    assert (facts["width"], facts["height"], facts["format"]) == (source["width"], source["height"], "PNG")
    assert not client.get(prefix + "/review-status").json()["admission"]["can_submit"]
    run_model(identifier)
    run_model(identifier)
    run_local(identifier)
    report = client.get(prefix + "/reviews").json()[0]
    assert report["document"]["file_facts"] == facts and report["rules_version"] == REVIEW_RULES_VERSION
    assert len(report["document"]["items"]) == 6 and report["is_mock"] and not report["historical"]
    assert {item["status"] for item in report["document"]["items"]} == {"unverifiable"}
    assert report["composite_sha256"] == source["sha256"] and count_calls() == 2
    later = client.post(prefix + "/reviews", headers=wh(client), json=payload)
    assert later.status_code == 202
    run_model(later.json()["operation_id"])
    run_local(later.json()["operation_id"])
    reports = client.get(prefix + "/reviews").json()
    assert len(reports) == 2 and reports[1] == report and count_calls() == 3
    with get_session_factory()() as session:
        assert len(list(session.scalars(select(ModelCall).where(ModelCall.modality == "image")))) == 1


@pytest.mark.parametrize("invalid", ["missing_category", "wrong_image", "invented_files", "missing_location"])
def test_invalid_review_preserves_raw_response_without_report_or_image_call(client, monkeypatch, invalid):
    root, _, _, _, _, source = completed(client)
    prefix = review_url(root, source)
    accepted = client.post(prefix + "/reviews", headers=wh(client), json={}).json()
    original = ImageSetWorkflowTransport.mock_result

    def response(permit):
        raw = json.loads(original(permit).payload)
        document = json.loads(raw["output"][0]["content"][0]["text"])
        if invalid == "missing_category":
            document["items"].pop()
        elif invalid == "wrong_image":
            document["composite_id"] = root["id"]
        elif invalid == "invented_files":
            document["file_facts"] = {"width": 999}
        else:
            del document["items"][0]["location"]
        return ImageSetWorkflowTransport.mock_response(permit, document)

    monkeypatch.setattr(ImageSetWorkflowTransport, "mock_result", staticmethod(response))
    run_model(accepted["operation_id"])
    run_local(accepted["operation_id"])
    assert client.get(prefix + "/reviews").json() == [] and count_calls() == 2
    assert client.get(source["download_url"]).status_code == 200
    assert client.get(prefix + "/review-status").json()["operation"]["state"] == "failed"
    assert client.post(prefix + "/image-revisions", headers=wh(client)).status_code == 201
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(ExecutionArtifact)) == 2
        assert all(call.outcome == "succeeded" for call in session.scalars(select(ModelCall)))


def test_missing_multimodal_capability_does_not_hide_history_or_download(client):
    root, _, _, _, _, source = completed(client)
    prefix = review_url(root, source)
    accepted = client.post(prefix + "/reviews", headers=wh(client), json={}).json()
    run_model(accepted["operation_id"])
    run_local(accepted["operation_id"])
    with get_session_factory()() as session, session.begin():
        profile = ProviderProfile(name="image-only fixture", api_key="fixture-not-real",
                                  capabilities_json=["image_generation"], default_models_json={})
        session.add(profile)
        session.flush()
        binding = session.scalar(select(ProviderBinding).where(ProviderBinding.purpose == "text"))
        binding.provider_kind, binding.provider_profile_id = "openai", profile.id
    status = client.get(prefix + "/review-status").json()
    assert status["provider_error"] and not status["admission"]["can_submit"]
    assert client.post(prefix + "/reviews", headers=wh(client), json={}).status_code == 409
    assert len(client.get(prefix + "/reviews").json()) == 1
    assert client.get(source["download_url"]).status_code == 200 and count_calls() == 2


def test_legacy_frozen_review_rules_remain_readable(client, monkeypatch):
    root, _, _, _, _, source = completed(client)
    schema = OUTPUTS["result_review"].model_json_schema()
    old_rules = {
        "rules_version": "slot_text_result_review_v1",
        "workflow_instructions": "原有冻结规则",
        "response_schema": schema,
        "rules_sha256": canonical_hash({"instructions": "原有冻结规则", "schema": schema}),
    }
    monkeypatch.setattr("productflow_backend.application.image_sets.workflow_inputs.rules", lambda _: old_rules)
    prefix = review_url(root, source)
    accepted = client.post(prefix + "/reviews", headers=wh(client), json={}).json()
    run_model(accepted["operation_id"])
    run_local(accepted["operation_id"])
    monkeypatch.setattr(get_settings(), "image_set_reference_workflow_enabled", False)
    report = client.get(prefix + "/reviews").json()[0]
    assert "file_facts" not in report["document"] and report["rules_version"].endswith("_v1")
    assert not client.get(prefix + "/review-status").json()["admission"]["can_submit"]
    assert count_calls() == 2


def test_sdk_review_with_optional_target_receives_three_exact_images(client, monkeypatch):
    root, _, _, _, _, source = completed(client)
    monkeypatch.setattr(get_settings(), "execution_stub_only", False)
    monkeypatch.setattr(get_settings(), "image_set_real_request_limit", 1)
    with get_session_factory()() as session, session.begin():
        profile = ProviderProfile(name="isolated review transport", api_key="fixture-not-real",
                                  base_url="https://provider.invalid/v1", capabilities_json=["text_responses"],
                                  default_models_json={"brief_model": "fixture-vision"})
        session.add(profile)
        session.flush()
        binding = session.scalar(select(ProviderBinding).where(ProviderBinding.purpose == "text"))
        binding.provider_kind, binding.provider_profile_id = "openai", profile.id
    accepted = client.post(review_url(root, source) + "/reviews", headers=wh(client),
                           json={"include_reference": True})
    assert accepted.status_code == 202, accepted.text
    identifier = accepted.json()["operation_id"]
    with get_session_factory()() as session:
        snapshot = session.get(ExecutionOperation, identifier).input_snapshot_json
    mock = ImageSetWorkflowTransport.mock_result(SimpleNamespace(snapshot=snapshot, call_id="fixture"))
    requests = []

    def respond(request):
        assert request.url.host == "provider.invalid"
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "resp-review", "object": "response", "created_at": 1,
                              "status": "completed", "model": "fixture-vision",
                              "output": json.loads(mock.payload)["output"]})

    monkeypatch.setattr("productflow_backend.infrastructure.text.image_set_analysis.single_request_http_client",
                        lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    run_model(identifier)
    run_model(identifier)
    run_local(identifier)
    assert len(requests) == 1 and count_calls() == 2
    content = requests[0]["input"][0]["content"]
    info = json.loads(content[0]["text"])
    assert [a["role"] for a in info["images"]] == ["product_original", "target_reference", "selected_composite"]
    assert info["file_facts"] == snapshot["review_file_facts"] and info["copy"] == source["copy"]
    for asset, image in zip(snapshot["assets"], content[1:], strict=True):
        assert image["type"] == "input_image"
        content_hash = hashlib.sha256(base64.b64decode(image["image_url"].split(",", 1)[1])).hexdigest()
        assert content_hash == asset["normalized_sha256"]
    assert client.get(review_url(root, source) + "/reviews").json()[0]["document"]["composite_id"] == source["id"]
