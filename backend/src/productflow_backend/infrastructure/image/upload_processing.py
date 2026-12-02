"""Bounded, in-memory processing of uploads into the PNG used for preview and analysis."""

from __future__ import annotations

import math
from dataclasses import dataclass
from io import BytesIO
from typing import Literal

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_INPUT_BYTES = 25 * 1024 * 1024
MAX_OUTPUT_BYTES = 10 * 1024 * 1024
_MAX_ENCODING_ATTEMPTS = 8
_SUPPORTED_FORMATS = {"PNG", "JPEG", "WEBP"}

UploadProcessingErrorCode = Literal[
    "empty_image", "input_too_large", "invalid_image", "unsupported_format",
    "animated_image", "pixel_limit", "output_too_large",
]


class UploadProcessingError(ValueError):
    """Expected input/processing failure; the caller owns its HTTP mapping."""

    def __init__(self, code: UploadProcessingErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class ProcessedUploadImage:
    content: bytes
    width: int
    height: int
    original_size: int
    resized: bool
    mime_type: Literal["image/png"] = "image/png"

    @property
    def processed_size(self) -> int:
        return len(self.content)


def _normalize_image(content: bytes, max_pixels: int) -> Image.Image:
    try:
        # Python 3.12 warning filters are process-global: do not change them during concurrent uploads.
        # Explicitly reject at Pillow's warning threshold even if the caller has ignored that warning.
        pixel_limit = min(max_pixels, Image.MAX_IMAGE_PIXELS) if Image.MAX_IMAGE_PIXELS is not None else max_pixels
        with Image.open(BytesIO(content)) as probe:
            if probe.format not in _SUPPORTED_FORMATS:
                raise UploadProcessingError("unsupported_format", "仅支持 PNG、JPG 和 WebP 图片")
            if probe.width <= 0 or probe.height <= 0 or probe.width * probe.height > pixel_limit:
                raise UploadProcessingError("pixel_limit", f"图片像素超过限制：{pixel_limit}")
            if getattr(probe, "n_frames", 1) != 1:
                raise UploadProcessingError("animated_image", "请上传静态图片，不支持动画或多帧图片")
            probe.verify()

        with Image.open(BytesIO(content)) as source, ImageOps.exif_transpose(source) as oriented:
            mode = "RGBA" if "A" in oriented.getbands() or "transparency" in oriented.info else "RGB"
            with oriented.convert(mode) as converted:
                # A fresh pixel-only image cannot carry EXIF, ICC, comments or PNG text to the output.
                clean = Image.new(mode, converted.size)
                clean.paste(converted)
                return clean
    except UploadProcessingError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise UploadProcessingError("pixel_limit", "图片像素过大，请缩小后重试") from exc
    except (OSError, ValueError, SyntaxError, UnidentifiedImageError) as exc:
        raise UploadProcessingError("invalid_image", "图片内容无效或已损坏，请重新选择图片") from exc


def _png_bytes(image: Image.Image) -> bytes:
    output = BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()


def process_upload_image(
    content: bytes,
    *,
    max_pixels: int,
    max_input_bytes: int = MAX_INPUT_BYTES,
    max_output_bytes: int = MAX_OUTPUT_BYTES,
) -> ProcessedUploadImage:
    """Normalize and, if necessary, proportionally shrink a static upload to a bounded PNG.

    Runtime limits may tighten the 25 MiB input and 10 MiB output ceilings. Pixel limits are checked before
    decoding. The caller retains the original bytes and must store/use ``content`` without re-encoding it.
    File MIME declarations, storage, authorization, transactions and HTTP errors belong to the caller.
    """
    if any(type(limit) is not int or limit <= 0 for limit in (max_pixels, max_input_bytes, max_output_bytes)):
        raise ValueError("图片处理限制必须为正整数")
    input_limit = min(max_input_bytes, MAX_INPUT_BYTES)
    output_limit = min(max_output_bytes, MAX_OUTPUT_BYTES)
    if not content:
        raise UploadProcessingError("empty_image", "图片内容不能为空")
    if len(content) > input_limit:
        raise UploadProcessingError("input_too_large", f"图片超过大小限制：{input_limit} 字节")

    with _normalize_image(content, max_pixels) as image:
        size = image.size
        scale = 1.0
        for _ in range(_MAX_ENCODING_ATTEMPTS):
            if size == image.size:
                encoded = _png_bytes(image)
            else:
                # Always resample original pixels to avoid successive resampling losses.
                with image.resize(size, Image.Resampling.LANCZOS) as reduced:
                    encoded = _png_bytes(reduced)
            if len(encoded) <= output_limit:
                return ProcessedUploadImage(
                    content=encoded,
                    width=size[0],
                    height=size[1],
                    original_size=len(content),
                    resized=size != image.size,
                )

            # Estimate by area, leaving room for the next PNG encoding; every attempt strictly reduces size.
            scale *= min(0.9, math.sqrt(output_limit / len(encoded)) * 0.95)
            next_size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
            if next_size == size:
                break
            size = next_size

    raise UploadProcessingError("output_too_large", "图片处理后仍超过大小限制，请缩小图片后重试")
