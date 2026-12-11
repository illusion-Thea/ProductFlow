"""Explicit candidate selection and exact-version confirmation, without model dispatch."""

from __future__ import annotations

from sqlalchemy.orm import Session

from productflow_backend.application.image_sets import slot_workflows
from productflow_backend.application.image_sets.analysis import is_cancelled
from productflow_backend.application.image_sets.drafts import lock_image_set
from productflow_backend.application.image_sets.reference_assets import get_reference
from productflow_backend.application.image_sets.workflow_contexts import (
    get_context,
    require_current_context,
    require_unarchived,
    require_workflow_enabled,
    slot_input_hash,
)
from productflow_backend.application.image_sets.workflow_inputs import source_matches
from productflow_backend.config import get_settings
from productflow_backend.domain.errors import NotFoundError
from productflow_backend.domain.image_set_reference import confirmation_warnings, validate_reference_plan
from productflow_backend.domain.model_execution import ExecutionConflict, require_version
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation
from productflow_backend.infrastructure.db.image_set_workflow_models import ImageSetSlotPromptVersion


def applicable(session: Session, version: ImageSetSlotPromptVersion) -> bool:
    if version.source != "reference_analysis" or version.revision_draft_id:
        return False
    operation = session.get(ExecutionOperation, version.operation_id)
    return bool(
        operation
        and operation.state == "succeeded"
        and not is_cancelled(session, operation)
        and source_matches(session, operation.input_snapshot_json)
    )


def locked_draft(session: Session, root_id: str, context_id: str, item_id: str, payload: dict):
    require_workflow_enabled()
    root = lock_image_set(session, root_id)
    require_unarchived(root)
    context = get_context(session, root_id, context_id)
    require_current_context(root, context)
    draft = slot_workflows.get_draft(session, root_id, context_id, item_id, lock=True)
    if draft.id != payload["expected_draft_id"] or draft.input_hash != payload["expected_input_sha256"]:
        raise ExecutionConflict("方案输入已变化，请保留本地内容并刷新核验")
    require_version(draft.row_version, payload["expected_row_version"])
    reference = get_reference(session, root_id, draft.reference_asset_id) if draft.reference_asset_id else None
    digest = slot_input_hash(
        context,
        {"id": reference.id, "sha256": reference.sha256} if reference else None,
        draft.copy_text,
        draft.visual_prompt,
    )
    if digest != draft.input_hash:
        raise ExecutionConflict("方案来源摘要不一致，请重新保存")
    return context, draft, reference


def get_version(session: Session, draft, version_id: str) -> ImageSetSlotPromptVersion:
    version = session.get(ImageSetSlotPromptVersion, version_id)
    if not version or (version.image_set_id, version.context_id, version.item_id, version.slot_draft_id) != (
        draft.image_set_id,
        draft.context_id,
        draft.item_id,
        draft.id,
    ):
        raise NotFoundError("本图方案版本不存在")
    return version


def select_candidate(session: Session, root_id: str, context_id: str, item_id: str, payload: dict):
    context, draft, reference = locked_draft(session, root_id, context_id, item_id, payload)
    candidate = get_version(session, draft, payload["prompt_version_id"])
    if not applicable(session, candidate) or not reference or candidate.reference_asset_id != reference.id:
        raise ExecutionConflict("此图解输入已变化或结果仅供历史查看；不会覆盖当前草稿")
    digest = slot_input_hash(
        context, {"id": reference.id, "sha256": reference.sha256}, candidate.copy_text, candidate.visual_prompt
    )
    version = ImageSetSlotPromptVersion(
        image_set_id=root_id,
        context_id=context_id,
        item_id=item_id,
        language=context.language,
        slot_draft_id=draft.id,
        reference_asset_id=reference.id,
        source_prompt_version_id=candidate.id,
        source="manual",
        copy_text=candidate.copy_text,
        visual_prompt=candidate.visual_prompt,
        result_json={**candidate.result_json, "selection_action": "explicit_candidate_selection"},
        input_hash=digest,
        rules_version=candidate.rules_version,
        rules_sha256=candidate.rules_sha256,
    )
    session.add(version)
    session.flush([version])
    draft.copy_text, draft.visual_prompt = version.copy_text, version.visual_prompt
    draft.input_hash, draft.selected_prompt_version_id = digest, version.id
    draft.confirmed_prompt_version_id = None
    draft.row_version += 1
    session.flush()
    return draft


def confirm_plan(session: Session, root_id: str, context_id: str, item_id: str, payload: dict):
    context, draft, reference = locked_draft(session, root_id, context_id, item_id, payload)
    version = get_version(session, draft, payload["prompt_version_id"])
    if (
        not reference
        or draft.selected_prompt_version_id != version.id
        or version.revision_draft_id
        or (version.input_hash, version.reference_asset_id, version.copy_text, version.visual_prompt, version.language)
        != (draft.input_hash, reference.id, draft.copy_text, draft.visual_prompt, context.language)
    ):
        raise ExecutionConflict("请先选用或保存当前目标图的准确方案，再确认")
    validate_reference_plan(draft.copy_text, draft.visual_prompt, get_settings().image_session_prompt_max_length)
    if confirmation_warnings(draft.copy_text, draft.visual_prompt) and not payload["acknowledge_warnings"]:
        raise ExecutionConflict("文案与画面提示词存在明显冲突，请核对提示后确认")
    if draft.confirmed_prompt_version_id != version.id:
        draft.confirmed_prompt_version_id = version.id
        draft.row_version += 1
        session.flush()
    return draft
