from __future__ import annotations

import pytest
from pydantic import ValidationError

from productflow_backend.domain.errors import BusinessValidationError
from productflow_backend.domain.image_set_plans import (
    PlanDocument,
    PlanEdits,
    PlanFieldReference,
    PlanSuggestions,
    active_plan_positions,
    apply_plan_edits,
    merge_plan_suggestions,
    planning_input_hash,
)
from productflow_backend.domain.image_sets import ImageSetDraft


def suggestions(draft: ImageSetDraft, text: str = "可见外观的拍摄建议") -> PlanSuggestions:
    section = {"text": text, "sources": [{"kind": "visible_image", "asset_ids": ["original"],
                                          "explanation": "来自商品正面原图", "info_fields": [], "plan_fields": []}],
               "unknowns": ["背部结构未知"]}
    return PlanSuggestions.model_validate({"language": draft.language, "items": [
        {**position, "purpose": section, "copy": section, "prompt": section}
        for position in active_plan_positions(draft)
    ]})


def merge(previous: PlanDocument, response: PlanSuggestions, draft: ImageSetDraft) -> PlanDocument:
    return merge_plan_suggestions(previous, response, draft, asset_ids={"original"}, input_info={}, info_provenance={})


def test_manual_clear_survives_replanning_while_other_fields_update():
    draft = ImageSetDraft()
    first = merge(PlanDocument(language="zh"), suggestions(draft), draft)
    original = first.model_dump()
    entry = first.items[0]
    edited = apply_plan_edits(first, PlanEdits.model_validate({"language": "zh", "items": [{
        "kind": entry.kind, "number": entry.number,
        "purpose": entry.purpose.text, "copy": "", "prompt": entry.prompt.text,
    }]}))
    replanned = merge(edited, suggestions(draft, "新的建议"), draft)
    assert replanned.items[0].copy_text.text == ""
    assert replanned.items[0].copy_text.user_locked is True
    assert replanned.items[0].copy_text.origin == "manual"
    assert replanned.items[0].copy_text.unknowns == ["背部结构未知"]
    assert replanned.items[0].purpose.text == "新的建议"
    assert replanned.items[0].prompt.text == "新的建议"
    assert first.model_dump() == original
    assert edited.items[0].purpose.text == entry.purpose.text


def test_complete_candidate_replaces_all_manual_fields_without_mutating_old_document():
    draft = ImageSetDraft()
    previous = apply_plan_edits(PlanDocument(language="zh"), PlanEdits.model_validate({"language": "zh", "items": [{
        "kind": "selling", "number": 1, "purpose": "旧人工用途", "copy": "旧人工文案", "prompt": "旧人工提示",
    }, {"kind": "detail", "number": 4, "purpose": "暂时不显示的旧稿", "copy": "旧稿", "prompt": "旧提示"}]}))
    before = previous.model_dump()
    draft.groups.detail = False
    result = merge_plan_suggestions(previous, suggestions(draft, "完整新建议"), draft, asset_ids={"original"},
                                    input_info={}, info_provenance={}, preserve_manual=False)
    assert len(result.items) == 6 and "detail-4" not in result.by_key()
    assert result.items[0].purpose.text == result.items[0].copy_text.text == result.items[0].prompt.text == "完整新建议"
    assert not result.items[0].copy_text.user_locked and result.items[0].copy_text.origin == "ai"
    assert previous.model_dump() == before


def test_explicit_field_release_allows_next_ai_update_and_retains_manual_provenance_until_then():
    draft = ImageSetDraft()
    previous = apply_plan_edits(PlanDocument(language="zh"), PlanEdits.model_validate({"language": "zh", "items": [{
        "kind": "selling", "number": 1, "purpose": "人工用途", "copy": "人工文案", "prompt": "人工提示词",
    }]}))
    released = apply_plan_edits(previous, PlanEdits.model_validate({"language": "zh", "items": [{
        "kind": "selling", "number": 1, "purpose": "人工用途", "copy": "人工文案", "prompt": "人工提示词",
        "release_fields": ["copy"],
    }]}))
    assert released.items[0].copy_text.origin == "manual"
    assert released.items[0].copy_text.user_locked is False
    result = merge(released, suggestions(draft), draft)
    assert result.items[0].purpose.text == "人工用途"
    assert result.items[0].prompt.text == "人工提示词"
    assert result.items[0].copy_text.origin == "ai"
    assert previous.items[0].copy_text.user_locked is True


def test_disabled_and_reduced_positions_keep_manual_fields_and_stable_order():
    draft = ImageSetDraft()
    previous = apply_plan_edits(PlanDocument(language="zh"), PlanEdits.model_validate({"language": "zh", "items": [{
        "kind": "detail", "number": 4, "purpose": "保留的用途", "copy": "保留的文案", "prompt": "保留的提示词",
    }]}))
    draft.groups.detail = False
    reduced = merge(previous, suggestions(draft), draft)
    assert reduced.by_key()["detail-4"].copy_text.text == "保留的文案"
    draft.groups.detail = True
    restored = merge(reduced, suggestions(draft, "重做未改字段"), draft)
    assert len(restored.items) == 10
    assert restored.items[-1].key == "detail-4"
    assert restored.items[-1].copy_text.text == "保留的文案"


@pytest.mark.parametrize("change", [
    "missing", "extra", "size", "language", "foreign_source", "empty_visible", "launder", "empty_prompt",
])
def test_provider_result_must_match_accepted_positions_language_dimensions_and_sources(change: str):
    draft = ImageSetDraft()
    response = suggestions(draft)
    if change == "missing":
        response.items.pop()
    elif change == "extra":
        response.items[0].number = 10
    elif change == "size":
        response.items[0].width = 1024
    elif change == "language":
        response.language = "ms"
    elif change == "foreign_source":
        response.items[0].copy_text.sources[0].asset_ids = ["another-root"]
    elif change == "empty_visible":
        response.items[0].copy_text.sources[0].asset_ids = []
    elif change == "launder":
        response.items[0].copy_text.sources[0].kind = "user_input"
    else:
        response.items[0].prompt.text = " "
    with pytest.raises(BusinessValidationError):
        merge(PlanDocument(language="zh"), response, draft)


def test_input_hash_tracks_actual_inputs_instead_of_ui_preferences_or_temporary_language_switch():
    draft = ImageSetDraft()
    assets = [{"id": "original", "normalized_sha256": "a", "position": 0}]
    original = planning_input_hash(draft, assets, {})
    draft.sizes.main.locked = False
    draft.sizes.main.ratio = "custom"
    assert planning_input_hash(draft, assets, {}) == original
    draft.language = "ms"
    assert planning_input_hash(draft, assets, {}) != original
    draft.language = "zh"
    assert planning_input_hash(draft, assets, {}) == original
    draft.info.name = "新的商品信息"
    assert planning_input_hash(draft, assets, {}) != original


def test_duplicate_positions_and_boolean_numbers_cannot_be_saved():
    item = {"kind": "selling", "number": 1, "purpose": "", "copy": "", "prompt": ""}
    with pytest.raises((BusinessValidationError, ValidationError)):
        PlanEdits.model_validate({"language": "zh", "items": [item, item]})
    with pytest.raises(ValidationError):
        PlanEdits.model_validate({"language": "zh", "items": [{**item, "number": True}]})
    with pytest.raises(BusinessValidationError):
        apply_plan_edits(PlanDocument(language="zh"), PlanEdits(language="fil", items=[]))


def test_manual_sources_reference_specific_fields_without_laundering_other_ai_content():
    draft = ImageSetDraft()
    response = suggestions(draft)
    source = response.items[0].copy_text.sources[0]
    source.kind, source.asset_ids, source.info_fields = "user_input", [], ["craft"]
    arguments = {"asset_ids": {"original"}, "input_info": {"name": "人工商品名称", "craft": "旧 AI 工艺建议"},
                 "info_provenance": {"craft": {"origin": "previous_analysis", "previous_sources": []}}}
    with pytest.raises(BusinessValidationError):
        merge_plan_suggestions(PlanDocument(language="zh"), response, draft, **arguments)
    source.info_fields = ["name"]
    assert merge_plan_suggestions(PlanDocument(language="zh"), response, draft, **arguments).items[0].copy_text.text


@pytest.mark.parametrize("variant", ["self_empty", "nonempty", "other_field", "other_position", "released_empty"])
def test_manual_empty_source_is_only_valid_for_preserving_that_same_locked_empty_field(variant):
    draft = ImageSetDraft()
    previous = apply_plan_edits(PlanDocument(language="zh"), PlanEdits.model_validate({"language": "zh", "items": [{
        "kind": "selling", "number": 1, "purpose": "人工用途", "copy": "稍后清空", "prompt": "",
    }]}))
    previous = apply_plan_edits(previous, PlanEdits.model_validate({"language": "zh", "items": [{
        "kind": "selling", "number": 1, "purpose": "人工用途", "copy": "", "prompt": "",
        "release_fields": ["copy"] if variant == "released_empty" else [],
    }]}))
    response = suggestions(draft)
    section = (response.items[1].copy_text if variant == "other_position" else
               response.items[0].purpose if variant == "other_field" else response.items[0].copy_text)
    section.text = "未经证实的性能" if variant == "nonempty" else ""
    source = section.sources[0]
    source.kind, source.asset_ids = "user_input", []
    source.plan_fields = [PlanFieldReference(kind="selling", number=1, field="copy")]
    if variant == "self_empty":
        result = merge(previous, response, draft)
        assert result.items[0].copy_text.text == "" and result.items[0].copy_text.user_locked
        assert result.items[0].prompt.text == response.items[0].prompt.text
    else:
        with pytest.raises(BusinessValidationError):
            merge(previous, response, draft)
