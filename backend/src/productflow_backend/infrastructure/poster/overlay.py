"""Deterministic full-canvas composition; legacy prototype layouts keep their renderer."""

from __future__ import annotations

import hashlib
import io

from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError

from productflow_backend.domain.composition import MAX_COMPOSITION_PIXELS, MAX_IMAGE_BYTES, CompositionError
from productflow_backend.domain.image_set_layouts import OverlayLayout, overlay_blocks
from productflow_backend.infrastructure.poster.compositor import renderer_config
from productflow_backend.infrastructure.poster.fonts import checked_font
from productflow_backend.infrastructure.poster.layout import measure_text_box


def overlay_renderer_config() -> dict:
    return {**renderer_config(), "version": "image-set-overlay-v1", "fit": "contain-upscale"}


def preflight_overlay(snapshot: dict, font_bytes: bytes) -> dict:
    if snapshot["renderer"] != overlay_renderer_config():
        raise CompositionError("render_config_mismatch", "renderer")
    params = OverlayLayout.model_validate(snapshot["parameters"])
    width, height = params.validate_canvas(snapshot["output_spec"])
    blocks = overlay_blocks(snapshot["copy"])
    font = checked_font(font_bytes, snapshot["font"], params.font_size, blocks)
    box = (params.x, params.y, params.x + params.box_width, params.y + params.box_height)
    return {
        "width": width,
        "height": height,
        "lines": measure_text_box(blocks, font, box, align=params.align, line_spacing=params.line_spacing),
        "text_box": list(box),
        "base_box": [0, 0, width, height],
    }


def compose_overlay(snapshot: dict, base_bytes: bytes, font_bytes: bytes) -> tuple[bytes, dict]:
    report = preflight_overlay(snapshot, font_bytes)
    if len(base_bytes) > MAX_IMAGE_BYTES or hashlib.sha256(base_bytes).hexdigest() != snapshot["base"]["sha256"]:
        raise CompositionError("base_unavailable", "base_artifact_id")
    try:
        with Image.open(io.BytesIO(base_bytes)) as source:
            if source.width * source.height > MAX_COMPOSITION_PIXELS:
                raise CompositionError("invalid_canvas", "base_artifact_id")
            if getattr(source, "n_frames", 1) != 1:
                raise CompositionError("base_unavailable", "base_artifact_id")
            original_size = list(source.size)
            image = ImageOps.exif_transpose(source).convert("RGBA")
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise CompositionError("base_unavailable", "base_artifact_id") from exc
    params = OverlayLayout.model_validate(snapshot["parameters"])
    width, height = report["width"], report["height"]
    oriented_size = list(image.size)
    scale = min(width / image.width, height / image.height)
    fitted = (max(1, min(width, round(image.width * scale))), max(1, min(height, round(image.height * scale))))
    image = image.resize(fitted, Image.Resampling.LANCZOS)
    x, y = (width - image.width) // 2, (height - image.height) // 2
    canvas = Image.new("RGBA", (width, height), params.background_color)
    canvas.alpha_composite(image, (x, y))
    draw = ImageDraw.Draw(canvas)
    font = checked_font(font_bytes, snapshot["font"], params.font_size, overlay_blocks(snapshot["copy"]))
    for line in report["lines"]:
        draw.text((line["x"], line["y"]), line["text"], font=font, fill=params.text_color, anchor="lt")
    output = io.BytesIO()
    canvas.convert("RGB").save(output, format="PNG", compress_level=6)
    data = output.getvalue()
    if len(data) > MAX_IMAGE_BYTES:
        raise CompositionError("composition_file_limit")
    return data, {
        **report,
        "original_size": original_size,
        "oriented_size": oriented_size,
        "fitted_size": list(fitted),
        "base_transform": {
            "scale": scale,
            "scale_x": image.width / oriented_size[0],
            "scale_y": image.height / oriented_size[1],
            "x": x,
            "y": y,
        },
    }
