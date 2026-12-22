"""Explicit per-position recovery and whole-round cancellation under the root lock."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.execution.recovery import act_on_operation
from productflow_backend.application.execution.submission import accept_operation
from productflow_backend.application.image_sets.analysis import require_execution_enabled, validate_real_budget
from productflow_backend.application.image_sets.drafts import lock_image_set
from productflow_backend.application.image_sets.generation import activate_generation, get_generation
from productflow_backend.application.image_sets.generation_execution import project_generation
from productflow_backend.domain.errors import NotFoundError
from productflow_backend.domain.model_execution import ExecutionConflict, require_retry, require_version
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionEvent,
    ExecutionOperation,
    ExecutionStage,
    LocalRecoveryExecution,
    ModelCall,
)
from productflow_backend.infrastructure.db.execution_repository import append_event, has_blocking_item_operation
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGenerationItem


def cancel_operation(session: Session, operation: ExecutionOperation, actor: str) -> None:
    if operation.state in {"succeeded", "failed", "cancelled"}:
        return
    append_event(session, "image_set_cancelled", f"image-set-cancel:{operation.id}",
                 operation_id=operation.id, actor_label=actor)
    attempt = session.scalar(select(ExecutionAttempt).where(ExecutionAttempt.operation_id == operation.id))
    dispatched = False
    for stage in session.scalars(select(ExecutionStage).where(ExecutionStage.attempt_id == attempt.id)):
        if stage.kind == "local_store":
            continue  # Archiving bytes already received is allowed; it can never start new composition after cancel.
        call = session.scalar(select(ModelCall).where(ModelCall.stage_id == stage.id))
        if call:
            dispatched = True
            if call.outcome in {"pending", "unknown"}:
                call.outcome = stage.state = "unknown"
                call.wait_closed_at = call.wait_closed_at or utcnow()
                call.wait_abandoned_at = call.wait_abandoned_at or utcnow()
                attempt.initial_outcome = attempt.initial_outcome or "unknown"
        elif stage.state in {"queued", "claimed", "running", "dispatch_blocked", "failed"}:
            stage.state, stage.claim_token = "cancelled", None
            stage.claim_epoch += 1
            for recovery in session.scalars(select(LocalRecoveryExecution).where(
                LocalRecoveryExecution.stage_id == stage.id, LocalRecoveryExecution.state.in_(["queued", "running"]),
            )):
                recovery.state, recovery.ended_at, recovery.ended_reason = "cancelled", utcnow(), "round_cancelled"
    operation.state, operation.wait_closed_at = "cancelled", utcnow()
    operation.row_version += 1
    if not dispatched:
        attempt.initial_outcome = attempt.initial_outcome or "cancelled"
        attempt.resolved_outcome, attempt.terminal_at = "cancelled", utcnow()


def cancel_generation(session: Session, root_id: str, generation_id: str, expected_version: int, actor: str):
    lock_image_set(session, root_id)
    generation = get_generation(session, root_id, generation_id)
    require_version(generation.row_version, expected_version)
    if generation.cancel_requested_at:
        return generation
    generation.cancel_requested_at, generation.state = utcnow(), "cancelled"
    generation.row_version += 1
    generation.status_version += 1
    for operation in session.scalars(select(ExecutionOperation).where(
        ExecutionOperation.image_set_generation_id == generation_id,
    ).order_by(ExecutionOperation.id)):
        cancel_operation(session, operation, actor)
    session.flush()
    return generation


def cancelled_before_first_image(session: Session, generation, position, operation, attempt) -> bool:
    if not (
        generation.workflow_mode == "reference_guided" and generation.kind == "whole"
        and operation.kind == "image" and operation.state == "cancelled"
        and attempt.initial_outcome == "cancelled" and operation.input_hash == position.input_hash
    ):
        return False
    from productflow_backend.infrastructure.db.composition_models import CompositeVersion

    return not session.scalar(select(ModelCall.id).join(ExecutionStage).where(
        ExecutionStage.attempt_id == attempt.id,
    )) and not session.scalar(select(CompositeVersion.id).where(
        CompositeVersion.image_set_generation_item_id == position.id,
    ).limit(1))


def generation_operation_action(
    session: Session, root_id: str, generation_id: str, operation_id: str, action: str, payload: dict, actor: str,
) -> ExecutionOperation:
    root = lock_image_set(session, root_id)
    generation = get_generation(session, root_id, generation_id)
    operation = session.get(ExecutionOperation, operation_id)
    if operation is None or operation.image_set_generation_id != generation.id:
        raise NotFoundError("逐图操作不存在")
    require_version(operation.row_version, payload["expected_operation_version"])
    if action == "cancel":
        cancel_operation(session, operation, actor)
    else:
        position = session.get(ImageSetGenerationItem, operation.image_set_generation_item_id)
        if position.latest_operation_id != operation.id:
            raise ExecutionConflict("此图已有更新的操作，请核对版本后处理")
        if action in {"retry", "resume-local"}:
            require_execution_enabled()
            if root.archived_at or generation.cancel_requested_at:
                raise ExecutionConflict("已归档套图或已取消轮次不能继续执行，请恢复套图并开始新轮")
            activate_generation(session, generation)
        if action == "retry":
            if generation.workflow_mode == "reference_guided":
                from productflow_backend.application.image_sets.workflow_contexts import require_workflow_enabled

                require_workflow_enabled()
            attempt = session.scalar(select(ExecutionAttempt).where(ExecutionAttempt.operation_id == operation.id))
            acknowledge = payload.get("acknowledge_possible_duplicate_charge", False)
            if cancelled_before_first_image(session, generation, position, operation, attempt):
                from productflow_backend.application.image_sets.generation_admission import acknowledged_unknowns

                acknowledged_unknowns(session, root_id, acknowledge)
            else:
                require_retry(operation.state, operation.wait_closed_at is not None, acknowledge, attempt.terminal_at)
            if has_blocking_item_operation(session, operation):
                raise ExecutionConflict("同一图片位置还有未处理操作，请先核对")
            kind, snapshot = operation.kind, operation.input_snapshot_json
            if attempt.outcome_reason == "local_recovery_ended_by_user" and kind == "image":
                frozen = session.scalar(select(ExecutionEvent).where(
                    ExecutionEvent.dedupe_key == f"composition-input:{attempt.id}",
                ))
                if frozen is None:
                    raise ExecutionConflict("请恢复原响应文件并进行本地处理，不能自动再次调用模型")
                kind, snapshot = "local_composition", {
                    "composition": frozen.payload_json, "provider": snapshot["provider"],
                }
            if kind != "local_composition":
                validate_real_budget(session, snapshot["provider"])
            retried, _ = accept_operation(
                session, kind=kind, purpose="revision", source_kind="image_set", image_set_id=root_id,
                image_set_item_id=operation.image_set_item_id, image_set_generation_id=generation_id,
                image_set_generation_item_id=operation.image_set_generation_item_id, snapshot=snapshot,
                retry_of=attempt, parent_operation_id=operation.id,
                authorization={**operation.authorization_snapshot_json, "actor_label": actor,
                               "acknowledge_possible_duplicate_charge": acknowledge},
                stage_kinds=[("compose", "local_compose")] if kind == "local_composition" else None,
            )
            position.latest_operation_id = retried.id
            generation.status_version += 1
            session.flush()
            return retried
        elif action in {"close-wait", "resume-local", "end-local"}:
            return act_on_operation(session, operation.id, action,
                                    {**payload, "expected_row_version": payload["expected_operation_version"]}, actor)
        else:
            raise ExecutionConflict("不支持的逐图操作")
    project_generation(session, operation)
    return operation
