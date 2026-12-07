from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from productflow_backend.domain.image_set_plans import NativePlanSuggestions, PlanDocument, PlanEdits, PlanSuggestions
from productflow_backend.domain.image_sets import ImageSetDraft, ImageSetLanguage, ProductAnalysis, TextProductAnalysis


class ImageSetCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft: ImageSetDraft = Field(default_factory=ImageSetDraft)
    title: str | None = Field(default=None, max_length=160)

    def idempotency_payload(self) -> dict:
        """Retain omitted-market request hashes from the deployed legacy contract."""
        value = self.model_dump()
        if "market" not in self.draft.model_fields_set:
            value["draft"].pop("market", None)
        if "product_info_text" not in self.draft.model_fields_set:
            value["draft"].pop("product_info_text", None)
            value["draft"]["info"] = self.draft.info.model_dump()
        if "user_supplementary_input" not in self.draft.model_fields_set:
            value["draft"].pop("user_supplementary_input", None)
        return value


class ImageSetUpdateRequest(ImageSetCreateRequest):
    expected_row_version: StrictInt = Field(ge=1)


class ImageSetVersionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_row_version: StrictInt = Field(ge=1)


class ImageSetAnalysisRequest(ImageSetVersionRequest):
    acknowledge_possible_duplicate_charge: StrictBool = False


class ImageSetAnalysisSubmitRequest(ImageSetAnalysisRequest):
    user_supplementary_input: str = ""

    def idempotency_payload(self) -> dict:
        value = self.model_dump()
        if "user_supplementary_input" not in self.model_fields_set:
            value.pop("user_supplementary_input")
        return value


class ImageSetActionRequest(ImageSetAnalysisRequest):
    expected_operation_version: StrictInt = Field(ge=1)


class ImageSetOperationResponse(BaseModel):
    id: str
    text_task: str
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
    active_planning_operation_id: str | None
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
    result: TextProductAnalysis | ProductAnalysis
    product_info_text: str
    user_supplementary_input: str
    created_at: datetime


class ImageSetSummaryResponse(BaseModel):
    id: str
    title: str | None
    product_name: str
    row_version: int
    draft_revision: int
    active_analysis_operation_id: str | None
    active_planning_operation_id: str | None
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


class ImageSetPlanSaveRequest(ImageSetVersionRequest):
    expected_plan_id: UUID | None
    edits: PlanEdits


class ImageSetPlanSelectionRequest(ImageSetVersionRequest):
    expected_plan_id: UUID | None
    selected_version_id: UUID


class ImageSetPlanVersionResponse(BaseModel):
    id: str
    language: ImageSetLanguage
    parent_version_id: str | None
    source: str
    operation_id: str | None
    input_revision: int
    input_hash: str
    schema_version: int
    document: PlanDocument
    suggestions: NativePlanSuggestions | PlanSuggestions | None
    created_at: datetime


class ImageSetPlanResponse(BaseModel):
    image_set_id: str
    language: ImageSetLanguage
    row_version: int
    current_input_hash: str
    stale: bool
    version: ImageSetPlanVersionResponse | None
