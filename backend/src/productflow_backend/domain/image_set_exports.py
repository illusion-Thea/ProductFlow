"""Delivery dimensions are independent of generation dimensions and plan versions."""

from productflow_backend.domain.errors import BusinessValidationError

EXPORT_SIZES = (800, 1200)


class ImageSetExportError(BusinessValidationError):
    pass


def unavailable_reason(width: int, height: int, size: int) -> str | None:
    if width != height:
        return "原图不是正方形，暂不支持此规格；请下载原图。"
    if width < size:
        return f"原图不足 {size}×{size} 像素，此规格暂不可用；请下载原图。"
    return None
