"""Strict persisted workflow snapshots; model output cannot introduce unknown inputs."""

from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

import pytest
from pydantic import ValidationError

from productflow_backend.domain.image_set_workflows import ResultReviewDocument, WorkflowContextSnapshot


def snapshot():
    return dict(
        language="zh",
        source_draft_revision=1,
        source_root_version=1,
        platform="Shopee",
        market="MY",
        product_assets=[{"asset_id": str(uuid4()), "sha256": "a" * 64}],
        product_info_text="原图可见商品",
        items=[dict(item_id=str(uuid4()), kind="selling", number=1, width=800, height=800)],
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("language", "en"),
        ("source_root_version", 0),
        ("source_draft_revision", True),
        ("product_assets", []),
        ("items", []),
        ("workflow_mode", "planned"),
        ("untrusted", "extra"),
    ],
)
def test_context_rejects_incomplete_or_ambiguous_contract(field, value):
    with pytest.raises(ValidationError):
        WorkflowContextSnapshot.model_validate({**snapshot(), field: value})


def test_context_keeps_evidence_separate_and_rejects_duplicate_slots():
    data = snapshot()
    assert WorkflowContextSnapshot.model_validate(data).model_dump(mode="json")["items"] == data["items"]
    duplicate = deepcopy(data)
    duplicate["items"].append({**data["items"][0], "item_id": str(uuid4())})
    with pytest.raises(ValidationError, match="槽位不能重复"):
        WorkflowContextSnapshot.model_validate(duplicate)
    with pytest.raises(ValidationError):
        WorkflowContextSnapshot.model_validate({**data, "reference_assets": data["product_assets"]})
    with pytest.raises(ValidationError, match="商品图片不能重复"):
        WorkflowContextSnapshot.model_validate({**data, "product_assets": data["product_assets"] * 2})


def test_review_cannot_turn_unknown_into_pass_or_change_composite_identity():
    composite = str(uuid4())
    report = {
        "composite_id": composite,
        "items": [
            {
                "category": "structure",
                "status": "unverifiable",
                "evidence": "未提供内部视角",
                "suggestion": "补充原始证据",
            }
        ],
    }
    assert ResultReviewDocument.model_validate(report).model_dump(mode="json") == report
    for changes in ({"composite_id": "latest"}, {"items": []}, {"overall_passed": True}):
        with pytest.raises(ValidationError):
            ResultReviewDocument.model_validate({**report, **changes})
