from typing import Literal

from pydantic import Field, field_validator

from productflow_backend.domain.image_sets import Contract


class ExportRequest(Contract):
    spec_ids: list[Literal[800, 1200]] = Field(min_length=1, max_length=2)

    @field_validator("spec_ids", mode="before")
    @classmethod
    def unique_specs(cls, value: object) -> object:
        if not isinstance(value, list) or any(type(item) is not int for item in value) or len(set(value)) != len(value):
            raise ValueError("请选择不重复的 800 或 1200 规格。")
        return value


class ExportFile(Contract):
    id: str
    width: int
    height: int
    byte_size: int
    sha256: str
    preview_url: str
    download_url: str
    filename: str


class ExportOption(Contract):
    spec_id: Literal[800, 1200]
    status: Literal["not_prepared", "ready", "unavailable", "failed"]
    reason: str | None
    file: ExportFile | None


class ExportsResponse(Contract):
    image_set_id: str
    composite_id: str
    source_sha256: str
    variants: list[ExportOption]
