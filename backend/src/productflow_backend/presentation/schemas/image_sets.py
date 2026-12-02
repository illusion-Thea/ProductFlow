from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from productflow_backend.domain.image_sets import ImageSetDraft, ProductAnalysis


class ImageSetCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft: ImageSetDraft = Field(default_factory=ImageSetDraft)
    title: str | None = Field(default=None, max_length=160)


class ImageSetUpdateRequest(ImageSetCreateRequest):
    expected_row_version: StrictInt = Field(ge=1)


class ImageSetVersionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_row_version: StrictInt = Field(ge=1)


class ImageSetAnalysisRequest(ImageSetVersionRequest):
    acknowledge_possible_duplicate_charge: StrictBool = False


class ImageSetActionRequest(ImageSetAnalysisRequest):
    expected_operation_version: StrictInt = Field(ge=1)


class ImageSetOperationResponse(BaseModel):
    id: str
    state: str
    row_version: int
    cancel_requested: bool
    error: str | None
    wait_closed: bool
    model: str
    is_mock: bool
    request_id: str | None
    request_outcome: str | None
    cost_state: str | None
    cost_actual: str | None
    usage: dict | None


class ImageSetStatusResponse(BaseModel):
    id: str
    row_version: int
    draft_revision: int
    active_analysis_operation_id: str | None
    latest_analysis_id: str | None
    has_uncertain_request: bool
    operation: ImageSetOperationResponse | None


class ImageSetAssetResponse(BaseModel):
    id: str
    filename: str
    mime_type: str
    byte_size: int
    processed_byte_size: int | None
    original_width: int | None
    original_height: int | None
    resized: bool | None
    width: int
    height: int
    position: int
    preview_url: str


class ImageSetAnalysisResponse(BaseModel):
    id: str
    operation_id: str
    input_revision: int
    schema_version: int
    result: ProductAnalysis
    created_at: datetime


class ImageSetSummaryResponse(BaseModel):
    id: str
    title: str | None
    product_name: str
    row_version: int
    draft_revision: int
    active_analysis_operation_id: str | None
    latest_analysis_id: str | None
    created_at: datetime
    updated_at: datetime


class ImageSetDetailResponse(ImageSetSummaryResponse):
    draft: ImageSetDraft
    assets: list[ImageSetAssetResponse]
    latest_analysis: ImageSetAnalysisResponse | None


class ImageSetListResponse(BaseModel):
    items: list[ImageSetSummaryResponse]
    total: int
