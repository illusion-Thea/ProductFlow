from __future__ import annotations

import hashlib
import io
import platform

from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError, __version__, features

from productflow_backend.application.composition.contracts import CompositionParameters
from productflow_backend.domain.composition import MAX_COMPOSITION_PIXELS, MAX_IMAGE_BYTES, CompositionError
from productflow_backend.infrastructure.poster.fonts import checked_font
from productflow_backend.infrastructure.poster.layout import measure_layout


def renderer_config() -> dict:
    return {
        "version": "m102-v1",
        "pillow": __version__,
        "freetype": features.version_module("freetype2"),
        "engine": "BASIC",
        "platform": platform.system(),
        "png_compress_level": 6,
    }


def preflight_composition(snapshot: dict, font_bytes: bytes) -> dict:
    if snapshot["renderer"] != renderer_config():
        raise CompositionError("render_config_mismatch", "renderer")
    params = CompositionParameters.model_validate(snapshot["parameters"])
    font = checked_font(font_bytes, snapshot["font"], params.font_size, snapshot["blocks"])
    return measure_layout(snapshot["blocks"], snapshot["output_spec"], params, font)


def compose(snapshot: dict, base_bytes: bytes, font_bytes: bytes) -> tuple[bytes, dict]:
    report = preflight_composition(snapshot, font_bytes)
    if len(base_bytes) > MAX_IMAGE_BYTES or hashlib.sha256(base_bytes).hexdigest() != snapshot["base"]["sha256"]:
        raise CompositionError("base_unavailable", "base_artifact_id")
    try:
        with Image.open(io.BytesIO(base_bytes)) as image:
            if image.width * image.height > MAX_COMPOSITION_PIXELS:
                raise CompositionError("invalid_canvas", "base_artifact_id")
            original_size = list(image.size)
            image = ImageOps.exif_transpose(image).convert("RGBA")
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise CompositionError("base_unavailable", "base_artifact_id") from exc
    params = CompositionParameters.model_validate(snapshot["parameters"])
    canvas = Image.new("RGBA", (report["width"], report["height"]), params.background_color)
    x1, y1, x2, y2 = report["base_box"]
    oriented_size = list(image.size)
    image.thumbnail((x2 - x1, y2 - y1), Image.Resampling.LANCZOS)
    x, y = x1 + (x2 - x1 - image.width) // 2, y1 + (y2 - y1 - image.height) // 2
    canvas.alpha_composite(image, (x, y))
    draw = ImageDraw.Draw(canvas)
    font = checked_font(font_bytes, snapshot["font"], params.font_size, snapshot["blocks"])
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
        "base_transform": {
            "scale_x": image.width / oriented_size[0],
            "scale_y": image.height / oriented_size[1],
            "x": x,
            "y": y,
        },
    }
