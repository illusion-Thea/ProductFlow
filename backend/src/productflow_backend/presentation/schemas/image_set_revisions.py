from __future__ import annotations

from uuid import UUID

from pydantic import Field, StrictBool

from productflow_backend.domain.image_sets import Contract
from productflow_backend.presentation.schemas.image_set_generation import CompositeResponse, CompositionDraftVersion


class RevisionDraftEdit(CompositionDraftVersion):
    prompt: str = Field(max_length=100000)
    selected_asset_ids: list[UUID] = Field(min_length=1, max_length=6)


class RevisionDraftConfirm(CompositionDraftVersion):
    input_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    acknowledge_possible_duplicate_charge: StrictBool = False


class RevisionEvidenceResponse(Contract):
    id: str
    name: str
    primary: bool
    preview_url: str
    width: int
    height: int


class RevisionDraftResponse(Contract):
    id: str
    image_set_id: str
    source_composite: CompositeResponse
    source_base_url: str
    row_version: int
    prompt: str
    assets: list[RevisionEvidenceResponse]
    selected_asset_ids: list[str]
    input_max_count: int
    model: str
    is_mock: bool
    creates_new_round: bool
    has_uncertain_request: bool
    input_sha256: str | None
    preflight: dict | None
    accepted_operation_id: str | None
