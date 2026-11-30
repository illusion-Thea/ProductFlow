import json
import os
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from composition_support import call_evidence, confirm_local, local_draft, post, start_composition
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from test_execution_delivery import message, processes, retire_prior_test_fixtures, state, wait_for
from test_execution_vertical import drain_inline

from productflow_backend.application.composition import execution
from productflow_backend.application.execution.dispatch import claim_stage, execute_stage
from productflow_backend.application.execution.recovery import scan_deadlines
from productflow_backend.application.execution.result_store import execute_local
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionEvent,
    ExecutionStage,
    LocalRecoveryExecution,
)
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.outbox import execution_broker
from productflow_backend.infrastructure.storage import LocalStorage
from productflow_backend.infrastructure.verification import manifest
from productflow_backend.infrastructure.verification_process import start_python


def stage_info(operation_id, key):
    with get_session_factory()() as session:
        attempt = session.scalar(select(ExecutionAttempt).where(ExecutionAttempt.operation_id == operation_id))
        stage = session.scalar(
            select(ExecutionStage).where(ExecutionStage.attempt_id == attempt.id, ExecutionStage.stage_key == key)
        )
        return stage.id, stage.schedule_generation, attempt.id


def base_ready(operation_id):
    settings = get_settings()
    identifier, generation, _ = stage_info(operation_id, "request")
    execute_stage(identifier, generation, settings.execution_environment_id, settings.execution_release_id)
    identifier, generation, _ = stage_info(operation_id, "store:request")
    execute_local(identifier, generation)
    return stage_info(operation_id, "compose")


def expire_local(stage_id):
    with get_session_factory()() as session:
        recovery = session.scalar(
            select(LocalRecoveryExecution)
            .where(LocalRecoveryExecution.stage_id == stage_id)
            .order_by(LocalRecoveryExecution.recovery_sequence.desc())
        )
        deadline = recovery.deadline_at
    scan_deadlines(deadline + timedelta(seconds=1))


def act(client, operation_id, action):
    operation = client.get(f"/api/prototype-operations/{operation_id}").json()
    return post(
        client,
        f"/api/prototype-operations/{operation_id}/{action}",
        {
            "expected_row_version": operation["row_version"],
        },
        202 if action == "retry" else 200,
    )


def test_render_receipt_recovers_after_process_death_without_rendering_again(synthetic_case):
    client, url, operations, _ = start_composition(synthetic_case)
    operation_id = operations[0]
    stage_id, generation, attempt_id = base_ready(operation_id)
    before = call_evidence(synthetic_case["experiment_run_id"])
    root = Path(manifest()["run_root"])
    code = """
import os, sys
from productflow_backend.application.composition.execution import execute_compose
from productflow_backend.infrastructure.storage import LocalStorage
original = LocalStorage.save_execution_bytes
def die_after_receipt(self, path, content):
    result = original(self, path, content)
    if path.endswith('/composition.json'):
        os._exit(91)
    return result
LocalStorage.save_execution_bytes = die_after_receipt
execute_compose(sys.argv[1], int(sys.argv[2]))
"""
    with (root / "evidence/composition-process-death.log").open("ab") as stream:
        child = start_python(
            [sys.executable, "-c", code, stage_id, str(generation)], env=os.environ.copy(), stdout=stream
        )
        assert child.wait(timeout=15) == 91
    assert state(operation_id) == "running"
    bundle = json.loads(LocalStorage().resolve(f"spool/{attempt_id}/{stage_id}/composition.json").read_bytes())
    expire_local(stage_id)
    assert state(operation_id) == "awaiting_local_decision"
    resumed = act(client, operation_id, "resume-local")
    assert resumed["attempt_id"] == attempt_id
    code = """
import sys
from productflow_backend.application.composition import execution
def forbidden(*args):
    raise AssertionError('render_must_not_repeat_after_durable_receipt')
execution.compose = forbidden
execution.execute_compose(sys.argv[1], int(sys.argv[2]))
"""
    _, generation, _ = stage_info(operation_id, "compose")
    with (root / "evidence/composition-process-recovery.log").open("ab") as stream:
        child = start_python(
            [sys.executable, "-c", code, stage_id, str(generation)], env=os.environ.copy(), stdout=stream
        )
        assert child.wait(timeout=15) == 0
    identifier, generation, _ = stage_info(operation_id, "store:compose")
    execute_local(identifier, generation)
    assert state(operation_id) == "succeeded"
    composite = client.get(url).json()["composites"][0]
    assert composite["sha256"] == bundle["sha256"] and composite["attempt_id"] == attempt_id
    assert composite["is_original_composite"]
    assert call_evidence(synthetic_case["experiment_run_id"]) == before


@pytest.mark.parametrize("decision", ["resume-local", "end-local"])
def test_missing_font_and_explicit_decision_never_regenerate_base(synthetic_case, monkeypatch, decision):
    client, url, operations, _ = start_composition(synthetic_case)
    operation_id = operations[0]
    stage_id, generation, attempt_id = base_ready(operation_id)
    before = call_evidence(synthetic_case["experiment_run_id"])
    with get_session_factory()() as session:
        frozen = session.scalar(
            select(ExecutionEvent).where(ExecutionEvent.dedupe_key == f"composition-input:{attempt_id}")
        )
        font_path = LocalStorage().resolve(frozen.payload_json["font"]["storage_path"])
    original_read = LocalStorage.resolve

    def absent(self, path):
        result = original_read(self, path)
        return result.with_name("missing-font-fixture") if result == font_path else result

    with monkeypatch.context() as patch:
        patch.setattr(LocalStorage, "resolve", absent)
        execution.execute_compose(stage_id, generation)
    operation = client.get(f"/api/prototype-operations/{operation_id}").json()
    assert operation["state"] == "awaiting_local_decision"
    assert operation["current_recovery"]["last_error"] == "font_missing"
    act(client, operation_id, decision)
    if decision == "end-local":
        retried = act(client, operation_id, "retry")
        assert retried["kind"] == "local_composition"
        operation_id = retried["operation_id"]
    drain_inline([operation_id])
    composite = client.get(url).json()["composites"][0]
    assert composite["is_original_composite"] == (decision == "resume-local")
    assert composite["origin_base_attempt_id"] == attempt_id
    assert call_evidence(synthetic_case["experiment_run_id"]) == before


def test_cancellation_during_render_archives_only_without_new_stage_delivery(synthetic_case, monkeypatch):
    client, url, operations, _ = start_composition(synthetic_case)
    stage_id, generation, _ = base_ready(operations[0])
    before = call_evidence(synthetic_case["experiment_run_id"])
    original = execution.compose

    def cancel_after_render(*args):
        result = original(*args)
        task = client.get(url).json()
        post(client, url + "/cancel", {"expected_row_version": task["row_version"]})
        return result

    monkeypatch.setattr(execution, "compose", cancel_after_render)
    execution.execute_compose(stage_id, generation)
    task = client.get(url).json()
    assert task["business_state"] == "cancelled" and len(task["composites"]) == 1
    assert task["composites"][0]["is_late"]
    assert client.get(task["composites"][0]["download_url"]).status_code == 200
    assert all(row["state"] == "cancelled" for row in task["operations"] if row["kind"] == "image")
    assert call_evidence(synthetic_case["experiment_run_id"]) == before


def test_two_redis_workers_duplicate_local_delivery_and_dispatch_guards(synthetic_case):
    client, url, operations, template = start_composition(synthetic_case)
    drain_inline(operations)
    retire_prior_test_fixtures(synthetic_case["experiment_run_id"])
    draft_url, draft = local_draft(client, url, template, text="两个工作进程本地合成")
    operation, _ = confirm_local(client, url, draft_url, draft)
    before = call_evidence(synthetic_case["experiment_run_id"])
    stage_id, generation, _ = stage_info(operation["operation_id"], "compose")
    settings = get_settings()
    assert claim_stage(stage_id, generation, settings.execution_environment_id, settings.execution_release_id) is None
    broker = execution_broker()
    with processes("verification_worker", "verification_worker", "outbox_publisher", "execution_scanner"):
        for _ in range(8):
            broker.enqueue(message(stage_id, generation))
        wait_for(lambda: state(operation["operation_id"]) == "succeeded", timeout=25)
    task = client.get(url).json()
    assert len(task["composites"]) == 11
    assert call_evidence(synthetic_case["experiment_run_id"]) == before


@pytest.mark.parametrize("fault", ["storage_before", "storage_after", "register_before", "register_after"])
def test_composite_storage_and_registration_faults_resume_same_attempt(synthetic_case, monkeypatch, fault):
    client, url, operations, _ = start_composition(synthetic_case)
    stage_id, generation, attempt_id = base_ready(operations[0])
    before = call_evidence(synthetic_case["experiment_run_id"])
    original_compose = execution.compose
    renders = []

    def counted_render(*args):
        renders.append(1)
        return original_compose(*args)

    monkeypatch.setattr(execution, "compose", counted_render)
    execution.execute_compose(stage_id, generation)
    store_id, store_generation, _ = stage_info(operations[0], "store:compose")
    bundle = json.loads(LocalStorage().resolve(f"spool/{attempt_id}/{stage_id}/composition.json").read_bytes())
    original_save, original_register = LocalStorage.save_execution_bytes, execution.register_composite
    faults = []

    def failing_save(self, path, content):
        if path == f"artifacts/{attempt_id}/{store_id}/1.bin":
            faults.append(fault)
            if fault == "storage_after":
                original_save(self, path, content)
            raise OSError("injected composite storage failure")
        return original_save(self, path, content)

    def failing_register(*args):
        faults.append(fault)
        if fault == "register_after":
            original_register(*args)  # INSERT has flushed; the transaction must roll back.
        raise OperationalError("injected composite registration failure", {}, RuntimeError(fault))

    with monkeypatch.context() as patch:
        if fault.startswith("storage"):
            patch.setattr(LocalStorage, "save_execution_bytes", failing_save)
            execute_local(store_id, store_generation)
        else:
            patch.setattr(execution, "register_composite", failing_register)
            with pytest.raises(OperationalError, match="registration failure"):
                execute_local(store_id, store_generation)
    assert faults == [fault] and client.get(url).json()["composites"] == []
    with get_session_factory()() as session:
        assert session.scalar(select(ExecutionArtifact).where(ExecutionArtifact.stage_id == store_id)) is None
        input_hash = session.get(ExecutionStage, store_id).input_hash
    expire_local(store_id)
    assert state(operations[0]) == "awaiting_local_decision"
    # Deadline scans/duplicate deliveries cannot restart timed-out work.
    execute_local(store_id, store_generation)
    execution.execute_compose(stage_id, generation)
    assert state(operations[0]) == "awaiting_local_decision" and renders == [1]
    resumed = act(client, operations[0], "resume-local")
    assert resumed["attempt_id"] == attempt_id
    _, resumed_generation, _ = stage_info(operations[0], "store:compose")
    execute_local(store_id, resumed_generation)
    execute_local(store_id, resumed_generation)
    execution.execute_compose(stage_id, generation)
    assert state(operations[0]) == "succeeded" and renders == [1]
    composites = client.get(url).json()["composites"]
    assert len(composites) == 1
    result = composites[0]
    assert result["is_original_composite"] and result["attempt_id"] == attempt_id
    assert result["sha256"] == bundle["sha256"] and result["input_sha256"] == bundle["input_sha256"]
    assert call_evidence(synthetic_case["experiment_run_id"]) == before
    with get_session_factory()() as session:
        assert session.get(ExecutionStage, store_id).input_hash == input_hash
        assert len(list(session.scalars(select(ExecutionArtifact).where(ExecutionArtifact.stage_id == store_id)))) == 1
    path = Path(manifest()["run_root"]) / f"evidence/composition-{fault}-{attempt_id}.json"
    path.write_text(
        json.dumps(
            {
                "fault": fault,
                "attempt_id": attempt_id,
                "input_hash": input_hash,
                "render_count": len(renders),
                "composite": result,
                "calls_before": before,
                "calls_after": call_evidence(synthetic_case["experiment_run_id"]),
            },
            indent=2,
        ),
        encoding="utf-8",
    )


@pytest.mark.parametrize("boundary", ["before_compose", "before_store", "during_store"])
def test_cancellation_at_local_boundaries_fences_new_work(synthetic_case, monkeypatch, boundary):
    client, url, operations, _ = start_composition(synthetic_case)
    compose_id, generation, _ = base_ready(operations[0])
    before = call_evidence(synthetic_case["experiment_run_id"])

    def cancel():
        post(client, url + "/cancel", {"expected_row_version": client.get(url).json()["row_version"]})

    if boundary == "before_compose":
        cancel()

        def forbidden(*args):
            raise AssertionError("cancelled work must not render")

        monkeypatch.setattr(execution, "compose", forbidden)
        execution.execute_compose(compose_id, generation)
    else:
        execution.execute_compose(compose_id, generation)
        store_id, store_generation, attempt_id = stage_info(operations[0], "store:compose")
        if boundary == "before_store":
            cancel()
        else:
            original = LocalStorage.save_execution_bytes

            def cancel_after_save(self, path, content):
                result = original(self, path, content)
                if path == f"artifacts/{attempt_id}/{store_id}/1.bin":
                    cancel()
                return result

            monkeypatch.setattr(LocalStorage, "save_execution_bytes", cancel_after_save)
        execute_local(store_id, store_generation)
    task = client.get(url).json()
    assert task["business_state"] == "cancelled"
    assert len(task["composites"]) == (1 if boundary == "during_store" else 0)
    assert all(row["is_late"] for row in task["composites"])
    assert all(row["state"] == "cancelled" for row in task["operations"] if row["kind"] == "image")
    assert call_evidence(synthetic_case["experiment_run_id"]) == before
