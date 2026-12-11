"""Freeze saved shared inputs without changing accepted rounds or invoking models."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.image_sets.drafts import (
    active_assets,
    get_image_set,
    lock_image_set,
    require_editable,
)
from productflow_backend.application.image_sets.workflow_items import ensure_workflow_items
from productflow_backend.config import get_settings
from productflow_backend.domain.errors import BusinessValidationError, NotFoundError
from productflow_backend.domain.image_set_plans import active_plan_positions
from productflow_backend.domain.image_set_workflows import ReferenceWorkflowDisabled, WorkflowContextSnapshot
from productflow_backend.domain.image_sets import ImageSetDraft
from productflow_backend.domain.model_execution import ExecutionConflict, canonical_hash
from productflow_backend.infrastructure.db.image_set_models import ImageSet
from productflow_backend.infrastructure.db.image_set_workflow_models import ImageSetSlotDraft, ImageSetWorkflowContext


def require_workflow_enabled() -> None:
    if not get_settings().image_set_reference_workflow_enabled:
        raise ReferenceWorkflowDisabled("单图参考工作流尚未启用")


def require_unarchived(root: ImageSet) -> None:
    if root.archived_at is not None:
        raise ExecutionConflict("套图已归档，请先恢复后再修改")


def get_context(session: Session, root_id: str, context_id: str) -> ImageSetWorkflowContext:
    get_image_set(session, root_id)
    context = session.get(ImageSetWorkflowContext, context_id)
    if context is None or context.image_set_id != root_id:
        raise NotFoundError("本稿上下文不存在")
    return context


def require_current_context(root: ImageSet, context: ImageSetWorkflowContext) -> None:
    if root.draft_revision != context.source_draft_revision:
        raise ExecutionConflict("共享商品输入已变化，请建立新稿后继续；当前草稿已保留")


def slot_input_hash(context: ImageSetWorkflowContext, reference: dict | None, copy: str, prompt: str) -> str:
    return canonical_hash(
        {
            "context_id": context.id,
            "context_input_hash": context.input_hash,
            "reference": reference,
            "copy": copy,
            "visual_prompt": prompt,
        }
    )


def create_context(session: Session, root_id: str, expected_version: int) -> ImageSetWorkflowContext:
    require_workflow_enabled()
    root = lock_image_set(session, root_id)
    require_editable(root, expected_version)
    draft = ImageSetDraft.model_validate(root.draft_json)
    assets = active_assets(session, root_id)
    positions = active_plan_positions(draft)
    if not assets:
        raise BusinessValidationError("请先上传并保存商品原图")
    if not positions:
        raise BusinessValidationError("请先启用至少一个图片槽位")
    items = ensure_workflow_items(session, root_id, [(p["kind"], p["number"]) for p in positions])
    snapshot = WorkflowContextSnapshot(
        language=draft.language,
        platform=draft.platform,
        market=draft.market,
        source_root_version=root.row_version,
        source_draft_revision=root.draft_revision,
        product_info_text=draft.product_info_text,
        user_supplementary_input=draft.user_supplementary_input,
        product_assets=[{"asset_id": asset.id, "sha256": asset.normalized_sha256} for asset in assets],
        items=[{"item_id": item.id, **position} for item, position in zip(items, positions, strict=True)],
    ).model_dump(mode="json")
    digest = canonical_hash(snapshot)
    existing = session.scalars(
        select(ImageSetWorkflowContext).where(
            ImageSetWorkflowContext.image_set_id == root_id,
            ImageSetWorkflowContext.source_draft_revision == root.draft_revision,
        ).order_by(ImageSetWorkflowContext.created_at.desc(), ImageSetWorkflowContext.id.desc())
    )
    for previous in existing:
        # Root CAS includes title/execution changes; they do not change the frozen shared inputs.
        if canonical_hash({**previous.snapshot_json, "source_root_version": root.row_version}) == digest:
            return previous
    context = ImageSetWorkflowContext(
        image_set_id=root_id,
        language=draft.language,
        source_root_version=root.row_version,
        source_draft_revision=root.draft_revision,
        snapshot_json=snapshot,
        input_hash=digest,
    )
    session.add(context)
    session.flush()
    for item in items:
        session.add(
            ImageSetSlotDraft(
                image_set_id=root_id,
                context_id=context.id,
                item_id=item.id,
                language=context.language,
                input_hash=slot_input_hash(context, None, "", ""),
            )
        )
    session.flush()
    return context


def list_contexts(session: Session, root_id: str, offset: int, limit: int) -> list[ImageSetWorkflowContext]:
    get_image_set(session, root_id)
    return list(
        session.scalars(
            select(ImageSetWorkflowContext)
            .where(ImageSetWorkflowContext.image_set_id == root_id)
            .order_by(ImageSetWorkflowContext.created_at.desc(), ImageSetWorkflowContext.id.desc())
            .offset(offset)
            .limit(limit)
        )
    )
