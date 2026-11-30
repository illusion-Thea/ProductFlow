from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from execution_support import close_unknown, deliver, requests
from sqlalchemy import select
from test_execution_artifacts import expire_local, local_stage
from test_execution_delivery import retire_prior_test_fixtures

from productflow_backend.application.execution.recovery import act_on_operation, scan_deadlines
from productflow_backend.application.execution.result_store import execute_local
from productflow_backend.application.execution.submission import accept_operation
from productflow_backend.application.prototype import authorization, create_task
from productflow_backend.domain.model_execution import ExecutionConflict
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionOperation,
    ExecutionStage,
    ModelCall,
)
from productflow_backend.infrastructure.db.prototype_models import ExperimentRun, ProductionBatch, ProductionItem
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.model_gateway import SyntheticTransport, UnknownProviderOutcome
from productflow_backend.infrastructure.storage import LocalStorage


class LostResponseTransport(SyntheticTransport):
    def send(self, permit):
        super().send(permit)
        raise UnknownProviderOutcome("synthetic_response_lost_after_one_request")


def initial_slot(case):
    retire_prior_test_fixtures(case["experiment_run_id"])
    scan_deadlines(utcnow() + timedelta(hours=1))
    with get_session_factory()() as session, session.begin():
        task = create_task(session, case["product_id"], case, "fixture")
        item = session.scalar(select(ProductionItem).join(ProductionBatch).where(ProductionBatch.task_id == task.id))
        operation, attempt = accept_operation(
            session,
            kind="image",
            purpose="initial",
            snapshot={
                "provider": {"provider_kind": "mock", "transport_kind": "stub", "n": 1},
                "output_spec": {"width": 32, "height": 32},
            },
            authorization=authorization("fixture", task.id),
            prototype_task_id=task.id,
            item_id=item.id,
            experiment_run_id=case["experiment_run_id"],
        )
        item.first_attempt_id = attempt.id
        return operation.id


def ids(operation_id):
    with get_session_factory()() as session:
        attempt = session.scalar(select(ExecutionAttempt).where(ExecutionAttempt.operation_id == operation_id))
        stage = session.scalar(
            select(ExecutionStage).where(ExecutionStage.attempt_id == attempt.id, ExecutionStage.stage_key == "request")
        )
        return attempt.id, stage.id


def act(operation_id, action="retry", *, acknowledge=True):
    with get_session_factory()() as session, session.begin():
        operation = session.get(ExecutionOperation, operation_id)
        return act_on_operation(
            session,
            operation_id,
            action,
            {"expected_row_version": operation.row_version, "acknowledge_possible_duplicate_charge": acknowledge},
            "fixture",
        ).id


def lose_and_close(operation_id):
    deliver(ids(operation_id)[1], transport=LostResponseTransport())
    close_unknown(operation_id)


@pytest.mark.parametrize("concurrent", [False, True])
def test_retry_chain_passes_closed_unknown_ancestors_without_duplicate_delivery(synthetic_case, concurrent):
    first = initial_slot(synthetic_case)
    lose_and_close(first)
    second = act(first)
    lose_and_close(second)
    if concurrent:
        def retry_once(_):
            try:
                return act(second)
            except ExecutionConflict:
                return None

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(retry_once, range(2)))
        assert len([result for result in results if result]) == 1, results
        third = next(result for result in results if result)
    else:
        third = act(second)
    lose_and_close(third)
    fourth = act(third)  # Traverse two closed ancestors, not just the direct parent.
    attempt_id, fourth_stage = ids(fourth)
    deliver(fourth_stage)
    execute_local(*local_stage(attempt_id))
    stages = {ids(identifier)[1] for identifier in (first, second, third, fourth)}
    with get_session_factory()() as session:
        assert session.get(ExecutionOperation, fourth).state == "succeeded"
        assert session.get(ExecutionAttempt, attempt_id).previous_attempt_id == ids(third)[0]
        for identifier in (first, second, third):
            operation = session.get(ExecutionOperation, identifier)
            call = session.scalar(select(ModelCall).where(ModelCall.stage_id == ids(identifier)[1]))
            assert operation.state == call.outcome == "unknown" and operation.wait_closed_at is not None
            assert call.wait_abandoned_at is not None
            assert call.cost_actual is None and call.cost_estimated is None
        assert session.get(ExperimentRun, synthetic_case["experiment_run_id"]).image_reserved_count == 4
    assert len(requests(stages)) == 4


def test_local_resume_after_closed_unknown_ancestor_keeps_attempt_and_request_count(synthetic_case, monkeypatch):
    first = initial_slot(synthetic_case)
    lose_and_close(first)
    second = act(first)
    attempt_id, stage_id = ids(second)
    deliver(stage_id)
    original = LocalStorage.save_execution_bytes

    def unavailable(self, path, content):
        if path.startswith("artifacts/"):
            raise OSError("synthetic disk unavailable")
        return original(self, path, content)

    with monkeypatch.context() as patch:
        patch.setattr(LocalStorage, "save_execution_bytes", unavailable)
        execute_local(*local_stage(attempt_id))
    expire_local(local_stage(attempt_id)[0])
    assert act(second, "resume-local") == second
    execute_local(*local_stage(attempt_id))
    with get_session_factory()() as session:
        assert session.get(ExecutionOperation, second).state == "succeeded"
        assert session.get(ExecutionAttempt, attempt_id).operation_id == second
        assert session.get(ExecutionOperation, first).state == "unknown"
        assert session.get(ExperimentRun, synthetic_case["experiment_run_id"]).image_reserved_count == 2
    assert len(requests({ids(first)[1], stage_id})) == 2


@pytest.mark.parametrize("closed", [False, True])
def test_historic_retry_cannot_skip_newer_unknown_decision_or_acknowledgement(synthetic_case, closed):
    first = initial_slot(synthetic_case)
    lose_and_close(first)
    second = act(first)
    deliver(ids(second)[1], transport=LostResponseTransport())
    if closed:
        close_unknown(second)
    with pytest.raises(ExecutionConflict, match="slot_already_active"):
        act(first)
    with pytest.raises(ExecutionConflict, match="unknown_requires_closed_wait_and_duplicate_charge_acknowledgement"):
        act(second, acknowledge=False)
    with get_session_factory()() as session:
        operations = list(session.scalars(select(ExecutionOperation).where(
            ExecutionOperation.experiment_run_id == synthetic_case["experiment_run_id"]
        )))
        assert {operation.id for operation in operations} == {first, second}
        assert session.get(ExperimentRun, synthetic_case["experiment_run_id"]).image_reserved_count == 2
    assert len(requests({ids(first)[1], ids(second)[1]})) == 2
    close_unknown(second)
