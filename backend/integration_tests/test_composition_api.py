import hashlib
import json
from pathlib import Path
from uuid import uuid4

import pytest
from composition_support import call_evidence, confirm_local, local_draft, post, start_composition
from sqlalchemy import select
from test_execution_vertical import drain_inline

from productflow_backend.domain.model_execution import canonical_hash
from productflow_backend.infrastructure.db.execution_models import ExecutionArtifact, ExecutionAttempt, ExecutionStage
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.storage import LocalStorage
from productflow_backend.infrastructure.verification import manifest


def file_hashes(task):
    identifiers = [row["id"] for row in task["artifacts"]]
    with get_session_factory()() as session:
        rows = session.scalars(select(ExecutionArtifact).where(ExecutionArtifact.id.in_(identifiers)))
        return {
            row.id: hashlib.sha256(LocalStorage().resolve(row.storage_path).read_bytes()).hexdigest() for row in rows
        }


def test_composition_digest_resolution_preserves_each_original_action_without_model_requests(synthetic_case):
    client, url, operations, template = start_composition(synthetic_case)
    drain_inline(operations)
    _, source = local_draft(client, url, template)
    before_calls = call_evidence(synthetic_case["experiment_run_id"])

    def resolve_action(action, root_id, method, path, payload, expected_status):
        scope = {"root_kind": "composition", "root_id": root_id, "action": action}
        resolution = {**scope, "payload_sha256": canonical_hash(payload)}
        task_before = client.get(url).json()
        closed_key = str(uuid4())
        closed = client.post(f"/api/execution-requests/{closed_key}/resolve", json=resolution)
        assert closed.status_code == 200 and closed.json() == {"status": "closed"}, closed.text
        late = client.request(method, path, json=payload, headers={"Idempotency-Key": closed_key})
        assert late.status_code == 409 and late.json()["detail"] == "submission_closed", late.text
        assert client.get(url).json() == task_before

        accepted_key = str(uuid4())
        accepted = client.request(method, path, json=payload, headers={"Idempotency-Key": accepted_key})
        assert accepted.status_code == expected_status, accepted.text
        accepted_task = client.get(url).json()
        recovered = client.post(f"/api/execution-requests/{accepted_key}/resolve", json=resolution)
        assert recovered.status_code == 200, recovered.text
        resource_id = accepted.json()["operation_id"] if action == "confirm" else task_before["id"]
        assert recovered.json() == {
            "status": "committed", "response": accepted.json(),
            "response_status": expected_status, "resource_id": resource_id,
        }
        assert client.get(f"/api/execution-requests/{accepted_key}", params=scope).json() == recovered.json()
        assert client.get(url).json() == accepted_task
        assert call_evidence(synthetic_case["experiment_run_id"]) == before_calls
        return accepted.json()

    collection = f"{url}/items/{source['item_id']}/composition-drafts"
    payload = {
        name: source[name]
        for name in (
            "base_artifact_id", "parent_composite_id", "copy_payload",
            "content_language", "template_version_id", "parameters",
        )
    }
    payload["expected_row_version"] = client.get(url).json()["row_version"]
    draft = resolve_action("create", source["item_id"], "POST", collection, payload, 201)
    draft_url = collection + "/" + draft["id"]
    draft = resolve_action("update", draft["id"], "PATCH", draft_url, {
        "expected_row_version": draft["row_version"], "copy_payload": draft["copy_payload"],
        "parameters": {**draft["parameters"], "font_size": 30},
    }, 200)
    prepared = resolve_action("preflight", draft["id"], "POST", draft_url + "/preflight", {
        "expected_row_version": draft["row_version"],
    }, 200)
    assert prepared["preflight"]["ready"]
    operation = resolve_action("confirm", draft["id"], "POST", draft_url + "/confirm", {
        "expected_row_version": client.get(url).json()["row_version"],
        "expected_draft_row_version": prepared["row_version"],
        "content_language": prepared["content_language"], "input_sha256": prepared["preflight"]["input_sha256"],
    }, 202)
    drain_inline([operation["operation_id"]])
    assert call_evidence(synthetic_case["experiment_run_id"]) == before_calls


def test_four_independent_edits_preserve_all_bases_other_slots_and_request_counts(synthetic_case):
    client, url, operations, template = start_composition(synthetic_case)
    drain_inline(operations)
    text, parameters = "本地文字", {"font_size": 32, "text_height": 480, "padding": 32, "text_color": "#202020"}
    draft_url, draft = local_draft(client, url, template, text=text, params=parameters)
    initial, _ = confirm_local(client, url, draft_url, draft)
    drain_inline([initial["operation_id"]])
    evidence = []
    for field, value in (("text", "只改文字"), ("font_size", 40), ("text_color", "#A02040"), ("padding", 40)):
        before = client.get(url).json()
        hashes_before = file_hashes(before)
        calls_before = call_evidence(synthetic_case["experiment_run_id"])
        parent = before["composites"][-1]
        if field == "text":
            text = value
        else:
            parameters = {**parameters, field: value}
        draft_url, draft = local_draft(client, url, template, text=text, params=parameters)
        operation, _ = confirm_local(client, url, draft_url, draft)
        drain_inline([operation["operation_id"]])
        after = client.get(url).json()
        result = after["composites"][-1]
        assert len(after["composites"]) == len(before["composites"]) + 1
        assert result["item_id"] == parent["item_id"] and result["parent_composite_id"] == parent["id"]
        assert after["composites"][:-1] == before["composites"]
        assert result["base_artifact_id"] == parent["base_artifact_id"]
        if field == "text":
            assert result["parameters"] == parent["parameters"]
            assert result["copy_payload"]["content"]["text"] == value
        else:
            assert result["copy_payload"] == parent["copy_payload"]
            assert {key for key in result["parameters"] if result["parameters"][key] != parent["parameters"][key]} == {
                field
            }
        hashes_after = file_hashes(after)
        assert {key: hashes_after[key] for key in hashes_before} == hashes_before
        calls_after = call_evidence(synthetic_case["experiment_run_id"])
        assert calls_before == calls_after
        assert sum(row[1] == "text" for row in calls_after["ledger"]) == 1
        assert sum(row[1] == "image" for row in calls_after["ledger"]) == 10
        for composite in after["composites"]:
            preview, download = client.get(composite["content_url"]), client.get(composite["download_url"])
            assert preview.status_code == download.status_code == 200
            assert preview.content == download.content
            assert hashlib.sha256(preview.content).hexdigest() == composite["sha256"]
        evidence.append(
            {
                "changed_field": field,
                "new_composite": result,
                "hashes_before": hashes_before,
                "hashes_after": hashes_after,
                "calls_before": calls_before,
                "calls_after": calls_after,
            }
        )
    path = Path(manifest()["run_root"]) / f"evidence/composition-four-edits-{synthetic_case['experiment_run_id']}.json"
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")


@pytest.mark.parametrize("language", ["zh-CN", "ms-MY", "id-ID", "fil-PH"])
def test_composites_and_local_changes_add_zero_requests(synthetic_case, language):
    client, url, operations, template = start_composition(synthetic_case, language=language)
    drain_inline(operations)
    task = client.get(url).json()
    assert task["business_state"] == "awaiting_output_confirmation", task
    assert len(task["composites"]) == 10
    assert all(row["is_original_composite"] and row["content_language"] == language for row in task["composites"])
    original = {row["item_id"]: row for row in task["composites"]}
    before = call_evidence(synthetic_case["experiment_run_id"])
    assert len(before["ledger"]) == len(before["transport"]) == 11
    draft_url, draft = local_draft(
        client,
        url,
        template,
        text="本地改字" if language == "zh-CN" else "Local café",
        params={"font_size": 40, "text_color": "#A02040", "padding": 40},
    )
    operation, payload = confirm_local(client, url, draft_url, draft)
    assert operation["kind"] == "local_composition"
    drain_inline([operation["operation_id"]])
    task = client.get(url).json()
    latest = task["composites"][-1]
    assert len(task["composites"]) == 11 and not latest["is_original_composite"]
    assert latest["base_artifact_id"] == original[latest["item_id"]]["base_artifact_id"]
    assert latest["origin_base_attempt_id"] == original[latest["item_id"]]["attempt_id"]
    assert call_evidence(synthetic_case["experiment_run_id"]) == before
    for old in original.values():
        assert next(row for row in task["composites"] if row["id"] == old["id"]) == old
    with get_session_factory()() as session:
        attempt = session.scalar(
            select(ExecutionAttempt).where(ExecutionAttempt.operation_id == operation["operation_id"])
        )
        assert {
            row.kind for row in session.scalars(select(ExecutionStage).where(ExecutionStage.attempt_id == attempt.id))
        } == {"local_compose", "local_store"}
    preview, download = client.get(latest["content_url"]), client.get(latest["download_url"])
    assert preview.status_code == download.status_code == 200
    assert preview.content == download.content
    assert hashlib.sha256(preview.content).hexdigest() == latest["sha256"]
    assert "attachment" in download.headers["content-disposition"]
    status = client.get(url + "/status").json()
    assert "composites" not in status and "composition_drafts" not in status
    assert client.get(latest["content_url"].replace(latest["item_id"], str(uuid4()))).status_code == 404
    client.cookies.clear()
    assert client.get(latest["content_url"]).status_code == 401


def test_preflight_errors_stale_confirm_and_legacy_base(synthetic_case, monkeypatch):
    client, url, operations, template = start_composition(synthetic_case, legacy=True)
    drain_inline(operations)
    assert client.get(url).json()["composites"] == []
    before = call_evidence(synthetic_case["experiment_run_id"])
    draft_url, draft = local_draft(client, url, template, text="A" * 9000)
    result = post(client, draft_url + "/preflight", {"expected_row_version": draft["row_version"]})
    assert result["preflight"]["diagnostics"][0]["code"] == "text_overflow"
    assert not result["preflight"]["ready"]
    update = {
        "expected_row_version": draft["row_version"],
        "copy_payload": {"summary": "edit", "content": {"kind": "freeform", "text": "本地补合成"}},
        "parameters": {"font_size": 24},
    }
    response = client.patch(draft_url, json=update, headers={"Idempotency-Key": str(uuid4())})
    assert response.status_code == 200, response.text
    draft = response.json()
    operation, payload = confirm_local(client, url, draft_url, draft)
    assert (
        client.post(draft_url + "/confirm", json=payload, headers={"Idempotency-Key": str(uuid4())}).status_code == 409
    )
    drain_inline([operation["operation_id"]])
    task = client.get(url).json()
    assert len(task["composites"]) == 1 and task["composites"][0]["is_original_composite"] is False
    assert call_evidence(synthetic_case["experiment_run_id"]) == before
