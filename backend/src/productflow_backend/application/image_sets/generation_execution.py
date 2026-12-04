"""Generation progress is independent of editable input versions."""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation, ExecutionStage, ModelCall
from productflow_backend.infrastructure.db.execution_repository import append_event
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGeneration, ImageSetGenerationItem


def generation_cancelled(session: Session, operation: ExecutionOperation) -> bool:
    generation = session.get(ImageSetGeneration, operation.image_set_generation_id)
    return generation.cancel_requested_at is not None


def project_generation(session: Session, operation: ExecutionOperation) -> None:
    session.flush()
    generation = session.get(ImageSetGeneration, operation.image_set_generation_id)
    generation.status_version += 1
    if generation.cancel_requested_at:
        generation.state = "cancelled"
        return
    operations = session.scalars(select(ExecutionOperation).join(
        ImageSetGenerationItem, ImageSetGenerationItem.latest_operation_id == ExecutionOperation.id,
    ).where(ImageSetGenerationItem.generation_id == generation.id)).all()
    finished = operations and all(
        item.state in {"succeeded", "failed", "cancelled"} or (item.state == "unknown" and item.wait_closed_at)
        for item in operations
    )
    pending = session.scalar(select(ImageSetGenerationItem.id).where(
        ImageSetGenerationItem.generation_id == generation.id, ImageSetGenerationItem.latest_operation_id.is_(None),
    ).limit(1))
    if finished and not pending:
        generation.state = "finished"


def settle_generation(session, operation, attempt, stage, artifact, payload: bytes, *, late: bool) -> None:
    from productflow_backend.application.composition.execution import attach_to_base

    if artifact.asset_kind == "provider_text":
        # Retain a received error envelope as evidence; it cannot be used as a base image.
        operation.state = "cancelled" if generation_cancelled(session, operation) else "failed"
        attempt.initial_outcome = attempt.initial_outcome or "failed"
        attempt.resolved_outcome, attempt.terminal_at = "failed", utcnow()
        response = json.loads(payload)
        attempt.outcome_reason = {401: "image_provider_auth_failed", 403: "image_provider_auth_failed",
                                  429: "image_provider_rate_limited"}.get(response.get("http_status"),
                                                                         "image_provider_rejected")
        call = session.scalar(select(ModelCall).join(ExecutionStage).where(ExecutionStage.attempt_id == attempt.id))
        if call:
            call.outcome = "failed"
    elif not late and artifact.asset_kind == "base_image":
        if attach_to_base(session, operation, attempt, artifact):
            project_generation(session, operation)
            return
        raise ValueError("image_set_composition_snapshot_missing")
    elif not late:
        operation.state = "succeeded"
        attempt.initial_outcome = attempt.initial_outcome or "succeeded"
        attempt.resolved_outcome, attempt.terminal_at = "succeeded", utcnow()
    elif generation_cancelled(session, operation) and operation.state in {"queued", "running"}:
        operation.state = "cancelled"
        attempt.initial_outcome = attempt.initial_outcome or "cancelled"
        attempt.resolved_outcome, attempt.terminal_at = "cancelled", utcnow()
    append_event(session, "artifact_archived" if late else "artifact_available", f"artifact:{stage.id}",
                 operation_id=operation.id, payload={"artifact_id": artifact.id})
    project_generation(session, operation)
