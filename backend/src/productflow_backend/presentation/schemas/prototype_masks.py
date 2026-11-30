from pydantic import BaseModel, ConfigDict, Field, model_validator

from productflow_backend.config import get_settings


class MaskRect(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    x: float = Field(ge=0)
    y: float = Field(ge=0)
    width: float = Field(gt=0)
    height: float = Field(gt=0)


class MaskPrepareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    expected_row_version: int = Field(ge=1)
    parent_composite_id: str
    base_artifact_id: str
    prompt: str = Field(min_length=1, max_length=100_000)
    preview_width: float = Field(gt=0, le=16000)
    preview_height: float = Field(gt=0, le=16000)
    rect: MaskRect | None = None
    alpha_png_base64: str | None = Field(default=None, max_length=35_000_000)

    @model_validator(mode="after")
    def one_selection(self):
        if (self.rect is None) == (self.alpha_png_base64 is None) or not self.prompt.strip():
            raise ValueError("mask_one_selection_and_prompt_required")
        if len(self.prompt) > get_settings().image_session_prompt_max_length:
            raise ValueError("mask_prompt_too_long")
        return self


class MaskConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_row_version: int = Field(ge=1)
    input_sha256: str = Field(pattern="^[0-9a-f]{64}$")
