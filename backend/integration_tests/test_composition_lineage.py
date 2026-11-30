from uuid import uuid4

from composition_support import call_evidence, confirm_local, local_draft, post, start_composition
from execution_support import deliver
from test_composition_execution import act, base_ready, stage_info
from test_execution_vertical import drain_inline
from test_retry_lineage import LostResponseTransport
from test_retry_lineage import act as lineage_action

from productflow_backend.application.composition import execution
from productflow_backend.application.execution.submission import accept_operation
from productflow_backend.domain.composition import CompositionError
from productflow_backend.infrastructure.db.execution_models import ExecutionAttempt, ExecutionOperation
from productflow_backend.infrastructure.db.session import get_session_factory


def confirmation(client, url, path, draft):
    prepared = post(client, path + "/preflight", {"expected_row_version": draft["row_version"]})
    return client.post(
        path + "/confirm",
        json={
            "expected_row_version": client.get(url).json()["row_version"],
            "expected_draft_row_version": prepared["row_version"],
            "content_language": prepared["content_language"],
            "input_sha256": prepared["preflight"]["input_sha256"],
        },
        headers={"Idempotency-Key": str(uuid4())},
    )


def test_composition_uses_completed_source_lineage_and_preserves_other_unknown_guards(synthetic_case, monkeypatch):
    client, url, operations, template = start_composition(synthetic_case)
    stage_id, generation, _ = stage_info(operations[0], "request")
    deliver(stage_id, generation, LostResponseTransport())
    lineage_action(operations[0], "close-wait")
    successor = lineage_action(operations[0])
    _, _, source_attempt_id = base_ready(successor)
    with get_session_factory()() as session:
        item_id = session.get(ExecutionOperation, successor).item_id
    path, draft = local_draft(client, url, template, item_id=item_id)
    rejected = confirmation(client, url, path, draft)
    assert rejected.status_code == 409 and rejected.json()["detail"] == "composition_source_not_terminal"
    drain_inline([successor, *operations[1:]])
    before = call_evidence(synthetic_case["experiment_run_id"])
    assert before["image_reserved_count"] == 11
    accepted, _ = confirm_local(client, url, path, draft)
    compose_id, compose_generation, attempt_id = stage_info(accepted["operation_id"], "compose")
    with get_session_factory()() as session:
        assert session.get(ExecutionAttempt, attempt_id).previous_attempt_id == source_attempt_id

    def missing_font(_):
        raise CompositionError("font_missing", "font_version")

    with monkeypatch.context() as patch:
        patch.setattr(execution, "read_font", missing_font)
        execution.execute_compose(compose_id, compose_generation)
    resumed = act(client, accepted["operation_id"], "resume-local")
    assert resumed["attempt_id"] == attempt_id
    drain_inline([accepted["operation_id"]])
    assert call_evidence(synthetic_case["experiment_run_id"]) == before
    assert len(client.get(url).json()["composites"]) == 11
    # A newer unknown branch still needs its own decision after wait closure.
    with get_session_factory()() as session, session.begin():
        source = session.get(ExecutionOperation, successor)
        newer, _ = accept_operation(
            session,
            kind="image",
            purpose="revision",
            snapshot=source.input_snapshot_json,
            authorization=source.authorization_snapshot_json,
            prototype_task_id=source.prototype_task_id,
            item_id=source.item_id,
            plan_id=source.plan_id,
            experiment_run_id=source.experiment_run_id,
            retry_of=session.get(ExecutionAttempt, source_attempt_id),
            parent_operation_id=source.id,
        )
        newer_id = newer.id
    stage_id, generation, _ = stage_info(newer_id, "request")
    deliver(stage_id, generation, LostResponseTransport())
    blocked_before = call_evidence(synthetic_case["experiment_run_id"])
    for closed in (False, True):
        if closed:
            lineage_action(newer_id, "close-wait")
        path, draft = local_draft(client, url, template, item_id=item_id)
        rejected = confirmation(client, url, path, draft)
        assert rejected.status_code == 409 and rejected.json()["detail"] == "slot_already_active"
        assert call_evidence(synthetic_case["experiment_run_id"]) == blocked_before
    for identifier in (operations[0], newer_id):
        detail = client.get(f"/api/prototype-operations/{identifier}").json()
        assert detail["state"] == "unknown" and detail["calls"][0]["cost_actual"] is None
