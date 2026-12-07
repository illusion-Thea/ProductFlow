"""Versioned plan drafts. All writes serialize on the image-set root."""

from __future__ import annotations

from sqlalchemy.orm import Session

from productflow_backend.application.image_sets.analysis import asset_snapshot, info_provenance
from productflow_backend.application.image_sets.drafts import active_assets, lock_image_set, require_editable
from productflow_backend.domain.errors import NotFoundError
from productflow_backend.domain.image_set_plans import PlanDocument, PlanEdits, apply_plan_edits, planning_input_hash
from productflow_backend.domain.image_sets import ImageSetDraft, ImageSetLanguage
from productflow_backend.domain.model_execution import ExecutionConflict
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.image_set_models import ImageSet, ImageSetPlanHead, ImageSetPlanVersion


def current_plan(session: Session, root_id: str, language: ImageSetLanguage) -> ImageSetPlanVersion | None:
    head = session.get(ImageSetPlanHead, (root_id, language))
    return session.get(ImageSetPlanVersion, head.version_id) if head else None


def plan_document(version: ImageSetPlanVersion | None, language: ImageSetLanguage) -> PlanDocument:
    return PlanDocument.model_validate(version.document_json) if version else PlanDocument(language=language)


def current_input_hash(session: Session, root: ImageSet, language: ImageSetLanguage) -> str:
    draft = ImageSetDraft.model_validate(root.draft_json)
    draft.language = language
    legacy = not {"product_info_text", "user_supplementary_input"} & draft.model_fields_set
    return planning_input_hash(
        draft, [asset_snapshot(asset) for asset in active_assets(session, root.id)],
        info_provenance(session, root, legacy=legacy),
    )


def advance_head(session: Session, version: ImageSetPlanVersion) -> None:
    session.flush()
    head = session.get(ImageSetPlanHead, (version.image_set_id, version.language))
    if head:
        head.version_id, head.updated_at = version.id, utcnow()
    else:
        session.add(ImageSetPlanHead(
            image_set_id=version.image_set_id, language=version.language, version_id=version.id,
        ))
    session.flush()


def save_plan(
    session: Session, root_id: str, expected_version: int, edits: PlanEdits, expected_plan_id: str | None = None,
) -> ImageSetPlanVersion | None:
    root = lock_image_set(session, root_id)
    require_editable(root, expected_version)
    if edits.language != root.draft_json["language"]:
        raise ExecutionConflict("文案语言已变化，请切回对应语言后保存方案")
    previous = current_plan(session, root.id, edits.language)
    if (previous.id if previous else None) != expected_plan_id:
        raise ExecutionConflict("方案已被其他窗口修改，请保留本地编辑并核对最新方案")
    before = plan_document(previous, edits.language)
    document = apply_plan_edits(before, edits, protect_manual=False)
    if document == before:
        return previous
    version = ImageSetPlanVersion(
        image_set_id=root.id, language=edits.language, source="manual",
        parent_version_id=previous.id if previous else None,
        # Editing a plan does not refresh the evidence of inherited AI fields.
        input_revision=previous.input_revision if previous else root.draft_revision,
        input_hash=previous.input_hash if previous else current_input_hash(session, root, edits.language),
        document_json=document.model_dump(), suggestions_json=None,
    )
    session.add(version)
    advance_head(session, version)
    root.row_version += 1
    root.updated_at = utcnow()
    session.flush()
    return version


def select_plan(
    session: Session, root_id: str, expected_version: int, expected_plan_id: str | None, selected_version_id: str,
) -> ImageSetPlanVersion:
    root = lock_image_set(session, root_id)
    require_editable(root, expected_version)
    version = session.get(ImageSetPlanVersion, selected_version_id)
    if version is None or version.image_set_id != root.id:
        raise NotFoundError("套图策划版本不存在")
    if version.language != root.draft_json["language"]:
        raise ExecutionConflict("请切回对应文案语言后选用方案")
    previous = current_plan(session, root.id, version.language)
    if (previous.id if previous else None) != expected_plan_id:
        raise ExecutionConflict("当前方案已被其他窗口修改，请保留本地编辑并核对最新方案")
    if previous and previous.id == version.id:
        return version
    advance_head(session, version)
    root.row_version += 1
    root.updated_at = utcnow()
    session.flush()
    return version
