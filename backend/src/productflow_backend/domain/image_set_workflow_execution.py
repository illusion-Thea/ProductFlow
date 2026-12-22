"""Frozen per-slot text requests. These do not change legacy analysis/plan schemas."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import Field, StrictInt, model_validator

from productflow_backend.domain.image_set_result_reviews import ReviewFileFacts
from productflow_backend.domain.image_set_workflows import (
    PromptRewriteResult,
    ReferenceAnalysisResult,
    ResultReviewDocument,
    Sha256,
    WorkflowContract,
    WorkflowTask,
)
from productflow_backend.domain.image_sets import ImageSetLanguage

OUTPUTS = {
    "reference_analysis": ReferenceAnalysisResult,
    "prompt_rewrite": PromptRewriteResult,
    "result_review": ResultReviewDocument,
}
ARTIFACTS = {task: f"workflow_{task}" for task in OUTPUTS}
PREPARATION_TASKS = ("reference_analysis", "prompt_rewrite")
WORKFLOW_PROTOCOL = "image-set-workflow-v1"
BLOCKING_STATES = ("queued", "running", "dispatch_blocked", "awaiting_local_decision", "unknown")


def uses_workflow_protocol(task: str | None, snapshot: dict) -> bool:
    """Fence both new text tasks and reference-guided image/local stages from legacy workers."""
    return task is not None or snapshot.get("workflow_mode") == "reference_guided"


def blocks_workflow_submission(state: str, wait_closed: bool, acknowledge: bool = False) -> bool:
    return state in BLOCKING_STATES and not (state == "unknown" and wait_closed and acknowledge)


class WorkflowImage(WorkflowContract):
    id: UUID
    role: Literal["product_original", "product_angle", "target_reference", "selected_composite"]
    normalized_path: str = Field(min_length=1)
    normalized_sha256: Sha256
    mime_type: Literal["image/png", "image/jpeg", "image/webp"] = "image/png"
    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)


class WorkflowTextInput(WorkflowContract):
    schema_version: Literal[1] = 1
    workflow_schema: Literal["slot_text_v1"] = "slot_text_v1"
    source_kind: Literal["image_set"] = "image_set"
    image_set_workflow_task: WorkflowTask
    image_set_id: UUID
    context_id: UUID
    context_input_hash: Sha256
    source_draft_revision: StrictInt = Field(gt=0)
    item_id: UUID
    slot_draft_id: UUID | None
    draft_row_version: StrictInt | None
    draft_input_hash: Sha256 | None
    reference_asset_id: UUID | None
    reference_sha256: Sha256 | None
    revision_draft_id: UUID | None
    revision_row_version: StrictInt | None
    revision_input_hash: Sha256 | None
    composite_id: UUID | None
    source_composite_id: UUID | None
    source_prompt_version_id: UUID | None
    language: ImageSetLanguage
    platform: str
    product_info_text: str
    user_supplementary_input: str
    copy_text: str = Field(alias="copy")
    visual_prompt: str
    feedback: str
    source_copy: str | None = None
    source_visual_prompt: str | None = None
    review_source_operation_id: UUID | None = None
    review_include_reference: bool = False
    review_specification: dict[str, Any] | None = None
    review_file_facts: ReviewFileFacts | None = None
    specification: dict[str, Any]
    assets: list[WorkflowImage] = Field(min_length=2, max_length=8)
    provider: dict[str, Any]
    workflow_instructions: str = Field(min_length=1)
    response_schema: dict[str, Any]
    rules_version: str = Field(min_length=1)
    rules_sha256: Sha256

    @model_validator(mode="after")
    def task_sources(self) -> WorkflowTextInput:
        roles = [asset.role for asset in self.assets]
        if roles.count("product_original") != 1 or roles[0] != "product_original":
            raise ValueError("缺少明确的主商品原图")
        if len({(asset.role, asset.id) for asset in self.assets}) != len(self.assets):
            raise ValueError("任务输入图片重复")
        if self.image_set_workflow_task == "reference_analysis":
            if not all(
                (
                    self.slot_draft_id,
                    self.draft_row_version,
                    self.draft_input_hash,
                    self.reference_asset_id,
                    self.reference_sha256,
                )
            ) or any((self.revision_draft_id, self.composite_id, self.source_composite_id)):
                raise ValueError("目标图解来源不完整")
            targets = [asset for asset in self.assets if asset.role == "target_reference"]
            if (
                len(targets) != 1
                or targets[0].id != self.reference_asset_id
                or (targets[0].normalized_sha256 != self.reference_sha256)
                or "selected_composite" in roles
            ):
                raise ValueError("目标图角色或摘要不一致")
        else:
            selected = [asset for asset in self.assets if asset.role == "selected_composite"]
            identifier = (
                self.composite_id if self.image_set_workflow_task == "result_review" else self.source_composite_id
            )
            if len(selected) != 1 or selected[0].id != identifier:
                raise ValueError("所选成图来源不一致")
            targets = [asset for asset in self.assets if asset.role == "target_reference"]
            if self.image_set_workflow_task == "result_review" and self.review_include_reference:
                if len(targets) != 1 or targets[0].id != self.reference_asset_id or (
                    targets[0].normalized_sha256 != self.reference_sha256
                ):
                    raise ValueError("检查对照图来源不一致")
            elif targets:
                raise ValueError("未选择检查对照图")
            if self.review_file_facts and self.review_file_facts.sha256 != selected[0].normalized_sha256:
                raise ValueError("检查文件事实与成图不一致")
            if self.image_set_workflow_task == "prompt_rewrite":
                if not all(
                    (
                        self.slot_draft_id,
                        self.draft_row_version,
                        self.draft_input_hash,
                        self.revision_draft_id,
                        self.revision_row_version,
                        self.revision_input_hash,
                    )
                ) or (self.composite_id is not None):
                    raise ValueError("改稿来源不完整")
            elif any(
                (
                    self.slot_draft_id,
                    self.draft_row_version,
                    self.draft_input_hash,
                    self.revision_draft_id,
                    self.source_composite_id,
                )
            ):
                raise ValueError("检查必须绑定准确成图版本")
        return self
