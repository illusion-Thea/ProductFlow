from __future__ import annotations

from productflow_backend.domain.errors import BusinessError, BusinessValidationError

GALLERY_SKU_MAX_LENGTH = 160
GALLERY_BATCH_LIMIT = 500


class GalleryConflictError(BusinessError):
    status_code = 409


def normalize_gallery_sku(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        raise BusinessValidationError("请输入 SKU 编号；解除绑定请使用空值")
    if len(normalized) > GALLERY_SKU_MAX_LENGTH:
        raise BusinessValidationError("SKU 编号最多支持 160 个字符")
    return normalized
