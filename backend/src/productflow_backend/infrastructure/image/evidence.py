"""Normalize single-frame evidence without altering its retained original bytes."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO

from PIL import Image

from productflow_backend.domain.errors import BusinessValidationError
from productflow_backend.infrastructure.image.upload_processing import UploadProcessingError, process_upload_image


@dataclass(frozen=True, slots=True)
class NormalizedEvidence:
    content: bytes
    width: int
    height: int
    original_width: int
    original_height: int
    resized: bool


def normalize_evidence(content: bytes, *, max_pixels: int, max_input_bytes: int) -> NormalizedEvidence:
    try:
        processed = process_upload_image(content, max_pixels=max_pixels, max_input_bytes=max_input_bytes)
        # Dimensions describe the retained encoded original; working dimensions include EXIF orientation.
        with Image.open(BytesIO(content)) as source:
            return NormalizedEvidence(processed.content, processed.width, processed.height,
                                      source.width, source.height, processed.resized)
    except UploadProcessingError as exc:
        raise BusinessValidationError(str(exc)) from exc
