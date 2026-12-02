from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO

from fastapi import HTTPException, UploadFile, status
from PIL import Image, UnidentifiedImageError

from productflow_backend.config import get_runtime_settings


@dataclass(frozen=True, slots=True)
class ValidatedUpload:
    content: bytes
    filename: str
    mime_type: str


_IMAGE_FORMAT_MIME_TYPES = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "WEBP": "image/webp",
}


async def read_validated_image_upload(
    upload: UploadFile, *, fallback_filename: str, max_bytes: int | None = None,
    enforce_byte_limit: bool = True,
    max_pixels: int | None = None,
) -> ValidatedUpload:
    """Validate image input; only backend-compressed image-set uploads opt out of the raw-byte cap."""
    settings = get_runtime_settings()
    byte_limit = settings.upload_max_image_bytes if max_bytes is None else max_bytes
    pixel_limit = settings.upload_max_pixels if max_pixels is None else max_pixels
    if Image.MAX_IMAGE_PIXELS is not None:
        pixel_limit = min(pixel_limit, Image.MAX_IMAGE_PIXELS)
    filename = upload.filename or fallback_filename
    declared_mime = (upload.content_type or "application/octet-stream").split(";", maxsplit=1)[0].strip().lower()
    if declared_mime not in settings.allowed_image_mime_types:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"不支持的图片类型: {declared_mime}",
        )

    content = await upload.read(byte_limit + 1 if enforce_byte_limit else -1)
    if enforce_byte_limit and len(content) > byte_limit:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"图片超过大小限制: {byte_limit} bytes",
        )
    if not content:
        raise HTTPException(status_code=400, detail="图片内容不能为空")

    try:
        with Image.open(BytesIO(content)) as image:
            width, height = image.size
            if width <= 0 or height <= 0 or width * height > pixel_limit:
                raise HTTPException(
                    status_code=400,
                    detail=(f"图片像素超过限制：最多 {pixel_limit / 10_000:g} 万像素；"
                            f"当前 {width} × {height}，请等比例缩小后上传。"),
                )
            detected_mime = _IMAGE_FORMAT_MIME_TYPES.get(image.format or "")
            image.verify()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise HTTPException(400, f"图片像素超过限制：最多 {pixel_limit / 10_000:g} 万像素") from exc
    except (OSError, UnidentifiedImageError) as exc:
        raise HTTPException(status_code=400, detail="上传文件不是可解码图片") from exc
    if detected_mime not in settings.allowed_image_mime_types:
        raise HTTPException(status_code=415, detail="不支持的真实图片格式")
    if detected_mime != declared_mime:
        raise HTTPException(status_code=400, detail="图片内容格式与 Content-Type 不一致")

    return ValidatedUpload(content=content, filename=filename, mime_type=detected_mime)


def validate_reference_image_count(count: int) -> None:
    max_count = get_runtime_settings().upload_max_reference_images
    if count > max_count:
        raise HTTPException(status_code=400, detail=f"参考图最多上传 {max_count} 张")
