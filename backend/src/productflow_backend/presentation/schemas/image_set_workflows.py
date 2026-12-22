"""Reference workflow DTOs, introduced before route activation."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt, model_validator

from productflow_backend.domain.image_set_result_reviews import ResultReviewReport
from productflow_backend.domain.image_set_workflows import (
    ResultReviewDocument,
    Sha256,
    WorkflowContextSnapshot,
    WorkflowContract,
)


class WorkflowResponse(WorkflowContract):
    environment: Sha256


class WorkflowScope(WorkflowResponse):
    set_id: UUID
    context_id: UUID
    item_id: UUID


class WorkflowContextResponse(WorkflowResponse):
    id: UUID
    set_id: UUID
    snapshot: WorkflowContextSnapshot
    input_sha256: Sha256
    created_at: datetime


class WorkflowContextReceipt(WorkflowContextResponse):
    accepted_root_version: StrictInt = Field(gt=0)


class ReferenceAssetResponse(WorkflowResponse):
    id: UUID
    set_id: UUID
    filename: str
    mime_type: str
    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)
    byte_size: StrictInt = Field(gt=0)
    sha256: Sha256
    original_sha256: Sha256
    content_url: str


class SlotDraftResponse(WorkflowScope):
    id: UUID
    row_version: StrictInt = Field(gt=0)
    reference_asset_id: UUID | None
    copy_text: str = Field(alias="copy")
    visual_prompt: str
    input_sha256: Sha256
    selected_prompt_version_id: UUID | None
    confirmed_prompt_version_id: UUID | None
    plan_warnings: list[str] = Field(default_factory=list)


class SlotPlanSelection(WorkflowContract):
    expected_draft_id: UUID
    expected_row_version: StrictInt = Field(gt=0)
    expected_input_sha256: Sha256
    prompt_version_id: UUID


class SlotPlanConfirmation(SlotPlanSelection):
    acknowledge_warnings: StrictBool = False


class WorkflowContextCreate(WorkflowContract):
    expected_row_version: StrictInt = Field(gt=0)


class SlotDraftPatch(WorkflowContract):
    expected_draft_id: UUID
    expected_row_version: StrictInt = Field(gt=0)
    reference_asset_id: UUID | None = None
    copy_text: str | None = Field(default=None, alias="copy")
    visual_prompt: str | None = None

    @model_validator(mode="after")
    def editable_fields(self) -> SlotDraftPatch:
        fields = self.model_fields_set & {"reference_asset_id", "copy_text", "visual_prompt"}
        if not fields:
            raise ValueError("请提供需要保存的草稿内容")
        if any(getattr(self, field) is None for field in fields - {"reference_asset_id"}):
            raise ValueError("草稿文字不能为 null；清空时请传空字符串")
        return self


class WorkflowCapabilities(WorkflowContract):
    reference_guided_enabled: bool
    reference_upload_max_bytes: int
    reference_upload_max_pixels: int
    reference_processed_max_bytes: int


class SlotPromptVersionResponse(WorkflowScope):
    id: UUID
    slot_draft_id: UUID
    revision_draft_id: UUID | None
    source: Literal["manual", "reference_analysis", "prompt_rewrite"]
    source_prompt_version_id: UUID | None
    reference_asset_id: UUID | None
    copy_text: str = Field(alias="copy")
    visual_prompt: str
    input_sha256: Sha256
    rules_version: str
    rules_sha256: Sha256
    operation_id: UUID | None
    attempt_id: UUID | None
    document: dict
    applicable: bool
    created_at: datetime


class ResultReviewResponse(WorkflowScope):
    id: UUID
    document: ResultReviewDocument | ResultReviewReport
    input_sha256: Sha256
    operation_id: UUID
    attempt_id: UUID
    composite_sha256: Sha256
    rules_version: str
    rules_sha256: Sha256
    created_at: datetime
    model: str
    is_mock: bool
    historical: bool
