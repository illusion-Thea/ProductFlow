"""Scoped execution receipts and lightweight poll contracts."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import Field, StrictInt

from productflow_backend.domain.image_set_workflows import Sha256, WorkflowContract, WorkflowTask
from productflow_backend.domain.model_execution import OperationState
from productflow_backend.presentation.schemas.image_set_workflows import WorkflowResponse, WorkflowScope

WorkflowAction = Literal["cancel", "retry", "close-wait", "resume-local", "end-local"]


class AnalysisSubmit(WorkflowContract):
    expected_draft_id: UUID
    expected_draft_version: StrictInt = Field(gt=0)
    acknowledge_possible_duplicate_charge: bool = False


class RewriteSubmit(AnalysisSubmit):
    expected_revision_version: StrictInt = Field(gt=0)


class ReviewSubmit(WorkflowContract):
    acknowledge_possible_duplicate_charge: bool = False
    include_reference: bool = False


class OperationAction(WorkflowContract):
    expected_operation_version: StrictInt = Field(gt=0)
    acknowledge_possible_duplicate_charge: bool = False
    reason: str = Field(default="", max_length=1000)


class OperationSummary(WorkflowContract):
    id: UUID
    task: WorkflowTask | None
    kind: Literal["text", "image", "local_composition"]
    state: OperationState
    row_version: StrictInt = Field(gt=0)
    phase: str
    slot_draft_id: UUID | None
    revision_draft_id: UUID | None
    composite_id: UUID | None
    generation_id: UUID | None
    parent_operation_id: UUID | None
    wait_closed: bool
    cancel_requested: bool
    allowed_actions: list[WorkflowAction]
    error: str | None
    request_id: str | None
    request_outcome: str | None
    cost_state: str | None
    is_mock: bool | None


class OperationReceipt(WorkflowScope):
    operation_id: UUID
    accepted_draft_version: StrictInt | None
    accepted_revision_version: StrictInt | None
    operation: OperationSummary


class PreparationAdmission(WorkflowContract):
    can_submit: bool
    requires_acknowledgement: bool


class ResultReviewStatus(WorkflowScope):
    composite_id: UUID
    status_revision: Sha256
    operation: OperationSummary | None
    admission: PreparationAdmission
    provider_error: str | None
    model: str | None
    reference_available: bool
    artifact_revision: StrictInt = Field(ge=0)
    latest_review_id: UUID | None


class ItemStatus(WorkflowContract):
    item_id: UUID
    draft_id: UUID
    draft_row_version: StrictInt = Field(gt=0)
    artifact_revision: StrictInt = Field(ge=0)
    latest_prompt_version_id: UUID | None
    latest_review_id: UUID | None
    preparation: OperationSummary | None
    image: OperationSummary | None
    review: OperationSummary | None
    preparation_admission: PreparationAdmission
    rewrite_admission: PreparationAdmission


class WorkflowStatus(WorkflowResponse):
    set_id: UUID
    context_id: UUID
    status_revision: Sha256
    source_current: bool
    items: list[ItemStatus] = Field(max_length=10)
