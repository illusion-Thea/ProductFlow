"""Inspect the same hash-verified composite bytes used by the visual request."""

from __future__ import annotations

import hashlib
from io import BytesIO

from PIL import Image, UnidentifiedImageError

from productflow_backend.domain.image_set_result_reviews import ReviewFileFacts
from productflow_backend.domain.model_execution import ExecutionConflict


def inspect_review_image(content: bytes, specification: dict) -> dict:
    try:
        with Image.open(BytesIO(content)) as image:
            width, height, image_format = image.width, image.height, image.format
            image.verify()
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
        raise ExecutionConflict("待检查成图文件无法解码，请核对原版本文件") from None
    if image_format not in {"PNG", "JPEG", "WEBP"}:
        raise ExecutionConflict("待检查成图格式不受支持")
    expected_format = specification.get("format")
    return ReviewFileFacts(
        sha256=hashlib.sha256(content).hexdigest(),
        width=width,
        height=height,
        format=image_format,
        byte_size=len(content),
        expected_width=specification["width"],
        expected_height=specification["height"],
        expected_format=expected_format,
        dimensions_match=(width, height) == (specification["width"], specification["height"]),
        format_match=image_format == expected_format if expected_format else None,
    ).model_dump(mode="json")
