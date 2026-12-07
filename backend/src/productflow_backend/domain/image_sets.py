"""Independent image-set drafts and analysis contracts; never formal ten-slot batches."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from productflow_backend.domain.errors import BusinessValidationError

INFO_FIELDS = ("name", "audience", "sellingPoints", "profile", "craft", "experience", "styling")
INFO_TITLES = (
    "产品名称", "目标受众", "核心营销卖点提炼", "服装基础档案",
    "工艺细节精解", "功能性与穿着体验", "场景适配与穿搭方案",
)


def legacy_info_text(info: dict) -> str:
    """Read old drafts/results without mutating them or parsing new free-form text."""
    blocks = []
    for key, title in zip(INFO_FIELDS, INFO_TITLES, strict=True):
        value = info.get(key, "")
        text = value.get("text", "") if isinstance(value, dict) else value
        if text.strip():
            blocks.append(f"[{title}]\n{text}")
    return "\n\n".join(blocks)


def analysis_text(result: dict) -> str:
    return result["product_info_text"] if "product_info_text" in result else legacy_info_text(result)


IMAGE_KINDS = ("selling", "scene", "white", "detail")
ImageKind = Literal["selling", "scene", "white", "detail"]
ImageSetLanguage = Literal["zh", "ms", "id", "fil"]


def text_task_kind(snapshot: dict) -> Literal["analysis", "planning"]:
    kind = snapshot.get("text_task", "analysis")  # Accepted phase-one snapshots did not carry a discriminator.
    if kind not in {"analysis", "planning"}:
        raise BusinessValidationError("不支持的套图文本任务类型")
    return kind


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProductInfo(Contract):
    name: str = ""
    audience: str = ""
    sellingPoints: str = ""
    profile: str = ""
    craft: str = ""
    experience: str = ""
    styling: str = ""


class ImageTypeCount(Contract):
    enabled: StrictBool = True
    count: StrictInt = Field(ge=1, le=10)


class ImageTypes(Contract):
    selling: ImageTypeCount = Field(default_factory=lambda: ImageTypeCount(count=3))
    scene: ImageTypeCount = Field(default_factory=lambda: ImageTypeCount(count=2))
    white: ImageTypeCount = Field(default_factory=lambda: ImageTypeCount(count=1))
    detail: ImageTypeCount = Field(default_factory=lambda: ImageTypeCount(count=4))


class ImageGroups(Contract):
    main: StrictBool = True
    detail: StrictBool = True


class ImageSetSize(Contract):
    width: StrictInt = Field(default=2048, ge=512, le=8192, multiple_of=16)
    height: StrictInt = Field(default=2048, ge=512, le=8192, multiple_of=16)
    ratio: Literal["1:1", "2:3", "3:4", "3:2", "custom"] = "1:1"
    locked: StrictBool = True


class ImageSetSizes(Contract):
    main: ImageSetSize = Field(default_factory=ImageSetSize)
    detail: ImageSetSize = Field(default_factory=ImageSetSize)


class ImageSetDraft(Contract):
    platform: Literal["TikTok Shop", "Shopee", "Lazada"] = "TikTok Shop"
    market: Literal["ID", "MY", "PH"] = "ID"
    language: ImageSetLanguage = "zh"
    # Accepted only for legacy reads/requests; new persisted drafts use free text.
    info: ProductInfo = Field(default_factory=ProductInfo, exclude=True)
    product_info_text: str = ""
    user_supplementary_input: str = ""
    groups: ImageGroups = Field(default_factory=ImageGroups)
    types: ImageTypes = Field(default_factory=ImageTypes)
    sizes: ImageSetSizes = Field(default_factory=ImageSetSizes)

    @model_validator(mode="after")
    def bounded_count(self) -> ImageSetDraft:
        if "product_info_text" not in self.model_fields_set:
            object.__setattr__(self, "product_info_text", legacy_info_text(self.info.model_dump()))
        total = sum(
            value.count
            for kind in IMAGE_KINDS
            if (value := getattr(self.types, kind)).enabled
            and getattr(self.groups, "detail" if kind == "detail" else "main")
        )
        if total > 10:
            raise ValueError("套图有效图片数量不能超过 10 张")
        return self

    def validate_limits(self, *, info_max_length: int, max_dimension: int) -> None:
        if len(self.product_info_text) > info_max_length:
            raise BusinessValidationError(f"商品信息最多 {info_max_length} 个字符")
        if len(self.user_supplementary_input) > info_max_length:
            raise BusinessValidationError(f"商品补充最多 {info_max_length} 个字符")
        if any(max(size.width, size.height) > max_dimension for size in (self.sizes.main, self.sizes.detail)):
            raise BusinessValidationError(f"套图宽高不能超过 {max_dimension} 像素")


class AnalysisSource(Contract):
    kind: Literal["user_input", "visible_image", "ai_suggestion", "unknown"]
    asset_ids: list[str] = Field(max_length=6)
    explanation: str = Field(max_length=2048)


class AnalysisSection(Contract):
    text: str = Field(max_length=16000)
    sources: list[AnalysisSource] = Field(min_length=1, max_length=16)
    unknowns: list[Annotated[str, Field(max_length=2048)]] = Field(max_length=16)


class ProductAnalysis(Contract):
    name: AnalysisSection
    audience: AnalysisSection
    sellingPoints: AnalysisSection
    profile: AnalysisSection
    craft: AnalysisSection
    experience: AnalysisSection
    styling: AnalysisSection

    def product_info(self) -> ProductInfo:
        return ProductInfo(**{key: getattr(self, key).text for key in INFO_FIELDS})

    def validate_sources(self, asset_ids: set[str], *, input_info: dict[str, str], provenance: dict,
                         downgrade_unbacked_user_input: bool = False) -> None:
        for key in INFO_FIELDS:
            section = getattr(self, key)
            if not section.sources:
                raise BusinessValidationError("分析结果缺少来源说明")
            for source in section.sources:
                if not set(source.asset_ids).issubset(asset_ids):
                    raise BusinessValidationError("分析结果引用了本次输入之外的图片")
                if source.kind == "visible_image" and not source.asset_ids:
                    raise BusinessValidationError("图片可见信息必须标明依据图片")
                origin = provenance.get(key, {})
                if source.kind == "user_input" and (
                    not input_info[key]
                    or origin.get("origin") == "previous_analysis"
                    and not any(item["kind"] == "user_input" for item in origin.get("previous_sources", []))
                ):
                    if not downgrade_unbacked_user_input:
                        raise BusinessValidationError("分析不能将未修改的 AI 建议或空输入标为用户提供的信息")
                    # Preserve usable suggestions without elevating system context or AI content to human evidence.
                    # The original provider response remains immutable in its accounted artifact.
                    source.kind = "ai_suggestion"
                    source.explanation = "此内容没有对应字段的人工输入依据，已按 AI 建议保留，不代表用户提供或核实。"


class TextProductAnalysis(Contract):
    product_info_text: str = Field(min_length=1)
    user_supplementary_input: str = ""
