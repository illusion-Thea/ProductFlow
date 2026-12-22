from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field, StrictBool, StrictInt

from productflow_backend.domain.image_set_layouts import OverlayLayout
from productflow_backend.domain.image_sets import Contract, ImageKind, ImageSetLanguage


class GenerationRequest(Contract):
    expected_row_version: StrictInt = Field(ge=1)
    plan_version_id: UUID
    language: ImageSetLanguage
    acknowledge_possible_duplicate_charge: StrictBool = False
    position_key: str | None = Field(default=None, pattern=r"^(selling|scene|white|detail)-(?:[1-9]|10)$")


class GenerationSlotVersion(Contract):
    expected_item_version: StrictInt = Field(ge=1)


class GenerationSlotEdit(GenerationSlotVersion):
    copy_text: str = Field(alias="copy", max_length=10000)
    prompt: str = Field(max_length=120000)


class GenerationSlotConfirm(GenerationSlotVersion):
    acknowledge_possible_duplicate_charge: StrictBool = False


class GenerationCancelRequest(Contract):
    expected_generation_version: StrictInt = Field(ge=1)


class GenerationActionRequest(Contract):
    expected_operation_version: StrictInt = Field(ge=1)
    acknowledge_possible_duplicate_charge: StrictBool = False
    reason: str = Field(default="", max_length=1000)


class ImageOperationResponse(Contract):
    id: str
    row_version: int
    state: str
    kind: Literal["image", "local_composition"]
    phase: str
    wait_closed: bool
    error: str | None
    is_mock: bool
    model: str | None
    request_id: str | None
    cost_state: str | None
    cost_actual: str | None
    usage: dict | None


class CompositeResponse(Contract):
    parent_composite_id: str | None = None
    context_id: str | None = None
    model_config = ConfigDict(extra="forbid", serialize_by_alias=True)
    id: str
    item_id: str
    generation_id: str
    generation_item_id: str
    version_no: int
    created_at: datetime
    copy_text: str = Field(alias="copy")
    render_mode: Literal["local_overlay", "native"] = "local_overlay"
    layout: OverlayLayout | None
    language: ImageSetLanguage
    width: int
    height: int
    byte_size: int
    sha256: str
    is_late: bool
    preview_url: str
    download_url: str
    feedback: Literal["undecided", "adopted", "discarded"] = "undecided"
    feedback_version: int = 0
    feedback_actor: str | None = None
    feedback_updated_at: datetime | None = None
    prompt: str
    base_artifact_id: str | None


class GenerationItemResponse(Contract):
    model_config = ConfigDict(extra="forbid", serialize_by_alias=True)
    id: str
    item_id: str
    row_version: int = 1
    kind: ImageKind
    number: int
    width: int
    height: int
    purpose: str
    copy_text: str = Field(alias="copy")
    prompt: str
    render_mode: Literal["local_overlay", "native"] = "local_overlay"
    layout: OverlayLayout | None
    operation: ImageOperationResponse | None
    composite: CompositeResponse | None
    current_composite: CompositeResponse | None = None
    selection_version: int = 0


class GenerationSummary(Contract):
    id: str
    image_set_id: str
    plan_version_id: str | None
    workflow_mode: Literal["planned", "reference_guided"] = "planned"
    context_id: str | None = None
    language: ImageSetLanguage
    created_at: datetime
    state: Literal["active", "finished", "cancelled"]
    row_version: int
    status_version: int
    cancel_requested: bool
    kind: Literal["whole", "single_revision"] = "whole"
    source_composite_id: str | None = None
    confirmation_mode: Literal["all", "per_slot"] = "all"


class GenerationResponse(GenerationSummary):
    items: list[GenerationItemResponse]
    has_uncertain_request: bool = False


class GenerationItemStatus(Contract):
    id: str
    row_version: int = 1
    operation: ImageOperationResponse | None
    latest_composite_id: str | None
    current_composite_id: str | None = None
    selection_version: int = 0
    latest_feedback_version: int = 0
    current_feedback_version: int = 0


class GenerationStatusResponse(GenerationSummary):
    items: list[GenerationItemStatus]
    has_uncertain_request: bool = False


class CompositionDraftResponse(Contract):
    model_config = ConfigDict(extra="forbid", serialize_by_alias=True)
    id: str
    image_set_id: str
    generation_id: str
    generation_item_id: str
    source_composite_id: str
    row_version: int
    copy_text: str = Field(alias="copy")
    layout: OverlayLayout
    language: ImageSetLanguage
    input_sha256: str | None
    preflight: dict | None
    accepted_operation_id: str | None


class CompositionDraftVersion(Contract):
    expected_draft_version: StrictInt = Field(ge=1)


class CompositionDraftEdit(CompositionDraftVersion):
    copy_text: str = Field(alias="copy", max_length=10000)
    layout: OverlayLayout


class CompositionDraftConfirm(CompositionDraftVersion):
    input_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    language: ImageSetLanguage
