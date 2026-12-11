from __future__ import annotations

from datetime import timedelta
from functools import lru_cache

from dramatiq import Message
from dramatiq.brokers.redis import RedisBroker
from sqlalchemy import or_, select

from productflow_backend.config import get_settings
from productflow_backend.domain.image_set_workflow_execution import WORKFLOW_PROTOCOL, uses_workflow_protocol
from productflow_backend.infrastructure.db.base import new_id, utcnow
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionOperation,
    ExecutionStage,
    OutboxEvent,
)
from productflow_backend.infrastructure.db.session import get_session_factory


@lru_cache(maxsize=1)
def execution_broker(source_kind: str | None = None) -> RedisBroker:
    settings = get_settings()
    if source_kind == "image_set":
        from productflow_backend.application.image_sets.analysis import require_execution_enabled

        require_execution_enabled()
    elif settings.app_env != "verification" or not settings.execution_stub_only:
        raise RuntimeError("M1-01 execution delivery is verification-only")
    return RedisBroker(url=settings.redis_url, namespace=settings.execution_redis_namespace)


def delivery_target(source_kind: str | None, stage_kind: str) -> tuple[str, str]:
    queue = get_settings().execution_queue_name
    if source_kind == "image_set":
        local = stage_kind in {"local_store", "local_compose"}
        return queue + (".image_sets.local" if local else ".image_sets"), (
            "image_set_execute_local" if local else "image_set_execute_stage"
        )
    return queue, "m101_execute_stage"


def publish_one(*, source_kind: str | None = None) -> bool:
    settings = get_settings()
    now, owner = utcnow(), new_id()
    with get_session_factory()() as session, session.begin():
        event = session.scalar(
            select(OutboxEvent)
            .join(ExecutionStage, ExecutionStage.id == OutboxEvent.stage_id)
            .join(ExecutionAttempt, ExecutionAttempt.id == ExecutionStage.attempt_id)
            .join(ExecutionOperation, ExecutionOperation.id == ExecutionAttempt.operation_id)
            .where(
                (ExecutionOperation.source_kind == source_kind if source_kind
                 else ExecutionOperation.source_kind != "image_set"),
                OutboxEvent.available_at <= now,
                or_(
                    OutboxEvent.publish_state == "pending",
                    (OutboxEvent.publish_state == "leased") & (OutboxEvent.lease_until <= now),
                ),
            )
            .order_by(OutboxEvent.available_at)
            .with_for_update(skip_locked=True, of=OutboxEvent)
            .limit(1)
        )
        if not event:
            return False
        event.publish_state, event.lease_owner = "leased", owner
        event.lease_until = now + timedelta(seconds=5)
        event.delivery_attempts += 1
        stage = session.get(ExecutionStage, event.stage_id)
        attempt = session.get(ExecutionAttempt, stage.attempt_id)
        operation = session.get(ExecutionOperation, attempt.operation_id)
        identifier = event.id
        queue_name, actor_name = delivery_target(source_kind, stage.kind)
        arguments = (
            stage.id,
            event.schedule_generation,
            settings.execution_environment_id,
            operation.release_id,
            event.schema_version,
            attempt.id, event.id, (WORKFLOW_PROTOCOL if source_kind == "image_set" and uses_workflow_protocol(
                operation.image_set_workflow_task, operation.input_snapshot_json) else
                                   "image-sets-v1" if source_kind == "image_set" else "m102-v1"),
        )
    try:
        broker = execution_broker("image_set") if source_kind == "image_set" else execution_broker()
        broker.enqueue(
            Message(
                queue_name=queue_name,
                actor_name=actor_name,
                args=arguments,
                kwargs={},
                options={"max_retries": 0},
            )
        )
    except Exception:
        return True  # Lease expiry only retries delivery, not the provider request.
    with get_session_factory()() as session, session.begin():
        event = session.scalar(select(OutboxEvent).where(OutboxEvent.id == identifier).with_for_update())
        if event.lease_owner == owner:
            event.publish_state, event.lease_until = "sent", None
    return True
