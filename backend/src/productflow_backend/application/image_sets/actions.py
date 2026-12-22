from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.execution.recovery import act_on_operation
from productflow_backend.application.execution.submission import accept_operation
from productflow_backend.application.image_sets.analysis import (
    project_analysis,
    require_execution_enabled,
    validate_real_budget,
)
from productflow_backend.application.image_sets.drafts import lock_image_set, require_editable
from productflow_backend.domain.errors import NotFoundError
from productflow_backend.domain.image_sets import text_task_kind
from productflow_backend.domain.model_execution import ExecutionConflict, require_retry, require_version
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionOperation,
    ExecutionStage,
    ModelCall,
)
from productflow_backend.infrastructure.db.execution_repository import append_event, lock_operation


def action_on_analysis(
    session: Session,
    root_id: str,
    operation_id: str,
    action: str,
    payload: dict,
    actor: str,
) -> ExecutionOperation:
    root = lock_image_set(session, root_id)
    operation = session.get(ExecutionOperation, operation_id)
    if (operation is None or operation.image_set_id != root.id or operation.kind != "text"
            or operation.image_set_workflow_task):
        raise NotFoundError("套图文本操作不存在")
    operation = lock_operation(session, operation.id)
    require_version(root.row_version, payload["expected_row_version"])
    require_version(operation.row_version, payload["expected_operation_version"])
    attempt = session.scalar(select(ExecutionAttempt).where(ExecutionAttempt.operation_id == operation.id))
    kind = text_task_kind(operation.input_snapshot_json)
    pointer = "active_planning_operation_id" if kind == "planning" else "active_analysis_operation_id"
    label = "策划" if kind == "planning" else "分析"
    if action == "cancel":
        if getattr(root, pointer) != operation.id:
            raise ExecutionConflict(f"此{label}已经结束，请刷新套图")
        append_event(
            session,
            f"image_set_{kind}_cancelled",
            f"image-set-cancel:{operation.id}",
            operation_id=operation.id,
            actor_label=actor,
        )
        stages = list(session.scalars(select(ExecutionStage).where(ExecutionStage.attempt_id == attempt.id)))
        dispatched = False
        for stage in stages:
            if stage.kind.startswith("local_"):
                continue  # Persist only the already received result, as history.
            call = session.scalar(select(ModelCall).where(ModelCall.stage_id == stage.id))
            if call:
                dispatched = True
                if call.outcome in {"pending", "unknown"}:
                    call.outcome = stage.state = "unknown"
                    call.wait_closed_at = call.wait_closed_at or utcnow()
                    call.wait_abandoned_at = call.wait_abandoned_at or utcnow()
                    attempt.initial_outcome = attempt.initial_outcome or "unknown"
            elif stage.state in {"queued", "claimed", "dispatch_blocked"}:
                stage.state, stage.claim_token = "cancelled", None
                stage.claim_epoch += 1
        operation.state, operation.wait_closed_at = "cancelled", utcnow()
        operation.row_version += 1
        if not dispatched:
            attempt.initial_outcome = attempt.initial_outcome or "cancelled"
            attempt.resolved_outcome, attempt.terminal_at = "cancelled", utcnow()
        project_analysis(session, operation)
    elif action == "retry":
        require_execution_enabled()
        require_editable(root, payload["expected_row_version"])
        require_retry(
            operation.state,
            operation.wait_closed_at is not None,
            payload.get("acknowledge_possible_duplicate_charge", False),
            attempt.terminal_at,
        )
        if root.draft_revision != operation.source_draft_revision:
            raise ExecutionConflict(f"输入已修改，请使用当前草稿重新{label}")
        if kind == "planning":
            from productflow_backend.application.image_sets.plans import current_plan

            snapshot = operation.input_snapshot_json
            head = current_plan(session, root.id, snapshot["language"])
            if (head.id if head else None) != snapshot["parent_plan_id"]:
                raise ExecutionConflict("方案已修改，请使用当前方案重新策划")
        validate_real_budget(session, operation.input_snapshot_json["provider"])
        new_operation, _ = accept_operation(
            session,
            kind="text",
            purpose="text",
            source_kind="image_set",
            image_set_id=root.id,
            snapshot=operation.input_snapshot_json,
            retry_of=attempt,
            parent_operation_id=operation.id,
            authorization={
                **operation.authorization_snapshot_json,
                "actor_label": actor,
                "acknowledge_possible_duplicate_charge": payload.get("acknowledge_possible_duplicate_charge", False),
            },
        )
        setattr(root, pointer, new_operation.id)
        root.row_version += 1
        root.updated_at = utcnow()
        return new_operation
    elif action in {"close-wait", "resume-local", "end-local"}:
        if action == "resume-local":
            require_execution_enabled()
        if getattr(root, pointer) != operation.id:
            raise ExecutionConflict(f"此操作不再是套图当前{label}，请刷新")
        result = act_on_operation(
            session,
            operation.id,
            action,
            {**payload, "expected_row_version": payload["expected_operation_version"]},
            actor,
        )
        if action == "close-wait":
            setattr(root, pointer, None)
            root.row_version += 1
            root.updated_at = utcnow()
        return result
    else:
        raise ExecutionConflict("不支持的套图文本操作")
    return operation
