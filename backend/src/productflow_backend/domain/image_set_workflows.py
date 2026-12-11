"""Reference-guided preparation contracts; independent of formal production slots."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from productflow_backend.domain.errors import BusinessError
from productflow_backend.domain.image_sets import ImageKind, ImageSetLanguage

Sha256 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
WorkflowTask = Literal["reference_analysis", "prompt_rewrite", "result_review"]
WorkflowMode = Literal["planned", "reference_guided"]


class ReferenceWorkflowDisabled(BusinessError):
    status_code = 403


class WorkflowContract(BaseModel):
    model_config = ConfigDict(extra="forbid", serialize_by_alias=True)


class ProductEvidence(WorkflowContract):
    asset_id: UUID
    sha256: Sha256


class SlotSpecification(WorkflowContract):
    item_id: UUID
    kind: ImageKind
    number: StrictInt = Field(ge=1, le=10)
    width: StrictInt = Field(ge=512, le=8192, multiple_of=16)
    height: StrictInt = Field(ge=512, le=8192, multiple_of=16)


class WorkflowContextSnapshot(WorkflowContract):
    schema_version: Literal[1] = 1
    workflow_mode: Literal["reference_guided"] = "reference_guided"
    language: ImageSetLanguage
    source_draft_revision: StrictInt = Field(gt=0)
    source_root_version: StrictInt = Field(gt=0)
    product_assets: list[ProductEvidence] = Field(min_length=1, max_length=6)
    product_info_text: str
    user_supplementary_input: str = ""
    platform: Literal["TikTok Shop", "Shopee", "Lazada"]
    market: Literal["ID", "MY", "PH"]
    items: list[SlotSpecification] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def unique_sources(self) -> WorkflowContextSnapshot:
        if len({asset.asset_id for asset in self.product_assets}) != len(self.product_assets):
            raise ValueError("商品图片不能重复")
        if len({item.item_id for item in self.items}) != len(self.items) or len(
            {(item.kind, item.number) for item in self.items}
        ) != len(self.items):
            raise ValueError("图片槽位不能重复")
        return self


SummaryText = Annotated[str, Field(min_length=1, max_length=2000)]


class ReferenceAnalysisResult(WorkflowContract):
    language: ImageSetLanguage
    reference_observations: list[SummaryText] = Field(min_length=1, max_length=20)
    product_anchors: list[SummaryText] = Field(min_length=1, max_length=20)
    copy_text: str = Field(alias="copy", max_length=100_000)
    visual_prompt: str = Field(min_length=1, max_length=100_000)
    conflicts: list[SummaryText] = Field(max_length=20)
    unknowns: list[SummaryText] = Field(max_length=20)


class PromptRewriteResult(WorkflowContract):
    language: ImageSetLanguage
    change_items: list[str]
    preserve_items: list[str]
    edit_prompt: str
    copy_text: str = Field(alias="copy")
    conflicts: list[str]


class ResultReviewItem(WorkflowContract):
    category: Literal["product_consistency", "structure", "anatomy_clothing", "text", "layout", "specification"]
    status: Literal["passed", "issue", "unverifiable"]
    evidence: str
    suggestion: str


class ResultReviewDocument(WorkflowContract):
    composite_id: UUID
    items: list[ResultReviewItem] = Field(min_length=1)
