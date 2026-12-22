"""Scoped text admission/actions; accepted tasks share the existing execution ledger and outbox."""

from __future__ import annotations

from sqlalchemy import Select, and_, or_, select
from sqlalchemy.orm import Session

from productflow_backend.application.execution.recovery import act_on_operation
from productflow_backend.application.execution.submission import accept_operation
from productflow_backend.application.image_sets.analysis import require_execution_enabled, validate_real_budget
from productflow_backend.application.image_sets.drafts import lock_image_set
from productflow_backend.application.image_sets.generation_actions import cancel_operation
from productflow_backend.application.image_sets.generation_admission import uncertain_call_ids
from productflow_backend.application.image_sets.workflow_contexts import require_unarchived, require_workflow_enabled
from productflow_backend.application.image_sets.workflow_inputs import build_inputs, source_matches
from productflow_backend.domain.errors import NotFoundError
from productflow_backend.domain.image_set_workflow_execution import (
    BLOCKING_STATES,
    PREPARATION_TASKS,
    WorkflowTextInput,
    blocks_workflow_submission,
)
from productflow_backend.domain.model_execution import ExecutionConflict, canonical_hash, require_retry, require_version
from productflow_backend.infrastructure.db.execution_models import ExecutionAttempt, ExecutionOperation


def scoped_operations(snapshot: dict):
    query = select(ExecutionOperation).where(ExecutionOperation.image_set_id == snapshot["image_set_id"])
    if snapshot["image_set_workflow_task"] == "result_review":
        return query.where(
            ExecutionOperation.image_set_workflow_task == "result_review",
            ExecutionOperation.image_set_review_composite_id == snapshot["composite_id"],
        )
    return query.where(
        ExecutionOperation.image_set_workflow_task.in_(PREPARATION_TASKS),
        ExecutionOperation.image_set_context_id == snapshot["context_id"],
        ExecutionOperation.image_set_item_id == snapshot["item_id"],
    )


def workflow_admissions(session: Session, scoped: Select, items, enabled: bool = True) -> dict:
    """Aggregate the whole scope, including real dispatches left uncertain by cancellation."""
    decisions = {item: {"can_submit": enabled, "requires_acknowledgement": False} for item in items}
    op = ExecutionOperation
    query = scoped.with_only_columns(op.image_set_item_id, op.state, op.wait_closed_at).where(or_(
        op.state.in_(BLOCKING_STATES),
        and_(op.state == "cancelled", op.id.in_(uncertain_call_ids())),
    ))
    for item, state, closed in session.execute(query):
        if blocks_workflow_submission(state, closed is not None, True):
            decisions[item]["can_submit"] = False
        else:
            decisions[item]["requires_acknowledgement"] = True
    return decisions


def require_available(session: Session, snapshot: dict, acknowledge: bool, *, exclude: str | None = None) -> None:
    query = scoped_operations(snapshot)
    if exclude:
        query = query.where(ExecutionOperation.id != exclude)
    item = snapshot["item_id"]
    admission = workflow_admissions(session, query, [item])[item]
    if not admission["can_submit"]:
        raise ExecutionConflict("本槽准备或此版本检查仍有未解决操作，请先处理；其他槽位可继续")
    if admission["requires_acknowledgement"] and not acknowledge:
        raise ExecutionConflict("此前请求结果未知，请明确确认可能重复计费后再提交")


def require_workflow_retry(session: Session, root, operation, attempt, acknowledge: bool) -> None:
    require_workflow_enabled()
    require_execution_enabled()
    require_unarchived(root)
    require_retry(operation.state, operation.wait_closed_at is not None, acknowledge, attempt.terminal_at)
    if not source_matches(session, operation.input_snapshot_json):
        raise ExecutionConflict("输入已变化，请保留历史并从当前草稿重新提交")
    require_available(session, operation.input_snapshot_json, acknowledge, exclude=operation.id)


def accept_snapshot(session: Session, snapshot: dict, actor: str, acknowledge: bool, *, previous=None):
    return accept_operation(
        session,
        kind="text",
        purpose="text",
        source_kind="image_set",
        snapshot=snapshot,
        image_set_id=snapshot["image_set_id"],
        image_set_item_id=snapshot["item_id"],
        image_set_workflow_task=snapshot["image_set_workflow_task"],
        image_set_context_id=snapshot["context_id"],
        image_set_slot_draft_id=snapshot["slot_draft_id"],
        image_set_revision_draft_id=snapshot["revision_draft_id"],
        image_set_review_composite_id=snapshot["composite_id"],
        authorization={
            "actor_kind": "shared_admin",
            "actor_label": actor,
            "access": "shared_verified_login",
            "acknowledge_possible_duplicate_charge": acknowledge,
        },
        retry_of=previous,
        parent_operation_id=previous.operation_id if previous else None,
    )[0]


def accept_text(session: Session, snapshot: dict, actor: str, acknowledge: bool = False) -> ExecutionOperation:
    WorkflowTextInput.model_validate(snapshot)
    lock_image_set(session, snapshot["image_set_id"])
    current = build_inputs(
        session,
        snapshot["image_set_id"],
        snapshot["context_id"],
        snapshot["item_id"],
        snapshot["image_set_workflow_task"],
        draft_id=snapshot["slot_draft_id"],
        draft_version=snapshot["draft_row_version"],
        revision_id=snapshot["revision_draft_id"],
        revision_version=snapshot["revision_row_version"],
        composite_id=snapshot["composite_id"],
        include_reference=snapshot.get("review_include_reference", False),
    )
    if snapshot["image_set_workflow_task"] == "result_review":
        if snapshot.get("review_file_facts") is None:
            raise ExecutionConflict("检查缺少实际文件核验，请重新提交")
        # The pre-read hash-verified bytes are inspected outside this transaction. The transport rechecks their hash.
        current["review_file_facts"] = snapshot["review_file_facts"]
    if canonical_hash(current) != canonical_hash(snapshot):
        raise ExecutionConflict("输入或模型配置已变化，请刷新核验；当前草稿已保留")
    require_available(session, snapshot, acknowledge)
    return accept_snapshot(session, snapshot, actor, acknowledge)


def get_operation(session: Session, root_id: str, operation_id: str) -> ExecutionOperation:
    operation = session.get(ExecutionOperation, operation_id)
    if not operation or operation.image_set_id != root_id or not operation.image_set_workflow_task:
        raise NotFoundError("单槽文本操作不存在")
    return operation


def operation_action(
    session: Session, root_id: str, operation_id: str, action: str, payload: dict, actor: str
) -> ExecutionOperation:
    root = lock_image_set(session, root_id)
    operation = get_operation(session, root_id, operation_id)
    session.refresh(operation)
    require_version(operation.row_version, payload["expected_operation_version"])
    if action == "cancel":
        cancel_operation(session, operation, actor)
    elif action == "retry":
        snapshot = operation.input_snapshot_json
        attempt = session.scalar(select(ExecutionAttempt).where(ExecutionAttempt.operation_id == operation.id))
        acknowledge = payload.get("acknowledge_possible_duplicate_charge", False)
        require_workflow_retry(session, root, operation, attempt, acknowledge)
        validate_real_budget(session, snapshot["provider"])
        return accept_snapshot(session, snapshot, actor, acknowledge, previous=attempt)
    elif action in {"close-wait", "resume-local", "end-local"}:
        if action == "resume-local":
            require_unarchived(root)
        return act_on_operation(
            session,
            operation.id,
            action,
            {**payload, "expected_row_version": payload["expected_operation_version"]},
            actor,
        )
    else:
        raise ExecutionConflict("不支持的单槽文本操作")
    return operation
