"""Flexible image-set plans and field-level manual preservation; no formal batch semantics."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, Any, Literal

from pydantic import (
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StrictBool,
    StrictInt,
    model_serializer,
    model_validator,
)

from productflow_backend.domain.errors import BusinessValidationError
from productflow_backend.domain.image_set_layouts import OverlayLayout
from productflow_backend.domain.image_sets import (
    IMAGE_KINDS,
    AnalysisSection,
    AnalysisSource,
    Contract,
    ImageKind,
    ImageSetDraft,
    ImageSetLanguage,
)
from productflow_backend.domain.model_execution import canonical_hash

PLAN_FIELDS = ("purpose", "copy", "prompt")
PlanFieldName = Literal["purpose", "copy", "prompt"]
InfoFieldName = Literal["name", "audience", "sellingPoints", "profile", "craft", "experience", "styling"]
PlanText = Annotated[str, Field(max_length=16000)]


class PlanPosition(Contract):
    model_config = ConfigDict(extra="forbid", serialize_by_alias=True)
    kind: ImageKind
    number: StrictInt = Field(ge=1, le=10)

    @property
    def key(self) -> str:
        return f"{self.kind}-{self.number}"


class PlanFieldReference(PlanPosition):
    field: PlanFieldName


class PlanSource(AnalysisSource):
    info_fields: list[InfoFieldName] = Field(max_length=7)
    plan_fields: list[PlanFieldReference] = Field(max_length=30)


class PlanSection(AnalysisSection):
    sources: list[PlanSource] = Field(min_length=1, max_length=16)


class PlanField(Contract):
    text: PlanText = ""
    user_locked: StrictBool = False
    origin: Literal["empty", "manual", "ai"] = "empty"
    sources: list[PlanSource] = Field(default_factory=list, max_length=16)
    unknowns: list[Annotated[str, Field(max_length=2048)]] = Field(default_factory=list, max_length=16)


class PlanEntry(PlanPosition):
    purpose: PlanField = Field(default_factory=PlanField)
    copy_text: PlanField = Field(default_factory=PlanField, alias="copy")
    prompt: PlanField = Field(default_factory=PlanField)
    layout: OverlayLayout | None = None
    layout_origin: Literal["empty", "manual", "ai"] = "empty"


def unique_positions(items: Sequence[PlanPosition]) -> None:
    if len({item.key for item in items}) != len(items):
        raise BusinessValidationError("策划条目的类型和序号不能重复")


class PlanDocument(Contract):
    language: ImageSetLanguage
    render_mode: Literal["local_overlay", "native"] = "local_overlay"
    style_brief: str = Field(default="", max_length=4000)
    native_prompt_version: Literal[1, 2] = 1
    # Disabled kinds/counts remain available for restoration, up to four kinds of ten.
    items: list[PlanEntry] = Field(default_factory=list, max_length=40)

    @model_serializer(mode="wrap")
    def preserve_legacy_version_presence(self, handler: SerializerFunctionWrapHandler):
        value = handler(self)
        if "native_prompt_version" not in self.model_fields_set:
            value.pop("native_prompt_version", None)
        return value

    @model_validator(mode="after")
    def unique_items(self) -> PlanDocument:
        unique_positions(self.items)
        return self

    def by_key(self) -> dict[str, PlanEntry]:
        return {item.key: item for item in self.items}


class PlanEditEntry(PlanPosition):
    purpose: PlanText
    copy_text: PlanText = Field(alias="copy")
    prompt: PlanText
    layout: OverlayLayout | None = None
    release_fields: list[PlanFieldName] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def unique_releases(self) -> PlanEditEntry:
        if len(set(self.release_fields)) != len(self.release_fields):
            raise BusinessValidationError("交回 AI 的字段不能重复")
        return self


class PlanEdits(Contract):
    language: ImageSetLanguage
    items: list[PlanEditEntry] = Field(max_length=40)

    @model_validator(mode="after")
    def unique_items(self) -> PlanEdits:
        unique_positions(self.items)
        return self


class PlanSuggestion(PlanPosition):
    width: StrictInt = Field(ge=512, le=8192, multiple_of=16)
    height: StrictInt = Field(ge=512, le=8192, multiple_of=16)
    purpose: PlanSection
    copy_text: PlanSection = Field(alias="copy")
    prompt: PlanSection
    layout: OverlayLayout | None = None


class PlanSuggestions(Contract):
    language: ImageSetLanguage
    items: list[PlanSuggestion] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def unique_items(self) -> PlanSuggestions:
        unique_positions(self.items)
        return self


class OverlayPlanSuggestion(PlanSuggestion):
    layout: OverlayLayout

    @model_validator(mode="after")
    def layout_fits_canvas(self) -> OverlayPlanSuggestion:
        self.layout.validate_canvas({"width": self.width, "height": self.height})
        return self


class OverlayPlanSuggestions(PlanSuggestions):
    items: list[OverlayPlanSuggestion] = Field(min_length=1, max_length=10)


class NativePlanSuggestion(PlanSuggestion):
    layout: None = None


class NativePlanSuggestions(PlanSuggestions):
    style_brief: str = Field(min_length=1, max_length=4000)
    items: list[NativePlanSuggestion] = Field(min_length=1, max_length=10)


def active_plan_positions(draft: ImageSetDraft) -> list[dict[str, Any]]:
    positions = []
    for kind in IMAGE_KINDS:
        group = "detail" if kind == "detail" else "main"
        selected = getattr(draft.types, kind)
        if not getattr(draft.groups, group) or not selected.enabled:
            continue
        size = getattr(draft.sizes, group)
        positions.extend(
            {"kind": kind, "number": index + 1, "width": size.width, "height": size.height}
            for index in range(selected.count)
        )
    return positions


def planning_input_hash(draft: ImageSetDraft, assets: list[dict], info_provenance: dict) -> str:
    """UI ratio/lock preferences and a temporary language round-trip do not stale unchanged inputs."""
    return canonical_hash({
        "platform": draft.platform,
        "language": draft.language,
        "info": draft.info.model_dump(),
        "info_provenance": info_provenance,
        "assets": assets,
        "positions": active_plan_positions(draft),
        # Old drafts implicitly used the default market; retain their accepted hash.
        **({"market": draft.market} if draft.market != "ID" else {}),
    })


def ordered_plan(language: ImageSetLanguage, items: dict[str, PlanEntry], **metadata) -> PlanDocument:
    return PlanDocument(language=language, **metadata, items=sorted(
        items.values(), key=lambda item: (IMAGE_KINDS.index(item.kind), item.number),
    ))


def field_attribute(name: str) -> str:
    return "copy_text" if name == "copy" else name


def apply_plan_edits(previous: PlanDocument, edits: PlanEdits, *, protect_manual: bool = True) -> PlanDocument:
    if previous.language != edits.language:
        raise BusinessValidationError("不能将另一语言的方案保存到当前语言")
    items = {key: value.model_copy(deep=True) for key, value in previous.by_key().items()}
    for edit in edits.items:
        entry = items.setdefault(edit.key, PlanEntry(kind=edit.kind, number=edit.number))
        if "layout" in edit.model_fields_set and edit.layout != entry.layout:
            entry.layout = edit.layout.model_copy(deep=True) if edit.layout else None
            entry.layout_origin = "manual" if edit.layout else "empty"
        for name in PLAN_FIELDS:
            attribute = field_attribute(name)
            old = getattr(entry, attribute)
            value = getattr(edit, attribute)
            if value != old.text:
                # Empty text is still a manual edit. Retain known unknowns; editing confirms no new facts.
                setattr(entry, attribute, PlanField(
                    text=value,
                    user_locked=protect_manual and name not in edit.release_fields,
                    origin="manual",
                    sources=[PlanSource(
                        kind="user_input", asset_ids=[], explanation="用户编辑的方案内容，未自动核实商品事实。",
                        info_fields=[],
                        plan_fields=[PlanFieldReference(kind=edit.kind, number=edit.number, field=name)],
                    )],
                    unknowns=list(old.unknowns),
                ))
            elif name in edit.release_fields:
                old.user_locked = False
    if not protect_manual:
        for entry in items.values():
            for name in PLAN_FIELDS:
                getattr(entry, field_attribute(name)).user_locked = False
    metadata = {"native_prompt_version": previous.native_prompt_version} if (
        "native_prompt_version" in previous.model_fields_set
    ) else {}
    return ordered_plan(previous.language, items, render_mode=previous.render_mode, style_brief=previous.style_brief,
                        **metadata)


def merge_plan_suggestions(
    previous: PlanDocument,
    suggestions: PlanSuggestions,
    draft: ImageSetDraft,
    *,
    asset_ids: set[str],
    input_info: dict[str, str],
    info_provenance: dict,
    preserve_manual: bool = True,
) -> PlanDocument:
    if previous.language != draft.language or suggestions.language != draft.language:
        raise BusinessValidationError("策划结果与本次文案语言不一致")
    positions = active_plan_positions(draft)
    expected = {f"{item['kind']}-{item['number']}": item for item in positions}
    if not expected or {item.key for item in suggestions.items} != set(expected):
        raise BusinessValidationError("策划结果的类型、序号和数量必须与已确认输入一致")
    saved = previous.by_key()
    manual_info_fields = {
        name for name, value in input_info.items() if value and (
            (origin := info_provenance.get(name, {})).get("origin") != "previous_analysis"
            or any(item["kind"] == "user_input" for item in origin.get("previous_sources", []))
        )
    }
    items = {key: value.model_copy(deep=True) for key, value in saved.items()} if preserve_manual else {}
    for suggestion in suggestions.items:
        position = expected[suggestion.key]
        if (suggestion.width, suggestion.height) != (position["width"], position["height"]):
            raise BusinessValidationError("策划结果尺寸与本次输入不一致")
        entry = items.setdefault(suggestion.key, PlanEntry(kind=suggestion.kind, number=suggestion.number))
        if suggestion.layout is not None:
            suggestion.layout.validate_canvas(position)
            entry.layout = suggestion.layout.model_copy(deep=True)
            entry.layout_origin = "ai"
        for name in PLAN_FIELDS:
            attribute = field_attribute(name)
            section = getattr(suggestion, attribute)
            previous_field = getattr(entry, attribute)
            for source in section.sources:
                if not set(source.asset_ids).issubset(asset_ids):
                    raise BusinessValidationError("策划结果引用了本次输入之外的图片")
                if source.kind == "visible_image" and not source.asset_ids:
                    raise BusinessValidationError("策划中的图片依据必须标明输入图片")
                if source.kind == "user_input":
                    if not source.info_fields and not source.plan_fields:
                        raise BusinessValidationError("策划中的人工信息必须标明具体商品信息或方案字段")
                    if not set(source.info_fields).issubset(manual_info_fields):
                        raise BusinessValidationError("策划不能将空输入或未修改的 AI 建议标为人工信息")
                    for reference in source.plan_fields:
                        prior = saved.get(reference.key)
                        value = getattr(prior, field_attribute(reference.field)) if prior else None
                        # A cleared manual field can describe its own empty decision;
                        # it must never become evidence for nonempty content or another field.
                        preserved_empty = (
                            value is not None and (value.user_locked or not preserve_manual)
                            and value.text == section.text == ""
                            and reference.key == suggestion.key and reference.field == name
                        )
                        if value is None or value.origin != "manual" or (not value.text and not preserved_empty):
                            raise BusinessValidationError("策划引用的人工方案字段不存在或并非人工内容")
            if not preserve_manual or not previous_field.user_locked:
                if name != "copy" and not section.text.strip():
                    raise BusinessValidationError("策划用途和提示词不能为空")
                setattr(entry, attribute, PlanField(**section.model_dump(), origin="ai", user_locked=False))
    return ordered_plan(draft.language, items,
                        render_mode="native" if isinstance(suggestions, NativePlanSuggestions) else "local_overlay",
                        style_brief=suggestions.style_brief if isinstance(suggestions, NativePlanSuggestions) else "")
