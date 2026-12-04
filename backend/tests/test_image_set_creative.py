from __future__ import annotations

import pytest
from test_image_set_analysis import client as client
from test_image_set_analysis import count_calls, ready
from test_image_set_planning import complete, current, plan, update

from productflow_backend.application.image_sets.generation_slots import compiled_slot_prompt
from productflow_backend.domain.errors import BusinessValidationError
from productflow_backend.domain.image_set_native import native_prompt
from productflow_backend.domain.image_set_plans import PlanDocument, active_plan_positions, planning_input_hash
from productflow_backend.domain.image_sets import INFO_FIELDS, ImageSetDraft, ProductAnalysis
from productflow_backend.domain.model_execution import canonical_hash


def test_market_is_independent_of_copy_language_and_invalidates_only_changed_inputs(client):
    root = ready(client)
    complete(client, root)
    root = current(client, root)
    original_hash = plan(client, root)["current_input_hash"]
    root = update(client, root, market="MY")
    assert root["draft"]["market"] == "MY" and root["draft"]["language"] == "zh"
    assert plan(client, root)["stale"]
    assert plan(client, root)["current_input_hash"] != original_hash
    root = update(client, root, market="ID")
    assert not plan(client, root)["stale"]
    assert plan(client, root)["current_input_hash"] == original_hash
    assert count_calls() == 1  # Only the requested plan; saving metadata never dispatches.


def test_legacy_defaults_keep_planning_input_hash_and_native_compiler():
    old = ImageSetDraft.model_validate({"platform": "Shopee", "language": "fil"})
    assert old.market == "ID"
    assert planning_input_hash(old, [], {}) == canonical_hash({
        "platform": old.platform, "language": old.language, "info": old.info.model_dump(),
        "info_provenance": {}, "assets": [], "positions": active_plan_positions(old),
    })
    assert PlanDocument.model_validate({"language": "id", "render_mode": "native"}).native_prompt_version == 1
    inputs = {"render_mode": "native", "kind": "scene", "language": "id", "copy": "Nyaman",
              "user_prompt": "原有静物场景", "style_brief": "旧稿柔光"}
    legacy = compiled_slot_prompt(inputs)
    assert "不推测未见的背面" in legacy and "实际穿着并进行具体生活动作" not in legacy
    assert compiled_slot_prompt({**inputs, "native_prompt_version": 1}) == legacy
    creative = compiled_slot_prompt({**inputs, "native_prompt_version": 2})
    assert "实际穿着并进行具体生活动作" in creative and "不推测未见的背面" not in creative
    assert creative.endswith(legacy[legacy.index('{'):])  # Exact confirmed copy/direction stays unchanged.


def test_unknown_compiler_version_never_falls_back_to_different_instructions():
    with pytest.raises(BusinessValidationError, match="版本"):
        native_prompt(kind="selling", language="zh", copy="", prompt="", style_brief="", version=99)


def test_system_context_source_is_demoted_but_foreign_image_evidence_still_fails():
    result = ProductAnalysis.model_validate({key: {
        "text": "柔软贴合；模特自然伸展展示上身轮廓", "sources": [{"kind": "user_input", "asset_ids": [],
        "explanation": "根据平台和类目"}], "unknowns": [],
    } for key in INFO_FIELDS})
    info = dict.fromkeys(INFO_FIELDS, "")
    with pytest.raises(BusinessValidationError, match="空输入"):
        result.validate_sources(set(), input_info=info, provenance={})
    result.validate_sources(set(), input_info=info, provenance={}, downgrade_unbacked_user_input=True)
    assert all(getattr(result, key).sources[0].kind == "ai_suggestion" for key in INFO_FIELDS)
    result.name.sources[0].kind = "visible_image"
    result.name.sources[0].asset_ids = ["foreign-image"]
    with pytest.raises(BusinessValidationError, match="之外的图片"):
        result.validate_sources(set(), input_info=info, provenance={}, downgrade_unbacked_user_input=True)
