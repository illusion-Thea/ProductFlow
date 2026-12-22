"""Single-slot CAS edits. Invalid generation text can still be saved as an explicit manual draft."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.image_sets.drafts import lock_image_set
from productflow_backend.application.image_sets.reference_assets import get_reference
from productflow_backend.application.image_sets.workflow_contexts import (
    get_context,
    require_current_context,
    require_unarchived,
    require_workflow_enabled,
    slot_input_hash,
)
from productflow_backend.domain.errors import NotFoundError
from productflow_backend.domain.model_execution import ExecutionConflict, canonical_hash, require_version
from productflow_backend.infrastructure.db.image_set_workflow_models import ImageSetSlotDraft, ImageSetSlotPromptVersion

MANUAL_RULES = "Manual draft content retained verbatim; not model-validated or generation-confirmed."


def get_draft(
    session: Session, root_id: str, context_id: str, item_id: str, *, lock: bool = False
) -> ImageSetSlotDraft:
    get_context(session, root_id, context_id)
    query = select(ImageSetSlotDraft).where(
        ImageSetSlotDraft.image_set_id == root_id,
        ImageSetSlotDraft.context_id == context_id,
        ImageSetSlotDraft.item_id == item_id,
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    row = session.scalar(query)
    if row is None:
        raise NotFoundError("当前稿中的图片槽位不存在")
    return row


def save_draft(
    session: Session,
    root_id: str,
    context_id: str,
    item_id: str,
    expected_id: str,
    expected_version: int,
    changes: dict,
) -> ImageSetSlotDraft:
    require_workflow_enabled()
    root = lock_image_set(session, root_id)
    require_unarchived(root)
    context = get_context(session, root_id, context_id)
    require_current_context(root, context)
    draft = get_draft(session, root_id, context_id, item_id, lock=True)
    if draft.id != expected_id:
        raise ExecutionConflict("图片草稿已变化，请刷新核验；本地输入已保留")
    require_version(draft.row_version, expected_version)
    reference_id = changes.get("reference_asset_id", draft.reference_asset_id)
    reference = get_reference(session, root_id, reference_id) if reference_id else None
    copy = changes.get("copy", draft.copy_text)
    prompt = changes.get("visual_prompt", draft.visual_prompt)
    digest = slot_input_hash(
        context, {"id": reference.id, "sha256": reference.sha256} if reference else None, copy, prompt
    )
    save_unselected = (
        digest == draft.input_hash and not draft.selected_prompt_version_id and reference is not None
        and bool(copy or prompt) and ("copy" in changes or "visual_prompt" in changes)
    )
    if digest == draft.input_hash and not save_unselected:
        return draft
    changed_text = copy != draft.copy_text or prompt != draft.visual_prompt
    version = None
    if changed_text or save_unselected:
        version = session.scalar(select(ImageSetSlotPromptVersion).where(
            ImageSetSlotPromptVersion.slot_draft_id == draft.id,
            ImageSetSlotPromptVersion.source == "manual",
            ImageSetSlotPromptVersion.input_hash == digest,
        ).order_by(ImageSetSlotPromptVersion.created_at.desc(), ImageSetSlotPromptVersion.id.desc()))
    draft.reference_asset_id = reference_id
    draft.copy_text, draft.visual_prompt = copy, prompt
    draft.input_hash = digest
    draft.confirmed_prompt_version_id = None
    parent_version = draft.selected_prompt_version_id
    draft.selected_prompt_version_id = None
    draft.row_version += 1
    # Insert immutable manual output first, then change the draft once: the PG CAS guard requires one increment.
    if changed_text or save_unselected:
        if version is None:
            version = ImageSetSlotPromptVersion(
                image_set_id=root_id,
                context_id=context_id,
                item_id=item_id,
                language=context.language,
                slot_draft_id=draft.id,
                reference_asset_id=reference_id,
                source_prompt_version_id=parent_version,
                source="manual",
                copy_text=copy,
                visual_prompt=prompt,
                result_json={"language": context.language, "copy": copy, "visual_prompt": prompt},
                input_hash=digest,
                rules_version="manual_draft_v1",
                rules_sha256=canonical_hash(MANUAL_RULES),
            )
            session.add(version)
            session.flush([version])
        draft.selected_prompt_version_id = version.id
    session.flush()
    return draft
