import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from composition_support import call_evidence, post, start_composition
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from test_composition_api import file_hashes
from test_composition_execution import act, base_ready, expire_local, stage_info
from test_execution_vertical import drain_inline

from productflow_backend.application.composition import execution
from productflow_backend.application.execution.dispatch import execute_stage
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.execution_models import ExecutionAttempt, ExecutionStage
from productflow_backend.infrastructure.db.mask_models import MaskAsset
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.model_gateway import SyntheticTransport, UnknownProviderOutcome
from productflow_backend.infrastructure.verification import manifest


def prepared_mask(client, url, parent=None, *, status=201, **overrides):
    task = client.get(url).json()
    parent = parent or task["composites"][0]
    payload = {"expected_row_version": task["row_version"], "parent_composite_id": parent["id"],
               "base_artifact_id": parent["base_artifact_id"], "prompt": "Change the selected region to pink",
               "preview_width": 400, "preview_height": 400,
               "rect": {"x": 40, "y": 50, "width": 80, "height": 90}, **overrides}
    path = url + f"/items/{parent['item_id']}/masks"
    return post(client, path, payload, status), path, payload


def confirm_mask(client, url, mask, path, *, headers=None, status=202):
    payload = {"expected_row_version": client.get(url).json()["row_version"], "input_sha256": mask["input_sha256"]}
    return post(client, path + f"/{mask['id']}/confirm", payload, status, headers), payload


def fixture_ready(case, *, all_slots=True):
    client, url, operations, _ = start_composition(case)
    drain_inline(operations if all_slots else operations[:1])
    return client, url, operations


def test_mask_single_slot_new_base_original_layers_and_twelve_request_quota(synthetic_case):
    client, url, _ = fixture_ready(synthetic_case)
    before = client.get(url).json()
    hashes = file_hashes(before)
    calls = call_evidence(synthetic_case["experiment_run_id"])
    parent = before["composites"][0]
    mask, path, _ = prepared_mask(client, url, parent)
    assert call_evidence(synthetic_case["experiment_run_id"]) == calls
    key = {"Idempotency-Key": str(uuid4())}
    operation, payload = confirm_mask(client, url, mask, path, headers=key)
    assert post(client, path + f"/{mask['id']}/confirm", payload, 202, key) == operation
    confirm_mask(client, url, mask, path, status=409)
    drain_inline([operation["operation_id"]])
    after = client.get(url).json()
    result = next(row for row in after["composites"] if row["attempt_id"] == operation["attempt_id"])
    assert result["base_artifact_id"] != parent["base_artifact_id"]
    assert result["parent_composite_id"] == parent["id"]
    assert result["text_layer_version_id"] == parent["text_layer_version_id"]
    assert result["layout_version_id"] == parent["layout_version_id"]
    assert result["copy_payload"] == parent["copy_payload"] and not result["is_original_composite"]
    assert {row["id"]: row["first_attempt_id"] for row in after["slots"]} == {
        row["id"]: row["first_attempt_id"] for row in before["slots"]}
    assert [row for row in after["composites"] if row["id"] != result["id"]] == before["composites"]
    assert {key: file_hashes(after)[key] for key in hashes} == hashes
    comparison = result["layout_report"]["mask_comparison"]
    assert comparison["inside_changed_pixels"] == 160 * 180
    assert comparison["outside_changed_pixels"] == 0
    for row in (parent, result):
        assert client.get(row["content_url"]).content == client.get(row["download_url"]).content
    with get_session_factory()() as session:
        from productflow_backend.infrastructure.db.execution_models import ModelCall

        call = session.scalar(select(ModelCall).join(ExecutionStage).join(ExecutionAttempt).where(
            ExecutionAttempt.operation_id == operation["operation_id"]))
        sent = call.model_snapshot_json["resolved_input"]
        assert "composition" not in sent and "copy_payload" not in sent and "content_language" not in sent
        assert sent["mask_edit"]["source_base_artifact_id"] == parent["base_artifact_id"]
        assert sent["mask_edit"]["input_order"][0] == "base"
        assert sent["evidence"][0]["role"] == "product_original"
    calls_after = call_evidence(synthetic_case["experiment_run_id"])
    assert calls_after["image_reserved_count"] == 11 and len(calls_after["transport"]) == len(calls["transport"]) + 1
    for expected_count, expected_state in ((12, "succeeded"), (12, "dispatch_blocked")):
        mask2, path2, _ = prepared_mask(client, url, result)
        second, _ = confirm_mask(client, url, mask2, path2)
        drain_inline([second["operation_id"]])
        assert client.get(f"/api/prototype-operations/{second['operation_id']}").json()["state"] == expected_state
        assert call_evidence(synthetic_case["experiment_run_id"])["image_reserved_count"] == expected_count
    report = {"before": calls, "after_first": calls_after, "old_hashes": hashes, "comparison": comparison,
              "source_composite": parent, "result": result, "transport_input": sent}
    (Path(manifest()["run_root"]) / "evidence" / f"mask-isolation-{uuid4()}.json").write_text(json.dumps(report))


def test_mask_validation_ownership_immutability_and_concurrent_confirmation(synthetic_case):
    client, url, _ = fixture_ready(synthetic_case)
    task = client.get(url).json()
    parent, other = task["composites"][:2]
    before = call_evidence(synthetic_case["experiment_run_id"])
    prepared_mask(client, url, parent, status=409, base_artifact_id=other["base_artifact_id"])
    prepared_mask(client, url, parent, status=409, base_artifact_id=parent["artifact_id"])
    prepared_mask(client, url, parent, status=400, rect={"x": 0, "y": 0, "width": 900, "height": 2})
    mask, path, _ = prepared_mask(client, url, parent)
    assert call_evidence(synthetic_case["experiment_run_id"]) == before
    with get_session_factory()() as session:
        for sql in ("UPDATE mask_assets SET input_sha256='changed' WHERE id=:id",
                    "DELETE FROM mask_assets WHERE id=:id"):
            with pytest.raises(IntegrityError):
                session.execute(text(sql), {"id": mask["id"]})
            session.rollback()
        row = session.get(MaskAsset, mask["id"])
        invalid = MaskAsset(id=str(uuid4()), task_id=row.task_id, item_id=other["item_id"],
                            base_artifact_id=row.base_artifact_id, parent_composite_id=row.parent_composite_id,
                            input_sha256=row.input_sha256, snapshot_json=row.snapshot_json)
        session.add(invalid)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()
    payload = {"expected_row_version": client.get(url).json()["row_version"], "input_sha256": mask["input_sha256"]}
    def submit():
        return client.post(path + f"/{mask['id']}/confirm", json=payload, headers={"Idempotency-Key": str(uuid4())})
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: submit(), range(2)))
    assert sorted(row.status_code for row in responses) == [202, 409]
    operation = next(row.json() for row in responses if row.status_code == 202)
    drain_inline([operation["operation_id"]])
    assert call_evidence(synthetic_case["experiment_run_id"])["image_reserved_count"] == 11


def test_mask_unknown_never_resends_then_explicit_acknowledged_retry(synthetic_case, monkeypatch):
    client, url, _ = fixture_ready(synthetic_case)
    mask, path, _ = prepared_mask(client, url)
    operation, _ = confirm_mask(client, url, mask, path)
    original = SyntheticTransport.send
    def timeout(self, permit):
        original(self, permit)
        raise UnknownProviderOutcome("synthetic_response_lost")
    monkeypatch.setattr(SyntheticTransport, "send", timeout)
    drain_inline([operation["operation_id"]])
    before = call_evidence(synthetic_case["experiment_run_id"])
    drain_inline([operation["operation_id"]])
    assert call_evidence(synthetic_case["experiment_run_id"]) == before
    operation_url = f"/api/prototype-operations/{operation['operation_id']}"
    unknown = client.get(operation_url).json()
    assert unknown["state"] == "unknown"
    post(client, operation_url + "/retry", {"expected_row_version": unknown["row_version"]}, 409)
    act(client, operation["operation_id"], "close-wait")
    unknown = client.get(operation_url).json()
    post(client, operation_url + "/retry", {"expected_row_version": unknown["row_version"]}, 409)
    retry = post(client, operation_url + "/retry", {"expected_row_version": unknown["row_version"],
                 "acknowledge_possible_duplicate_charge": True}, 202)
    monkeypatch.setattr(SyntheticTransport, "send", original)
    drain_inline([retry["operation_id"]])
    assert call_evidence(synthetic_case["experiment_run_id"])["image_reserved_count"] == 12
    assert client.get(operation_url).json()["state"] == "unknown"
    assert client.get(f"/api/prototype-operations/{retry['operation_id']}").json()["state"] == "succeeded"


@pytest.mark.parametrize("after_send", [False, True])
def test_mask_cancel_prevents_dispatch_or_composition_and_retains_history(synthetic_case, after_send):
    client, url, _ = fixture_ready(synthetic_case)
    old = client.get(url).json()
    mask, path, _ = prepared_mask(client, url)
    operation, _ = confirm_mask(client, url, mask, path)
    def cancel():
        return post(client, url + "/cancel", {"expected_row_version": client.get(url).json()["row_version"]})
    if after_send:
        class CancelAfterResponse(SyntheticTransport):
            def send(self, permit):
                result = super().send(permit)
                cancel()
                return result
        identifier, generation, _ = stage_info(operation["operation_id"], "request")
        settings = get_settings()
        execute_stage(identifier, generation, settings.execution_environment_id, settings.execution_release_id,
                      CancelAfterResponse())
    else:
        cancel()
    drain_inline([operation["operation_id"]])
    after = client.get(url).json()
    assert after["composites"] == old["composites"]
    assert after["business_state"] == "cancelled"
    assert call_evidence(synthetic_case["experiment_run_id"])["image_reserved_count"] == (11 if after_send else 10)
    if after_send:
        assert any(row["attempt_id"] == operation["attempt_id"] and row["is_late"] for row in after["artifacts"])
    confirm_mask(client, url, mask, path, status=409)
    assert client.get(old["composites"][0]["download_url"]).status_code == 200


@pytest.mark.parametrize("end_then_repair", [False, True])
def test_mask_local_deadline_resume_and_ended_repair_never_call_model(synthetic_case, monkeypatch, end_then_repair):
    client, url, _ = fixture_ready(synthetic_case)
    mask, path, _ = prepared_mask(client, url)
    operation, _ = confirm_mask(client, url, mask, path)
    stage_id, generation, attempt_id = base_ready(operation["operation_id"])
    before = call_evidence(synthetic_case["experiment_run_id"])
    original = execution.compose
    def fail(*args):
        raise OSError("synthetic_local_failure")
    monkeypatch.setattr(execution, "compose", fail)
    execution.execute_compose(stage_id, generation)
    expire_local(stage_id)
    resumed = act(client, operation["operation_id"], "resume-local")
    assert resumed["attempt_id"] == attempt_id
    _, generation, _ = stage_info(operation["operation_id"], "compose")
    if end_then_repair:
        execution.execute_compose(stage_id, generation)
        expire_local(stage_id)
        act(client, operation["operation_id"], "end-local")
        repair = act(client, operation["operation_id"], "retry")
    else:
        repair = resumed
    monkeypatch.setattr(execution, "compose", original)
    drain_inline([repair["operation_id"]])
    assert call_evidence(synthetic_case["experiment_run_id"]) == before
    result = next(row for row in client.get(url).json()["composites"] if row["attempt_id"] == repair["attempt_id"])
    assert result["origin_base_attempt_id"] == attempt_id
    assert result["parent_composite_id"] == mask["parent_composite_id"]


def test_mask_ready_slot_during_initial_work_and_two_redis_workers(synthetic_case):
    from test_execution_delivery import message, processes, retire_prior_test_fixtures, state, wait_for

    from productflow_backend.infrastructure.outbox import execution_broker

    client, url, _ = fixture_ready(synthetic_case, all_slots=False)
    retire_prior_test_fixtures(synthetic_case["experiment_run_id"])
    mask, path, _ = prepared_mask(client, url)
    operation, _ = confirm_mask(client, url, mask, path)
    assert client.get(url).json()["business_state"] == "generating"
    identifier, generation, _ = stage_info(operation["operation_id"], "request")
    broker = execution_broker()
    with processes("verification_worker", "verification_worker", "outbox_publisher", "execution_scanner"):
        for _ in range(8):
            broker.enqueue(message(identifier, generation))
        wait_for(lambda: state(operation["operation_id"]) == "succeeded", timeout=35)
    evidence = call_evidence(synthetic_case["experiment_run_id"])
    assert len([row for row in evidence["transport"] if "mask_base_sha256" in row]) == 1
    composites = [row for row in client.get(url).json()["composites"] if row["attempt_id"] == operation["attempt_id"]]
    assert len(composites) == 1 and composites[0]["parent_composite_id"] == mask["parent_composite_id"]


@pytest.mark.parametrize("action", ["prepare", "confirm"])
def test_mask_lost_commit_lookup_replay_and_digest_resolution(synthetic_case, monkeypatch, action):
    from sqlalchemy.exc import DBAPIError
    from sqlalchemy.orm import Session

    from productflow_backend.domain.model_execution import canonical_hash
    from productflow_backend.presentation.schemas.prototype_masks import MaskPrepareRequest

    client, url, _ = fixture_ready(synthetic_case)
    mask, path, payload = prepared_mask(client, url)
    if action == "prepare":
        payload["expected_row_version"] = client.get(url).json()["row_version"]
        payload = MaskPrepareRequest.model_validate(payload).model_dump(mode="json")
        identifier, expected_status = mask["item_id"], 201
    else:
        path += f"/{mask['id']}/confirm"
        payload = {"expected_row_version": client.get(url).json()["row_version"], "input_sha256": mask["input_sha256"]}
        identifier, expected_status = mask["id"], 202
    before = call_evidence(synthetic_case["experiment_run_id"])
    key = str(uuid4())
    original = Session.commit

    def lost_ack(session):
        original(session)
        raise DBAPIError("COMMIT", {}, ConnectionError("synthetic_mask_acknowledgement_loss"))

    with monkeypatch.context() as patch:
        patch.setattr(Session, "commit", lost_ack)
        assert client.post(path, json=payload, headers={"Idempotency-Key": key}).status_code == 503
    scope = {"root_kind": "mask", "root_id": identifier, "action": action}
    lookup = client.get(f"/api/execution-requests/{key}", params=scope)
    assert lookup.status_code == 200 and lookup.json()["status"] == "committed"
    response = lookup.json()["response"]
    assert post(client, path, payload, expected_status, {"Idempotency-Key": key}) == response
    resolution = {**scope, "payload_sha256": canonical_hash(payload)}
    assert post(client, f"/api/execution-requests/{key}/resolve", resolution)["response"] == response
    closed_key = str(uuid4())
    assert post(client, f"/api/execution-requests/{closed_key}/resolve", resolution) == {"status": "closed"}
    late = client.post(path, json=payload, headers={"Idempotency-Key": closed_key})
    assert late.status_code == 409 and late.json()["detail"] == "submission_closed"
    assert call_evidence(synthetic_case["experiment_run_id"]) == before
    if action == "confirm":
        drain_inline([response["operation_id"]])
