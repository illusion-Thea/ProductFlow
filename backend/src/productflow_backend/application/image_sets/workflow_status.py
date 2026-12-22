"""Bounded per-context polling; no image bytes, prompts, request snapshots or full history."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from productflow_backend.application.image_sets.drafts import get_image_set
from productflow_backend.application.image_sets.status import ERROR_MESSAGES
from productflow_backend.application.image_sets.workflow_contexts import get_context
from productflow_backend.application.image_sets.workflow_execution import require_workflow_retry
from productflow_backend.config import get_settings
from productflow_backend.domain.errors import BusinessError
from productflow_backend.domain.image_set_workflow_execution import (
    BLOCKING_STATES,
    PREPARATION_TASKS,
    blocks_workflow_submission,
)
from productflow_backend.domain.model_execution import canonical_hash
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionEvent,
    ExecutionOperation,
    ExecutionStage,
    ModelCall,
)
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGeneration
from productflow_backend.infrastructure.db.image_set_workflow_models import (
    ImageSetResultReview,
    ImageSetSlotDraft,
    ImageSetSlotPromptVersion,
)


def summaries(session: Session, operations: list[ExecutionOperation], *, editable: bool) -> dict:
    if not operations:
        return {}
    ids = [row.id for row in operations]
    attempts = {
        row.operation_id: row
        for row in session.scalars(select(ExecutionAttempt).where(ExecutionAttempt.operation_id.in_(ids)))
    }
    stages = list(
        session.scalars(
            select(ExecutionStage).where(ExecutionStage.attempt_id.in_([attempt.id for attempt in attempts.values()]))
        )
    )
    calls = {
        row.stage_id: row
        for row in session.scalars(
            select(ModelCall)
            .where(ModelCall.stage_id.in_([stage.id for stage in stages]))
            .options(defer(ModelCall.model_snapshot_json), defer(ModelCall.usage_json))
        )
    }
    cancelled = set(
        session.scalars(
            select(ExecutionEvent.operation_id).where(
                ExecutionEvent.dedupe_key.in_([f"image-set-cancel:{identifier}" for identifier in ids])
            )
        )
    )
    result = {}
    for operation in operations:
        attempt = attempts[operation.id]
        owned = [stage for stage in stages if stage.attempt_id == attempt.id]
        call = next((calls[stage.id] for stage in owned if stage.id in calls), None)
        active = next(
            (stage for stage in owned if stage.state in {"queued", "claimed", "running", "dispatch_intent"}), None
        )
        actions = []
        is_cancelled = operation.id in cancelled or operation.state == "cancelled"
        if operation.image_set_workflow_task:
            if not is_cancelled and operation.state in {
                "queued",
                "running",
                "dispatch_blocked",
                "awaiting_local_decision",
            }:
                actions.append("cancel")
            if operation.state == "unknown" and not operation.wait_closed_at:
                actions.extend(["close-wait", "cancel"])
            if not is_cancelled and operation.state == "awaiting_local_decision":
                actions.append("end-local")
                if editable:
                    actions.append("resume-local")
            if (
                editable
                and get_settings().image_set_reference_workflow_enabled
                and (
                    (operation.state == "failed" and attempt.terminal_at is not None)
                    or (operation.state == "unknown" and operation.wait_closed_at is not None)
                )
            ):
                try:
                    require_workflow_retry(
                        session, get_image_set(session, operation.image_set_id), operation, attempt, True
                    )
                except BusinessError:
                    pass
                else:
                    actions.append("retry")
        error = ERROR_MESSAGES.get(attempt.outcome_reason)
        if not error and operation.state in {"failed", "unknown", "dispatch_blocked", "awaiting_local_decision"}:
            error = {
                "unknown": "请求结果未知，可能已计费；不会自动重试。",
                "awaiting_local_decision": "响应已收到，本地保存需要恢复；恢复不会再次调用模型。",
            }.get(operation.state, "此操作未完成，请核验输入和服务状态后处理。")
        result[operation.id] = {
            "id": operation.id,
            "task": operation.image_set_workflow_task,
            "kind": operation.kind,
            "state": operation.state,
            "row_version": operation.row_version,
            "phase": active.kind if active else operation.state,
            "slot_draft_id": operation.image_set_slot_draft_id,
            "revision_draft_id": operation.image_set_revision_draft_id,
            "composite_id": operation.image_set_review_composite_id,
            "generation_id": operation.image_set_generation_id,
            "parent_operation_id": operation.parent_operation_id,
            "wait_closed": operation.wait_closed_at is not None,
            "cancel_requested": is_cancelled,
            "allowed_actions": actions,
            "error": error,
            "request_id": call.provider_request_id if call else None,
            "request_outcome": call.outcome if call else None,
            "cost_state": call.cost_state if call else None,
            "is_mock": call.transport_kind == "stub" if call else None,
        }
    return result


def operation_status(session: Session, operation: ExecutionOperation) -> dict:
    return summaries(session, [operation], editable=get_image_set(session, operation.image_set_id).archived_at is None)[
        operation.id
    ]


def latest_operations(session: Session, query) -> list[ExecutionOperation]:
    ranked = query.with_only_columns(
        ExecutionOperation.id,
        func.row_number()
        .over(
            partition_by=ExecutionOperation.image_set_item_id,
            order_by=(ExecutionOperation.accepted_at.desc(), ExecutionOperation.id.desc()),
        )
        .label("rank"),
    ).subquery()
    return list(
        session.scalars(
            select(ExecutionOperation)
            .join(ranked, ranked.c.id == ExecutionOperation.id)
            .where(ranked.c.rank == 1)
            .options(
                defer(ExecutionOperation.input_snapshot_json), defer(ExecutionOperation.authorization_snapshot_json)
            )
        )
    )


def artifact_heads(session: Session, model, context_id: str) -> dict:
    ranked = (
        select(
            model.id,
            model.item_id,
            func.count().over(partition_by=model.item_id).label("revision"),
            func.row_number()
            .over(partition_by=model.item_id, order_by=(model.created_at.desc(), model.id.desc()))
            .label("rank"),
        )
        .where(model.context_id == context_id)
        .subquery()
    )
    return {row.item_id: (row.id, row.revision) for row in session.execute(select(ranked).where(ranked.c.rank == 1))}


def workflow_status(session: Session, root_id: str, context_id: str) -> dict:
    context = get_context(session, root_id, context_id)
    drafts = {
        draft.item_id: draft
        for draft in session.scalars(select(ImageSetSlotDraft).where(ImageSetSlotDraft.context_id == context_id))
    }
    scoped = select(ExecutionOperation).where(
        ExecutionOperation.image_set_id == root_id, ExecutionOperation.image_set_context_id == context_id
    )
    preparations = latest_operations(
        session, scoped.where(ExecutionOperation.image_set_workflow_task.in_(PREPARATION_TASKS))
    )
    reviews = latest_operations(session, scoped.where(ExecutionOperation.image_set_workflow_task == "result_review"))
    images = latest_operations(
        session,
        select(ExecutionOperation).join(
            ImageSetGeneration, ImageSetGeneration.id == ExecutionOperation.image_set_generation_id,
        ).where(
            ExecutionOperation.image_set_id == root_id,
            ImageSetGeneration.context_id == context_id,
            ExecutionOperation.image_set_item_id.in_(drafts),
            ExecutionOperation.kind.in_(["image", "local_composition"]),
        ),
    )
    root = get_image_set(session, root_id)
    settings = get_settings()
    can_submit = bool(settings.image_set_reference_workflow_enabled and settings.image_set_execution_enabled
                      and root.archived_at is None)
    admissions = {identifier: {"can_submit": can_submit, "requires_acknowledgement": False} for identifier in drafts}
    # Latest summaries cannot represent earlier closed unknowns. Derive admission from every relevant operation.
    for identifier, state, closed in session.execute(scoped.with_only_columns(
        ExecutionOperation.image_set_item_id, ExecutionOperation.state, ExecutionOperation.wait_closed_at,
    ).where(ExecutionOperation.image_set_workflow_task.in_(PREPARATION_TASKS),
            ExecutionOperation.state.in_(BLOCKING_STATES))):
        decision = admissions[identifier]
        if blocks_workflow_submission(state, closed is not None, True):
            decision["can_submit"] = False
        elif blocks_workflow_submission(state, closed is not None):
            decision["requires_acknowledgement"] = True
    values = summaries(session, [*preparations, *reviews, *images], editable=root.archived_at is None)
    prompt_heads = artifact_heads(session, ImageSetSlotPromptVersion, context_id)
    review_heads = artifact_heads(session, ImageSetResultReview, context_id)
    groups = {
        key: {row.image_set_item_id: values[row.id] for row in rows}
        for key, rows in (("preparation", preparations), ("image", images), ("review", reviews))
    }
    items = []
    for slot in context.snapshot_json["items"]:
        identifier, draft = slot["item_id"], drafts[slot["item_id"]]
        prompt_id, prompt_revision = prompt_heads.get(identifier, (None, 0))
        review_id, review_revision = review_heads.get(identifier, (None, 0))
        items.append(
            {
                "item_id": identifier,
                "draft_id": draft.id,
                "draft_row_version": draft.row_version,
                "latest_prompt_version_id": prompt_id,
                "latest_review_id": review_id,
                "artifact_revision": prompt_revision + review_revision,
                "rewrite_admission": admissions[identifier],
                "preparation_admission": {**admissions[identifier], "can_submit": (
                    admissions[identifier]["can_submit"] and root.draft_revision == context.source_draft_revision)},
                **{key: rows.get(identifier) for key, rows in groups.items()},
            }
        )
    result = {
        "set_id": root_id,
        "context_id": context_id,
        "source_current": (root.draft_revision == context.source_draft_revision),
        "items": items,
    }
    return {**result, "status_revision": canonical_hash(result)}
