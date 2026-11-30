from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from productflow_backend.domain.composition import MAX_COMPOSITION_PIXELS, CompositionError


class CompositionParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    font_size: int = Field(default=32, ge=8, le=256)
    padding: int = Field(default=32, ge=0, le=512)
    text_height: int = Field(default=480, ge=32, le=4096)
    line_spacing: int = Field(default=8, ge=0, le=128)
    block_spacing: int = Field(default=12, ge=0, le=128)
    text_color: str = Field(default="#202020", pattern=r"^#[0-9a-fA-F]{6}$")
    background_color: str = Field(default="#FFFFFF", pattern=r"^#[0-9a-fA-F]{6}$")
    align: Literal["left", "center", "right"] = "left"


def validate_canvas(spec: dict, params: CompositionParameters) -> tuple[int, int]:
    width, height = spec["width"], spec["height"]
    if width < 16 or height < 16 or width * height > MAX_COMPOSITION_PIXELS:
        raise CompositionError("invalid_canvas", "output_spec")
    if width <= 2 * params.padding or height <= params.text_height + 3 * params.padding:
        raise CompositionError("invalid_layout", "parameters", width=width, height=height)
    return width, height
