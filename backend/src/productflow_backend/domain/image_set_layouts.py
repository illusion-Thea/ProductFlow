"""Editable, canvas-relative text overlays for independent image sets."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from productflow_backend.domain.composition import MAX_COMPOSITION_PIXELS, MAX_TEXT_CHARACTERS, CompositionError


class OverlayLayout(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: StrictInt = Field(ge=0, le=8192)
    y: StrictInt = Field(ge=0, le=8192)
    box_width: StrictInt = Field(ge=1, le=8192)
    box_height: StrictInt = Field(ge=1, le=8192)
    font_size: StrictInt = Field(ge=8, le=256)
    line_spacing: StrictInt = Field(default=8, ge=0, le=128)
    align: Literal["left", "center", "right"] = "left"
    text_color: str = Field(default="#202020", pattern=r"^#[0-9A-Fa-f]{6}$")
    background_color: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    negative_space: str = Field(default="", max_length=2048)

    def validate_canvas(self, spec: dict) -> tuple[int, int]:
        width, height = spec.get("width"), spec.get("height")
        if (
            type(width) is not int
            or type(height) is not int
            or not 16 <= width <= 8192
            or not 16 <= height <= 8192
            or width * height > MAX_COMPOSITION_PIXELS
        ):
            raise CompositionError("invalid_canvas", "output_spec")
        if self.x + self.box_width > width or self.y + self.box_height > height:
            raise CompositionError("invalid_layout", "parameters", reason="outside_canvas")
        return width, height


def overlay_blocks(text: str) -> list[dict[str, str]]:
    """Empty copy is an editable empty layer; never reserve a separate text band."""
    if not isinstance(text, str) or len(text) > MAX_TEXT_CHARACTERS:
        raise CompositionError("composition_text_limit", "copy")
    return [{"id": "copy", "text": text}] if text else []


def manual_overlay_layout(width: int, height: int) -> OverlayLayout:
    """Initial manual layout only; never replace an existing AI or confirmed layout."""
    inset = min(max(8, int(width * 0.05 + 0.5)), width // 4, height // 4)
    return OverlayLayout(x=inset, y=inset, box_width=max(1, width - 2 * inset),
                         box_height=max(1, int(height * 0.3 + 0.5)),
                         font_size=max(8, min(64, int(width / 32 + 0.5))))
