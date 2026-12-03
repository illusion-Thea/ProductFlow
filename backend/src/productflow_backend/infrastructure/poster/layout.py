from __future__ import annotations

from typing import Literal

from PIL import Image, ImageDraw, ImageFont

from productflow_backend.application.composition.contracts import CompositionParameters, validate_canvas
from productflow_backend.domain.composition import CompositionError


def measure_layout(blocks: list[dict], spec: dict, params: CompositionParameters, font: ImageFont.FreeTypeFont) -> dict:
    width, height = validate_canvas(spec, params)
    left, top = params.padding, height - params.text_height - params.padding
    right, bottom = width - params.padding, height - params.padding
    lines = measure_text_box(
        blocks,
        font,
        (left, top, right, bottom),
        align=params.align,
        line_spacing=params.line_spacing,
        block_spacing=params.block_spacing,
    )
    return {
        "width": width,
        "height": height,
        "lines": lines,
        "text_box": [left, top, right, bottom],
        "base_box": [params.padding, params.padding, width - params.padding, top - params.padding],
    }


def measure_text_box(
    blocks: list[dict],
    font: ImageFont.FreeTypeFont,
    box: tuple[int, int, int, int],
    *,
    align: Literal["left", "center", "right"],
    line_spacing: int,
    block_spacing: int = 0,
) -> list[dict]:
    """Use the same glyph measurement/wrapping for legacy bands and movable overlays."""
    left, top, right, bottom = box
    draw = ImageDraw.Draw(Image.new("L", (1, 1)))
    ascent, descent = font.getmetrics()
    line_height = ascent + descent
    cursor = top
    lines: list[dict] = []
    for block in blocks:
        text = block["text"]
        start = 0
        while start < len(text):
            end = start
            while end < len(text) and text[end] != "\n":
                bbox = draw.textbbox((0, 0), text[start : end + 1], font=font, anchor="lt")
                if bbox[2] - bbox[0] > right - left:
                    break
                end += 1
            if end == start and text[start] != "\n":
                raise CompositionError("text_overflow", block["id"], box=[left, top, right, bottom], reason="width")
            value = text[start:end]
            bbox = draw.textbbox((0, 0), value, font=font, anchor="lt")
            actual_height = max(line_height, bbox[3] - bbox[1])
            if cursor + actual_height > bottom:
                raise CompositionError(
                    "text_overflow",
                    block["id"],
                    box=[left, top, right, bottom],
                    required_bottom=cursor + actual_height,
                    reason="height",
                )
            extra = (right - left) - (bbox[2] - bbox[0])
            offset = extra // 2 if align == "center" else extra if align == "right" else 0
            lines.append(
                {
                    "block_id": block["id"],
                    "start": start,
                    "end": end,
                    "text": value,
                    "x": left + offset - bbox[0],
                    "y": cursor - bbox[1],
                    "bbox": list(bbox),
                }
            )
            cursor += actual_height + line_spacing
            start = end + 1 if end < len(text) and text[end] == "\n" else end
        cursor += block_spacing
    return lines
