"""Versioned visual observations, separate from deterministic file inspection."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import Field, StrictInt, model_validator

from productflow_backend.domain.image_set_workflows import Sha256, SummaryText, WorkflowContract

REVIEW_RULES_VERSION = "slot_text_result_review_v2"
REVIEW_CATEGORIES = ("product_consistency", "structure", "anatomy_clothing", "text", "layout", "specification")


class VisualReviewItem(WorkflowContract):
    category: Literal["product_consistency", "structure", "anatomy_clothing", "text", "layout", "specification"]
    status: Literal["pass", "issue", "unverifiable"]
    location: SummaryText
    evidence: SummaryText
    suggestion: str = Field(max_length=2000)


class VisualReviewDocument(WorkflowContract):
    schema_version: Literal[2]
    composite_id: UUID
    items: list[VisualReviewItem] = Field(min_length=6, max_length=30)

    @model_validator(mode="after")
    def complete_categories(self) -> VisualReviewDocument:
        if {item.category for item in self.items} != set(REVIEW_CATEGORIES):
            raise ValueError("review_categories_incomplete")
        return self


class ReviewFileFacts(WorkflowContract):
    sha256: Sha256
    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)
    format: Literal["PNG", "JPEG", "WEBP"]
    byte_size: StrictInt = Field(gt=0)
    expected_width: StrictInt = Field(gt=0)
    expected_height: StrictInt = Field(gt=0)
    expected_format: Literal["PNG", "JPEG", "WEBP"] | None
    dimensions_match: bool
    format_match: bool | None


class ResultReviewReport(VisualReviewDocument):
    file_facts: ReviewFileFacts


REVIEW_INSTRUCTIONS = (
    "检查 selected_composite 的真实图像；商品事实只以 product_original/product_angle 和明确用户资料为依据。"
    "target_reference 如存在，仅是设计对照，不能据此宣称当前商品具备未证实结构或性能。"
    "visual_prompt/copy 是该成图操作接受的方案与准确文案，不能用后来编辑的草稿替代。"
    "逐项检查 product_consistency（商品外观一致性）、structure（关键结构）、anatomy_clothing（人物及穿着）、"
    "text（准确文案、错字漏字、可读性）、layout（构图、遮挡、边距）、specification（视觉比例及规格呈现）。"
    "每类至少一项，status 只用 pass/issue/unverifiable。每项填写具体可见 location、简短 evidence 和 suggestion。"
    "位置用自然语言描述；看不清、未展示或缺少依据用 unverifiable，明确说明缺什么，不得猜测或默认为通过。"
    "不适用的人体/服装项标为 unverifiable 并说明不适用。不要将不可见内侧、背面或性能推断为一致。"
    "copy 为空时检查是否出现多余宣传文字。不得自动改写文案或直接生成修复图。"
    "实际文件像素/格式/字节已由程序独立核验，不能凭视觉估计像素或宣称覆盖程序的结果。"
    "检查报告所有说明使用中文，引用原图文案保持原语言；不输出质量总分、合格保证或内部推理。"
    "schema_version=2，composite_id 必须与输入完全一致。"
)
