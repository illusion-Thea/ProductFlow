"""Lossless input normalization and measurable mask guidance; no model calls."""

from __future__ import annotations

import hashlib
import io
import math

from PIL import Image, ImageChops, ImageOps

from productflow_backend.domain.composition import MAX_COMPOSITION_PIXELS as MAX_PIXELS
from productflow_backend.domain.composition import MAX_IMAGE_BYTES as MAX_BYTES
from productflow_backend.domain.errors import BusinessValidationError
from productflow_backend.domain.model_execution import ExecutionConflict
from productflow_backend.infrastructure.storage import LocalStorage


def fail(code: str) -> None:
    raise BusinessValidationError(code)


def read_saved_input(snapshot: dict, kind: str) -> bytes:
    file = snapshot["mask_edit"][kind]
    try:
        raw = LocalStorage().resolve(file["storage_path"]).read_bytes()
    except OSError as exc:
        raise ExecutionConflict("mask_input_unavailable") from exc
    if len(raw) != file["byte_size"] or hashlib.sha256(raw).hexdigest() != file["sha256"]:
        raise ExecutionConflict("mask_input_unavailable")
    return raw


def png_bytes(image: Image.Image, limit: int = MAX_BYTES) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    result = buffer.getvalue()
    if len(result) > limit:
        fail("mask_input_too_large")
    return result


def open_image(content: bytes, *, png: bool = False, limit: int = MAX_BYTES) -> Image.Image:
    if not content or len(content) > limit:
        fail("mask_input_too_large")
    try:
        image = Image.open(io.BytesIO(content))
        if png and image.format != "PNG":
            fail("mask_png_required")
        if image.width * image.height > MAX_PIXELS or getattr(image, "n_frames", 1) != 1:
            fail("mask_image_dimensions_invalid")
        image.load()
        return image
    except BusinessValidationError:
        raise
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise BusinessValidationError("mask_image_invalid") from exc


def normalize_base(content: bytes, *, limit: int = MAX_BYTES) -> tuple[Image.Image, dict]:
    source = open_image(content, limit=limit)
    orientation = source.getexif().get(274, 1)
    if orientation not in range(1, 9):
        fail("mask_orientation_invalid")
    image = ImageOps.exif_transpose(source).convert("RGBA")
    image.info.clear()
    return image, {"source_size": list(source.size), "orientation": orientation, "actual_size": list(image.size)}


def prepare_inputs(content: bytes, selection: dict, *, mask_png: bytes | None = None,
                   limit: int = MAX_BYTES) -> tuple[bytes, bytes, dict]:
    image, report = normalize_base(content, limit=limit)
    width, height = image.size
    preview_width, preview_height = selection["preview_width"], selection["preview_height"]
    if not all(math.isfinite(n) and 0 < n <= 16000 for n in (preview_width, preview_height)):
        fail("mask_preview_invalid")
    scale = min(preview_width / width, preview_height / height)
    offset_x, offset_y = (preview_width - width * scale) / 2, (preview_height - height * scale) / 2
    report["preview_transform"] = {"scale": scale, "offset_x": offset_x, "offset_y": offset_y,
                                   "preview_width": preview_width, "preview_height": preview_height}
    if mask_png is not None:
        mask = open_image(mask_png, png=True, limit=limit)
        if mask.mode != "RGBA" or list(mask.size) != report["source_size"]:
            fail("mask_rgba_source_size_required")
        if mask.getexif().get(274, 1) not in (1, report["orientation"]):
            fail("mask_orientation_mismatch")
        # Uploaded masks use source pixel coordinates; apply the source orientation once.
        mask.getexif()[274] = report["orientation"]
        alpha = ImageOps.exif_transpose(mask).getchannel("A")
        report["selection_kind"] = "source_alpha_png"
    else:
        rect = selection.get("rect")
        if rect is None:
            fail("mask_selection_required")
        x, y, w, h = (rect[key] for key in ("x", "y", "width", "height"))
        if not all(math.isfinite(n) for n in (x, y, w, h)) or w <= 0 or h <= 0:
            fail("mask_selection_invalid")
        if (x < offset_x or y < offset_y or x + w > offset_x + width * scale + 1e-7
                or y + h > offset_y + height * scale + 1e-7):
            fail("mask_selection_outside_image")
        box = (max(0, math.floor((x - offset_x) / scale)), max(0, math.floor((y - offset_y) / scale)),
               min(width, math.ceil((x + w - offset_x) / scale)), min(height, math.ceil((y + h - offset_y) / scale)))
        alpha = Image.new("L", image.size, 255)
        alpha.paste(0, box)
        report.update(selection_kind="preview_rectangle", pixel_box=list(box), preview_rect=rect)
    histogram = alpha.histogram()
    if sum(histogram[1:255]) or not histogram[0] or not histogram[255]:
        fail("mask_binary_partial_alpha_required")
    mask = Image.new("RGBA", image.size, (255, 255, 255, 255))
    mask.putalpha(alpha)
    report.update(edited_pixels=histogram[0], protected_pixels=histogram[255], alpha_edit_value=0)
    return png_bytes(image, limit), png_bytes(mask, limit), report


def compare_result(base: bytes, mask: bytes, output: bytes) -> dict:
    before, after = open_image(base, png=True), open_image(output, png=True)
    if before.size != after.size or after.getexif().get(274, 1) != 1:
        fail("mask_result_dimensions_mismatch")
    alpha = open_image(mask, png=True).getchannel("A")
    channels = ImageChops.difference(before.convert("RGBA"), after.convert("RGBA")).split()
    changed = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2])
    changed = ImageChops.lighter(changed, channels[3])
    changed = changed.point(lambda n: 255 if n else 0)
    outside = ImageChops.multiply(changed, alpha).histogram()[255]
    inside = ImageChops.multiply(changed, ImageOps.invert(alpha)).histogram()[255]
    return {"inside_changed_pixels": inside, "outside_changed_pixels": outside,
            "actual_size": list(after.size), "output_sha256": hashlib.sha256(output).hexdigest(),
            "human_review_required": True, "synthetic": True}
