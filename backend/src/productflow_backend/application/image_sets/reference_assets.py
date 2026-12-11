"""Independent target uploads; no target bytes become product evidence."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy.orm import Session

from productflow_backend.application.image_sets.drafts import get_image_set, lock_image_set
from productflow_backend.application.image_sets.workflow_contexts import require_unarchived, require_workflow_enabled
from productflow_backend.config import get_runtime_settings
from productflow_backend.domain.errors import BusinessValidationError, NotFoundError
from productflow_backend.infrastructure.db.image_set_workflow_models import ImageSetReferenceAsset
from productflow_backend.infrastructure.image.upload_processing import (
    MAX_OUTPUT_BYTES,
    UploadProcessingError,
    process_upload_image,
)
from productflow_backend.infrastructure.provider_config import text_image_input_limits
from productflow_backend.infrastructure.storage import LocalStorage


@dataclass(frozen=True)
class ReferenceUpload:
    filename: str
    mime_type: str
    content: bytes

    def identity(self) -> dict:
        return {
            "filename": self.filename,
            "mime_type": self.mime_type,
            "sha256": sha256(self.content).hexdigest(),
            "byte_size": len(self.content),
        }


def upload_limits(session: Session) -> dict[str, int]:
    settings = get_runtime_settings()
    provider_bytes = text_image_input_limits(session)["image_input_max_bytes"]
    return {
        "max_bytes": min(settings.upload_max_image_bytes, provider_bytes),
        "max_pixels": settings.upload_max_pixels,
        "processed_max_bytes": min(MAX_OUTPUT_BYTES, provider_bytes),
    }


def get_reference(session: Session, root_id: str, reference_id: str) -> ImageSetReferenceAsset:
    get_image_set(session, root_id)
    row = session.get(ImageSetReferenceAsset, reference_id)
    if row is None or row.image_set_id != root_id:
        raise NotFoundError("目标图不存在")
    return row


def prepare_reference(
    root_id: str, key: str, upload: ReferenceUpload, limits: dict[str, int]
) -> ImageSetReferenceAsset:
    if len(upload.content) > limits["max_bytes"]:
        raise BusinessValidationError("目标图超过当前上传大小限制")
    try:
        normalized = process_upload_image(
            upload.content, max_pixels=limits["max_pixels"], max_output_bytes=limits["processed_max_bytes"]
        )
    except UploadProcessingError as exc:
        raise BusinessValidationError(str(exc)) from exc
    # Content identity in the path also protects simultaneous same-key/different-payload preparation.
    # The idempotency transaction rejects the losing payload; never delete bytes on ambiguous commit.
    identifier = str(uuid5(NAMESPACE_URL, f"image-set-reference:{root_id}:{key}:{canonical_upload_hash(upload)}"))
    base = f"artifacts/image-sets/{root_id}/references/{identifier}"
    storage = LocalStorage()
    suffix = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[upload.mime_type]
    _, original_hash = storage.save_execution_bytes(f"{base}/original.{suffix}", upload.content)
    path, digest = storage.save_execution_bytes(f"{base}/normalized.png", normalized.content)
    return ImageSetReferenceAsset(
        id=identifier,
        image_set_id=root_id,
        original_filename=upload.filename,
        storage_path=path,
        sha256=digest,
        original_sha256=original_hash,
        mime_type="image/png",
        width=normalized.width,
        height=normalized.height,
        byte_size=len(normalized.content),
    )


def canonical_upload_hash(upload: ReferenceUpload) -> str:
    from productflow_backend.domain.model_execution import canonical_hash

    return canonical_hash(upload.identity())


def accept_reference(
    session: Session, root_id: str, row: ImageSetReferenceAsset, original_size: int
) -> ImageSetReferenceAsset:
    require_workflow_enabled()
    require_unarchived(lock_image_set(session, root_id))
    # Recheck current limits after file I/O, before making stored bytes visible.
    limits = upload_limits(session)
    if (
        original_size > limits["max_bytes"]
        or row.byte_size > limits["processed_max_bytes"]
        or row.width * row.height > limits["max_pixels"]
    ):
        raise BusinessValidationError("目标图上传限制已变化，请重新选择图片")
    session.add(row)
    session.flush()
    return row
