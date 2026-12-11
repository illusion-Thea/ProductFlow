"""Dramatiq delivery, Outbox publication and deadlines for independent image sets."""

from __future__ import annotations

import argparse
import time

import dramatiq
from dramatiq.brokers.redis import RedisBroker
from sqlalchemy import select

from productflow_backend.application.composition.execution import execute_compose
from productflow_backend.application.execution.dispatch import execute_stage
from productflow_backend.application.execution.recovery import scan_deadlines
from productflow_backend.application.execution.result_store import execute_local
from productflow_backend.application.image_sets.analysis import require_execution_enabled
from productflow_backend.config import get_settings
from productflow_backend.domain.image_set_workflow_execution import WORKFLOW_PROTOCOL, uses_workflow_protocol
from productflow_backend.infrastructure.background_loop import run_polling_loop
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionOperation,
    ExecutionStage,
    OutboxEvent,
)
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.outbox import delivery_target, execution_broker, publish_one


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
        or protocol_version not in {"image-sets-v1", WORKFLOW_PROTOCOL}
        or environment_id != settings.execution_environment_id
        or release_id != settings.execution_release_id
    ):
        return
    with get_session_factory()() as session:
        record = session.execute(
            select(ExecutionStage.kind, ExecutionOperation.image_set_workflow_task,
                   ExecutionOperation.input_snapshot_json)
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
        ).first()
    if record is None:
        return
    kind, task, snapshot = record
    if protocol_version == WORKFLOW_PROTOCOL and not uses_workflow_protocol(task, snapshot):
        return
    if protocol_version == "image-sets-v1" and task is not None:
        return
    # S6-S9 already queued reference images with image-sets-v1. Continue those accepted stages;
    # new publication (including scanner redelivery) uses WORKFLOW_PROTOCOL for every reference stage.
    if kind == "local_store":
        execute_local(stage_id, generation)
    elif kind == "local_compose":
        execute_compose(stage_id, generation)
    elif kind in {"model_text", "model_image"}:
        execute_stage(stage_id, generation, environment_id, release_id)


def start_workers() -> list[dramatiq.Worker]:
    """Start both delivery queues for standalone and managed-runtime entry points."""
    workers = []
    for stage_kind in ("model_image", "local_store"):
        # Each worker owns its middleware and consumer; only Redis is shared between lanes.
        settings = get_settings()
        broker = (execution_broker("image_set") if stage_kind == "model_image" else
                  RedisBroker(url=settings.redis_url, namespace=settings.execution_redis_namespace))
        queue_name, actor_name = delivery_target("image_set", stage_kind)
        dramatiq.actor(broker=broker, actor_name=actor_name, queue_name=queue_name, max_retries=0)(execute)
        worker = dramatiq.Worker(broker, queues=[queue_name], worker_threads=1)
        worker.start()
        workers.append(worker)
    return workers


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
        workers = start_workers()
        try:
            while True:
                time.sleep(1)
        finally:
            for worker in workers:
                worker.stop(timeout=5000)


if __name__ == "__main__":
    main()
