from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, StrictInt

from productflow_backend.domain.image_sets import Contract
from productflow_backend.presentation.schemas.image_set_generation import CompositeResponse

Feedback = Literal["undecided", "adopted", "discarded"]


class FeedbackRequest(Contract):
    expected_feedback_version: StrictInt = Field(ge=0)
    feedback: Feedback
    reason: str | None = Field(default=None, max_length=2000)


class SelectionRequest(Contract):
    expected_selection_version: StrictInt = Field(ge=0)
    composite_id: UUID | None
    reason: str | None = Field(default=None, max_length=2000)


class SelectionResponse(Contract):
    image_set_id: str
    generation_id: str
    generation_item_id: str
    composite_id: str | None
    row_version: int
    actor_label: str | None
    updated_at: datetime | None


class FeedbackResponse(Contract):
    composite: CompositeResponse
    selection: SelectionResponse


class FeedbackEventResponse(Contract):
    id: str
    composite_id: str
    revision: int
    previous_feedback: Feedback
    feedback: Feedback
    actor_label: str
    reason: str | None
    created_at: datetime


class SelectionEventResponse(Contract):
    id: str
    generation_item_id: str
    revision: int
    previous_composite_id: str | None
    composite_id: str | None
    actor_label: str
    reason: str | None
    created_at: datetime
    version_no: int | None = None
