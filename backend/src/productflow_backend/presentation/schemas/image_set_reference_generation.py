"""Exact-source preflight and receipt contracts for one image request."""

from typing import Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt

from productflow_backend.domain.image_set_workflows import Sha256, WorkflowContract
from productflow_backend.domain.image_sets import ImageSetLanguage
from productflow_backend.presentation.schemas.image_set_generation import GenerationResponse
from productflow_backend.presentation.schemas.image_set_workflows import WorkflowScope


class ReferenceGenerationInput(WorkflowContract):
    expected_draft_id: UUID
    expected_row_version: StrictInt = Field(gt=0)
    expected_input_sha256: Sha256
    prompt_version_id: UUID
    selected_asset_ids: list[UUID] = Field(min_length=1, max_length=6)


class ReferenceGenerationConfirm(ReferenceGenerationInput):
    preflight_sha256: Sha256
    acknowledge_possible_duplicate_charge: StrictBool = False


class GenerationInputImage(WorkflowContract):
    asset_id: UUID
    sha256: Sha256
    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)
    byte_size: StrictInt = Field(gt=0)
    primary: bool


class ReferenceGenerationPreflight(WorkflowScope):
    draft_id: UUID
    draft_row_version: StrictInt = Field(gt=0)
    prompt_version_id: UUID
    input_sha256: Sha256
    compiled_prompt: str
    copy_text: str = Field(alias="copy")
    language: ImageSetLanguage
    compiler_version: Literal["reference_rebuild_v1"]
    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)
    model: str
    is_mock: bool
    has_uncertain_request: StrictBool
    image_count: StrictInt = Field(gt=0, le=6)
    image_total_bytes: StrictInt = Field(gt=0)
    images: list[GenerationInputImage] = Field(min_length=1, max_length=6)


class ReferenceGenerationReceipt(WorkflowScope):
    draft_id: UUID
    accepted_draft_version: StrictInt = Field(gt=0)
    prompt_version_id: UUID
    input_sha256: Sha256
    operation_id: UUID
    generation_item_id: UUID
    generation: GenerationResponse
