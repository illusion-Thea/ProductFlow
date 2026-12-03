"""Dramatiq delivery, Outbox publication and deadlines for independent image sets."""

from __future__ import annotations

import argparse
import time

import dramatiq
from sqlalchemy import select

from productflow_backend.application.composition.execution import execute_compose
from productflow_backend.application.execution.dispatch import execute_stage
from productflow_backend.application.execution.recovery import scan_deadlines
from productflow_backend.application.execution.result_store import execute_local
from productflow_backend.application.image_sets.analysis import require_execution_enabled
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.background_loop import run_polling_loop
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionOperation,
    ExecutionStage,
    OutboxEvent,
)
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.outbox import execution_broker, publish_one


def execute(
    stage_id: str,
    generation: int,
    environment_id: str,
    release_id: str,
    schema_version: int,
    attempt_id: str,
    event_id: str,
    protocol_version: str,
) -> None:
    settings = get_settings()
    require_execution_enabled()
    if (
        schema_version != 1
        or protocol_version != "image-sets-v1"
        or environment_id != settings.execution_environment_id
        or release_id != settings.execution_release_id
    ):
        return
    with get_session_factory()() as session:
        kind = session.scalar(
            select(ExecutionStage.kind)
            .join(OutboxEvent)
            .join(
                ExecutionAttempt,
                ExecutionAttempt.id == ExecutionStage.attempt_id,
            )
            .join(ExecutionOperation, ExecutionOperation.id == ExecutionAttempt.operation_id)
            .where(
                ExecutionStage.id == stage_id,
                ExecutionStage.attempt_id == attempt_id,
                ExecutionOperation.source_kind == "image_set",
                ExecutionOperation.release_id == release_id,
                OutboxEvent.id == event_id,
                OutboxEvent.schedule_generation == generation,
            )
        )
    if kind == "local_store":
        execute_local(stage_id, generation)
    elif kind == "local_compose":
        execute_compose(stage_id, generation)
    elif kind in {"model_text", "model_image"}:
        execute_stage(stage_id, generation, environment_id, release_id)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=["worker", "publisher", "scanner"])
    role = parser.parse_args().role
    require_execution_enabled()
    if role == "publisher":
        run_polling_loop(lambda: publish_one(source_kind="image_set"), 0.2)
    elif role == "scanner":
        run_polling_loop(lambda: scan_deadlines(source_kind="image_set"), 0.5)
    else:
        broker = execution_broker("image_set")
        dramatiq.actor(
            broker=broker,
            actor_name="image_set_execute_stage",
            queue_name=get_settings().execution_queue_name + ".image_sets",
            max_retries=0,
        )(execute)
        worker = dramatiq.Worker(broker, worker_threads=1)
        worker.start()
        try:
            while True:
                time.sleep(1)
        finally:
            worker.stop(timeout=5000)


if __name__ == "__main__":
    main()
