"""Accept and materialize flexible plans through the existing text execution ledger."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.execution.submission import accept_operation
from productflow_backend.application.image_sets.analysis import (
    asset_snapshot,
    has_uncertain_request,
    info_provenance,
    is_cancelled,
    require_execution_enabled,
    response_document,
    validate_real_budget,
)
from productflow_backend.application.image_sets.drafts import (
    active_assets,
    get_image_set,
    lock_image_set,
    require_editable,
)
from productflow_backend.application.image_sets.plans import (
    advance_head,
    current_input_hash,
    current_plan,
    plan_document,
)
from productflow_backend.domain.errors import BusinessValidationError
from productflow_backend.domain.image_set_creative import creative_context
from productflow_backend.domain.image_set_plans import (
    NativePlanSuggestions,
    OverlayPlanSuggestions,
    PlanDocument,
    PlanSuggestions,
    active_plan_positions,
    merge_plan_suggestions,
)
from productflow_backend.domain.image_sets import ImageSetDraft
from productflow_backend.domain.model_execution import ExecutionConflict
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.execution_models import ExecutionArtifact, ExecutionOperation
from productflow_backend.infrastructure.db.execution_repository import append_event
from productflow_backend.infrastructure.db.image_set_models import ImageSet, ImageSetPlanVersion
from productflow_backend.infrastructure.provider_config import snapshot_text_analysis_provider
from productflow_backend.infrastructure.text.image_set_analysis import read_analysis_images
from productflow_backend.infrastructure.text.image_set_planning import PLANNING_INSTRUCTIONS, planning_response_schema


def prepare_planning(session: Session, root_id: str, expected_version: int) -> dict:
    require_execution_enabled()
    root = get_image_set(session, root_id)
    require_editable(root, expected_version)
    draft = ImageSetDraft.model_validate(root.draft_json)
    positions = active_plan_positions(draft)
    if not positions:
        raise BusinessValidationError("请至少选择一张待策划的图片类型和数量")
    provider = snapshot_text_analysis_provider(session, text_task="planning")
    validate_real_budget(session, provider)
    previous = current_plan(session, root.id, draft.language)
    assets = [asset_snapshot(asset) for asset in active_assets(session, root.id)]
    provenance = info_provenance(session, root)
    snapshot = {
        "schema_version": 2, "text_task": "planning", "planning_prompt_version": 7, "planning_mode": "candidate",
        "planning_instructions": PLANNING_INSTRUCTIONS, "response_schema": planning_response_schema(),
        "source_kind": "image_set", "image_set_id": root.id, "source_draft_revision": root.draft_revision,
        "draft": draft.model_dump(), "product_info_text": draft.product_info_text,
        "user_supplementary_input": draft.user_supplementary_input, "info_provenance": provenance,
        "platform": draft.platform, "language": draft.language, "provider": provider, "assets": assets,
        "creative_context": creative_context(draft),
        "positions": positions, "parent_plan_id": previous.id if previous else None,
        "existing_plan": plan_document(previous, draft.language).model_dump(),
        "planning_input_hash": current_input_hash(session, root, draft.language),
    }
    session.rollback()
    read_analysis_images(snapshot)
    return snapshot


def accept_planning(
    session: Session, root_id: str, expected_version: int, snapshot: dict, actor: str,
    acknowledge_possible_duplicate_charge: bool = False,
) -> ExecutionOperation:
    require_execution_enabled()
    root = lock_image_set(session, root_id)
    require_editable(root, expected_version)
    previous = current_plan(session, root.id, snapshot["language"])
    if (
        root.draft_revision != snapshot["source_draft_revision"]
        or (previous.id if previous else None) != snapshot["parent_plan_id"]
        or [asset_snapshot(asset) for asset in active_assets(session, root.id)] != snapshot["assets"]
        or snapshot_text_analysis_provider(session, text_task="planning") != snapshot["provider"]
    ):
        raise ExecutionConflict("套图、方案或模型配置已变化，请刷新后重新策划")
    if has_uncertain_request(session, root.id) and not acknowledge_possible_duplicate_charge:
        raise ExecutionConflict("上次请求可能已计费，重新策划需要确认可能重复计费")
    validate_real_budget(session, snapshot["provider"])
    operation, _ = accept_operation(
        session, kind="text", purpose="text", source_kind="image_set", image_set_id=root.id, snapshot=snapshot,
        authorization={"actor_kind": "shared_admin", "actor_label": actor, "access": "shared_verified_login",
                       "acknowledge_possible_duplicate_charge": acknowledge_possible_duplicate_charge},
    )
    root.active_planning_operation_id = operation.id
    root.row_version += 1
    root.updated_at = utcnow()
    session.flush()
    return operation


def materialize_planning(
    session: Session, operation: ExecutionOperation, artifact: ExecutionArtifact, payload: bytes, *, late: bool,
) -> None:
    if session.scalar(select(ImageSetPlanVersion.id).where(ImageSetPlanVersion.operation_id == operation.id)):
        return
    snapshot = operation.input_snapshot_json
    mode = snapshot.get("planning_mode", "preserve_manual")
    if mode not in {"preserve_manual", "candidate"}:
        raise BusinessValidationError("未知的策划版本处理方式")
    prompt_version = snapshot.get("planning_prompt_version", 1)
    contract = NativePlanSuggestions if prompt_version >= 5 else (
        OverlayPlanSuggestions if prompt_version >= 4 else PlanSuggestions
    )
    suggestions = contract.model_validate(response_document(payload))
    document = merge_plan_suggestions(
        PlanDocument.model_validate(snapshot["existing_plan"]), suggestions,
        ImageSetDraft.model_validate(snapshot["draft"]),
        asset_ids={asset["id"] for asset in snapshot["assets"]},
        input_info=(snapshot["info"] if "info" in snapshot else {
            "product_info_text": snapshot["product_info_text"],
            "user_supplementary_input": snapshot["user_supplementary_input"],
        }), info_provenance=snapshot["info_provenance"],
        preserve_manual=mode == "preserve_manual",
    )
    if prompt_version >= 6:
        document.native_prompt_version = 2
    version = ImageSetPlanVersion(
        image_set_id=operation.image_set_id, language=snapshot["language"], source="ai",
        parent_version_id=snapshot["parent_plan_id"], operation_id=operation.id, artifact_id=artifact.id,
        input_revision=operation.source_draft_revision, input_hash=snapshot["planning_input_hash"],
        document_json=document.model_dump(), suggestions_json=suggestions.model_dump(),
    )
    session.add(version)
    session.flush()
    if mode == "candidate":
        append_event(session, "image_set_plan_candidate_created", f"image-set-plan-candidate:{operation.id}",
                     operation_id=operation.id, payload={"plan_id": version.id, "late": late})
        return
    root = session.get(ImageSet, operation.image_set_id)
    if (not late and not is_cancelled(session, operation)
            and root.active_planning_operation_id == operation.id
            and root.draft_revision == operation.source_draft_revision):
        advance_head(session, version)
        append_event(session, "image_set_plan_applied", f"image-set-plan-applied:{operation.id}",
                     operation_id=operation.id, payload={"plan_id": version.id, "input_hash": version.input_hash})
