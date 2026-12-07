from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.config import get_runtime_settings
from productflow_backend.domain.errors import BusinessValidationError, NotFoundError
from productflow_backend.domain.image_sets import ImageSetDraft
from productflow_backend.domain.model_execution import ExecutionConflict, require_version
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.execution_repository import capacity_lock, locked
from productflow_backend.infrastructure.db.image_set_models import ImageSet, ImageSetAsset
from productflow_backend.infrastructure.image.evidence import normalize_evidence
from productflow_backend.infrastructure.storage import LocalStorage


def get_image_set(session: Session, image_set_id: str) -> ImageSet:
    root = session.get(ImageSet, image_set_id)
    if root is None:
        raise NotFoundError("套图不存在")
    return root


def lock_image_set(session: Session, image_set_id: str) -> ImageSet:
    capacity_lock(session)
    get_image_set(session, image_set_id)
    return locked(session, ImageSet, image_set_id)


def require_editable(root: ImageSet, expected_version: int) -> None:
    require_version(root.row_version, expected_version)
    if root.archived_at is not None:
        raise ExecutionConflict("套图已归档，请先恢复后再修改")
    if root.active_analysis_operation_id is not None:
        raise ExecutionConflict("分析期间不能修改输入，请先取消分析")
    if root.active_planning_operation_id is not None:
        raise ExecutionConflict("策划期间不能修改输入和方案，请先取消策划")


def validate_draft(draft: ImageSetDraft) -> None:
    settings = get_runtime_settings()
    draft.validate_limits(
        info_max_length=settings.image_set_info_max_length, max_dimension=settings.image_generation_max_dimension
    )


def create_draft(session: Session, draft: ImageSetDraft, title: str | None) -> ImageSet:
    validate_draft(draft)
    root = ImageSet(title=title, draft_json=draft.model_dump())
    session.add(root)
    session.flush()
    return root


def change_inputs(root: ImageSet) -> None:
    root.row_version += 1
    root.draft_revision += 1
    root.updated_at = utcnow()


def update_draft(
    session: Session,
    image_set_id: str,
    expected_version: int,
    draft: ImageSetDraft,
    title: str | None,
) -> ImageSet:
    validate_draft(draft)
    root = lock_image_set(session, image_set_id)
    require_editable(root, expected_version)
    value = draft.model_dump()
    if "market" not in draft.model_fields_set and "market" in root.draft_json:
        value["market"] = root.draft_json["market"]
    if "user_supplementary_input" not in draft.model_fields_set:
        value["user_supplementary_input"] = root.draft_json.get("user_supplementary_input", "")
    if root.draft_json != value:
        root.draft_json = value
        change_inputs(root)
    elif root.title != title:
        root.row_version += 1
        root.updated_at = utcnow()
    root.title = title
    session.flush()
    return root


def active_assets(session: Session, image_set_id: str) -> list[ImageSetAsset]:
    return list(
        session.scalars(
            select(ImageSetAsset)
            .where(
                ImageSetAsset.image_set_id == image_set_id,
                ImageSetAsset.active.is_(True),
            )
            .order_by(ImageSetAsset.position)
        )
    )


def get_asset(session: Session, image_set_id: str, asset_id: str) -> ImageSetAsset:
    get_image_set(session, image_set_id)
    asset = session.get(ImageSetAsset, asset_id)
    if asset is None or asset.image_set_id != image_set_id:
        raise NotFoundError("套图素材不存在")
    return asset


@dataclass(frozen=True, slots=True)
class EvidenceUpload:
    filename: str
    mime_type: str
    content: bytes

    def identity(self) -> dict:
        return {"filename": self.filename, "mime_type": self.mime_type, "sha256": sha256(self.content).hexdigest()}


def prepare_assets(image_set_id: str, key: str, uploads: list[EvidenceUpload]) -> list[ImageSetAsset]:
    """Immutable files are written before the accepting DB transaction, also on same-key recovery.

    Uncommitted files are never exposed. Keep them on uncertain commit rather than deleting
    bytes that may already be referenced by an accepted receipt.
    """
    settings = get_runtime_settings()
    storage = LocalStorage()
    records = []
    for index, upload in enumerate(uploads):
        normalized = normalize_evidence(upload.content, max_pixels=settings.image_set_upload_max_pixels)
        asset_id = str(uuid5(NAMESPACE_URL, f"image-set:{image_set_id}:{key}:{index}"))
        base = f"artifacts/image-sets/{image_set_id}/inputs/{asset_id}"
        suffix = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[upload.mime_type]
        raw_path, raw_hash = storage.save_execution_bytes(f"{base}/original.{suffix}", upload.content)
        norm_path, norm_hash = storage.save_execution_bytes(f"{base}/normalized.png", normalized.content)
        records.append(
            ImageSetAsset(
                id=asset_id,
                image_set_id=image_set_id,
                filename=upload.filename,
                mime_type=upload.mime_type,
                original_path=raw_path,
                original_sha256=raw_hash,
                normalized_path=norm_path,
                normalized_sha256=norm_hash,
                byte_size=len(upload.content),
                processed_byte_size=len(normalized.content),
                original_width=normalized.original_width,
                original_height=normalized.original_height,
                resized=normalized.resized,
                width=normalized.width,
                height=normalized.height,
            )
        )
    return records


def add_assets(
    session: Session,
    image_set_id: str,
    expected_version: int,
    records: list[ImageSetAsset],
    replace_asset_id: str | None,
) -> ImageSet:
    root = lock_image_set(session, image_set_id)
    require_editable(root, expected_version)
    assets = active_assets(session, image_set_id)
    if replace_asset_id:
        original = get_asset(session, image_set_id, replace_asset_id)
        if not original.active or len(records) != 1:
            raise BusinessValidationError("只能使用一张新图片替换当前素材")
        position = original.position
        original.active = False
        session.flush()
    else:
        if len(assets) + len(records) > get_runtime_settings().image_set_max_assets:
            raise BusinessValidationError(f"套图最多上传 {get_runtime_settings().image_set_max_assets} 张素材")
        position = len(assets)
    for index, record in enumerate(records):
        record.position = position + index
        session.add(record)
    change_inputs(root)
    session.flush()
    return root


def remove_asset(session: Session, image_set_id: str, asset_id: str, expected_version: int) -> ImageSet:
    root = lock_image_set(session, image_set_id)
    require_editable(root, expected_version)
    asset = get_asset(session, image_set_id, asset_id)
    if not asset.active:
        raise ExecutionConflict("素材已移除，请刷新套图")
    asset.active = False
    session.flush()
    for index, remaining in enumerate(active_assets(session, image_set_id)):
        remaining.position = index
        session.flush()  # Shift in ascending order without colliding with the partial unique index.
    change_inputs(root)
    session.flush()
    return root
