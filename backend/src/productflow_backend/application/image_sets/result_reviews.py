"""Exact-version review sources and bounded status; execution remains in the shared workflow pipeline."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from productflow_backend.application.image_sets.drafts import get_image_set
from productflow_backend.application.image_sets.generation import get_generation
from productflow_backend.application.image_sets.generation_queries import get_composite
from productflow_backend.application.image_sets.reference_assets import get_reference
from productflow_backend.application.image_sets.revision_sources import image_operation, inherited_inputs
from productflow_backend.application.image_sets.workflow_contexts import get_context
from productflow_backend.config import get_settings
from productflow_backend.domain.errors import BusinessError
from productflow_backend.domain.image_set_workflow_execution import BLOCKING_STATES, blocks_workflow_submission
from productflow_backend.domain.model_execution import ExecutionConflict, canonical_hash
from productflow_backend.infrastructure.db.execution_models import ExecutionArtifact, ExecutionOperation
from productflow_backend.infrastructure.db.image_set_workflow_models import (
    ImageSetResultReview,
    ImageSetSlotPromptVersion,
)
from productflow_backend.infrastructure.provider_config import snapshot_text_analysis_provider


def provider_snapshot(session: Session) -> dict:
    try:
        return snapshot_text_analysis_provider(session)
    except RuntimeError as error:
        raise ExecutionConflict(
            "图片检查的文本供应商配置不可用，请核对档案启用状态、Responses 能力和模型配置"
        ) from error


def source_inputs(session: Session, composite, *, include_reference: bool) -> dict:
    original = inherited_inputs(session, composite)
    _, operation = image_operation(session, composite)
    accepted = operation.input_snapshot_json
    evidence = {asset["id"]: asset for asset in original["evidence_pool"]}
    selected = accepted["assets"]
    if not selected or any(asset["id"] not in evidence for asset in selected):
        raise ExecutionConflict("成图操作的商品依据不完整")
    assets = [
        {
            "id": asset["id"],
            "role": "product_original" if index == 0 else "product_angle",
            **{key: evidence[asset["id"]][key] for key in ("normalized_path", "normalized_sha256", "width", "height")},
        }
        for index, asset in enumerate(selected)
    ]
    result = dict(
        copy=original.get("copy", original.get("composition", {}).get("copy", "")),
        visual_prompt=original["user_prompt"],
        assets=assets,
        source_prompt_version_id=accepted.get("confirmed_prompt_version_id"),
        review_source_operation_id=operation.id,
        review_include_reference=include_reference,
    )
    # These are accepted request dimensions, never inferred from the resulting image.
    generation = get_generation(session, composite.image_set_id, composite.image_set_generation_id)
    context = get_context(session, composite.image_set_id, generation.context_id)
    slot_spec = next(item for item in context.snapshot_json["items"] if item["item_id"] == composite.image_set_item_id)
    specification = {key: accepted.get(key, slot_spec[key]) for key in ("width", "height")}
    output_format = accepted.get("output_format") or accepted.get("provider", {}).get("output_format")
    if isinstance(output_format, str) and output_format.upper() in {"PNG", "JPEG", "WEBP"}:
        specification["format"] = output_format.upper()
    result["review_specification"] = specification
    if include_reference:
        prompt = session.get(ImageSetSlotPromptVersion, result["source_prompt_version_id"])
        if not prompt or not prompt.reference_asset_id:
            raise ExecutionConflict("此成图没有可追溯的原目标图")
        reference = get_reference(session, composite.image_set_id, prompt.reference_asset_id)
        if (
            prompt.context_id
            != get_generation(session, composite.image_set_id, composite.image_set_generation_id).context_id
        ):
            raise ExecutionConflict("原目标图与成图工作稿不一致")
        result.update(reference_asset_id=reference.id, reference_sha256=reference.sha256)
        assets.append(
            dict(
                id=reference.id,
                role="target_reference",
                normalized_path=reference.storage_path,
                normalized_sha256=reference.sha256,
                width=reference.width,
                height=reference.height,
            )
        )
    return result


def review_status(session: Session, root_id: str, composite_id: str) -> dict:
    from productflow_backend.application.image_sets.workflow_status import summaries

    composite = get_composite(session, root_id, composite_id)
    generation = get_generation(session, root_id, composite.image_set_generation_id)
    if not generation.context_id:
        raise ExecutionConflict("此版本不属于单槽参考工作流")
    root, settings = get_image_set(session, root_id), get_settings()
    scoped = select(ExecutionOperation).where(
        ExecutionOperation.image_set_id == root_id,
        ExecutionOperation.image_set_review_composite_id == composite_id,
        ExecutionOperation.image_set_workflow_task == "result_review",
    )
    latest = session.scalar(
        scoped.order_by(ExecutionOperation.accepted_at.desc(), ExecutionOperation.id.desc())
        .limit(1)
        .options(defer(ExecutionOperation.input_snapshot_json))
    )
    available = bool(
        settings.image_set_reference_workflow_enabled
        and settings.image_set_execution_enabled
        and root.archived_at is None
    )
    risk = False
    for state, closed in session.execute(
        scoped.with_only_columns(
            ExecutionOperation.state,
            ExecutionOperation.wait_closed_at,
        ).where(ExecutionOperation.state.in_(BLOCKING_STATES))
    ):
        if blocks_workflow_submission(state, closed is not None, True):
            available = False
        elif blocks_workflow_submission(state, closed is not None):
            risk = True
    provider_error, model = None, None
    try:
        model = provider_snapshot(session)["model"]
    except BusinessError as error:
        available, provider_error = False, str(error)
    artifact = session.get(ExecutionArtifact, composite.artifact_id)
    if not artifact or artifact.availability != "available":
        available, provider_error = False, "此版本文件不可用，历史检查报告仍可查看"
    reports = select(ImageSetResultReview).where(ImageSetResultReview.composite_id == composite_id)
    count = session.scalar(reports.with_only_columns(func.count()))
    head = session.scalar(
        reports.with_only_columns(ImageSetResultReview.id)
        .order_by(ImageSetResultReview.created_at.desc(), ImageSetResultReview.id.desc())
        .limit(1)
    )
    source_prompt = None
    # Per-slot positions retain the confirmed source even after their editing draft changes.
    from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGenerationItem

    position = session.get(ImageSetGenerationItem, composite.image_set_generation_item_id)
    if position and position.confirmed_prompt_version_id:
        source_prompt = session.get(ImageSetSlotPromptVersion, position.confirmed_prompt_version_id)
    result = dict(
        set_id=root_id,
        context_id=generation.context_id,
        item_id=composite.image_set_item_id,
        composite_id=composite_id,
        operation=summaries(session, [latest], editable=root.archived_at is None)[latest.id] if latest else None,
        admission={"can_submit": available, "requires_acknowledgement": risk},
        provider_error=provider_error,
        model=model,
        reference_available=bool(source_prompt and source_prompt.reference_asset_id),
        artifact_revision=count,
        latest_review_id=head,
    )
    return {**result, "status_revision": canonical_hash(result)}


def list_reviews(session: Session, root_id: str, composite_id: str, offset: int, limit: int) -> list:
    get_composite(session, root_id, composite_id)
    return list(
        session.scalars(
            select(ImageSetResultReview)
            .where(ImageSetResultReview.composite_id == composite_id)
            .order_by(ImageSetResultReview.created_at.desc(), ImageSetResultReview.id.desc())
            .offset(offset)
            .limit(limit)
        )
    )
