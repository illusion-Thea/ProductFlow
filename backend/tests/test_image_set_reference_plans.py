from __future__ import annotations

import json

import pytest
from sqlalchemy import select
from test_image_set_analysis import count_calls, run_local, run_model
from test_image_set_workflow_execution import act, history, operation, setup, submit
from test_image_set_workflow_execution import client as client
from test_image_set_workflow_execution import execution_client as execution_client
from test_image_set_workflow_persistence import patch, ref, wh
from test_image_sets import png

from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation, ModelCall
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.storage import LocalStorage
from productflow_backend.infrastructure.text.image_set_analysis import ImageSetAnalysisTransport
from productflow_backend.infrastructure.text.image_set_reference import reference_instructions


def plan_action(client, url, draft, version_id, action="prompt-selection", headers=None, acknowledge=False):
    return client.post(
        url.removesuffix("/draft") + "/" + action,
        headers=headers or wh(client),
        json={
            "expected_draft_id": draft["id"],
            "expected_row_version": draft["row_version"],
            "expected_input_sha256": draft["input_sha256"],
            "prompt_version_id": version_id,
            "acknowledge_warnings": acknowledge,
        },
    )


def analyzed(client):
    root, ctx, url, draft = setup(client)
    identifier = submit(client, url, draft).json()["operation_id"]
    run_model(identifier)
    run_local(identifier)
    return root, ctx, url, draft, history(client, url)[0]


def test_explicit_candidate_selection_and_exact_confirmation_keep_provenance_without_calls(client, monkeypatch):
    root, _, url, draft, candidate = analyzed(client)
    assert candidate["applicable"] and candidate["document"]["product_anchors"]
    assert client.get(url).json() == draft
    assert plan_action(client, url, draft, candidate["id"], "plan-confirmations").status_code == 409
    selected = plan_action(client, url, draft, candidate["id"])
    assert selected.status_code == 200, selected.text
    saved = selected.json()
    assert saved["selected_prompt_version_id"] != candidate["id"] and saved["confirmed_prompt_version_id"] is None
    derived = history(client, url)[0]
    assert derived["source"] == "manual" and derived["source_prompt_version_id"] == candidate["id"]
    assert derived["operation_id"] is derived["attempt_id"] is None
    assert candidate["operation_id"] and candidate["attempt_id"]
    assert plan_action(client, url, draft, candidate["id"]).status_code == 409
    key = wh(client)
    confirmed = plan_action(client, url, saved, derived["id"], "plan-confirmations", key)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["confirmed_prompt_version_id"] == derived["id"]
    monkeypatch.setattr(get_settings(), "image_set_reference_workflow_enabled", False)
    assert plan_action(client, url, saved, derived["id"], "plan-confirmations", key).json() == confirmed.json()
    assert count_calls() == 1
    with get_session_factory()() as session:
        assert all(call.modality == "text" for call in session.scalars(select(ModelCall)))
        assert (
            session.get(ExecutionOperation, candidate["operation_id"]).input_snapshot_json["rules_version"]
            == "reference_rebuild_v1"
        )


def test_manual_empty_copy_confirm_and_reference_change_invalidate_only_current_version(client):
    root, _, url, draft, candidate = analyzed(client)
    selected = plan_action(client, url, draft, candidate["id"]).json()
    manual = patch(client, url, selected, copy="", visual_prompt="商品居中完整展示，无宣传文字。").json()
    version = history(client, url)[0]
    assert version["source_prompt_version_id"] == selected["selected_prompt_version_id"]
    result = plan_action(client, url, manual, version["id"], "plan-confirmations")
    assert result.status_code == 200, result.text
    assert result.json()["copy"] == ""
    reference = ref(client, root, png(41, 52)).json()
    changed = patch(client, url, result.json(), reference_asset_id=reference["id"]).json()
    assert changed["confirmed_prompt_version_id"] is changed["selected_prompt_version_id"] is None
    assert plan_action(client, url, changed, version["id"], "plan-confirmations").status_code == 409
    assert len(history(client, url)) == 3 and count_calls() == 1


def test_reference_only_change_can_save_unchanged_text_once_and_confirm(client):
    root, _, url, draft = setup(client)
    saved = patch(client, url, draft, copy="", visual_prompt="商品居中完整展示，无宣传文字。").json()
    original = history(client, url)[0]
    confirmed = plan_action(client, url, saved, original["id"], "plan-confirmations").json()
    reference = ref(client, root, png(48, 64)).json()
    changed = patch(client, url, confirmed, reference_asset_id=reference["id"]).json()
    assert changed["selected_prompt_version_id"] is changed["confirmed_prompt_version_id"] is None
    saved = patch(client, url, changed, copy=changed["copy"], visual_prompt=changed["visual_prompt"]).json()
    assert saved["selected_prompt_version_id"] and saved["selected_prompt_version_id"] != original["id"]
    assert saved["row_version"] == changed["row_version"] + 1
    assert len(history(client, url)) == 2
    assert patch(client, url, saved, copy=saved["copy"], visual_prompt=saved["visual_prompt"]).json() == saved
    confirmed = plan_action(client, url, saved, saved["selected_prompt_version_id"], "plan-confirmations").json()
    assert confirmed["confirmed_prompt_version_id"] == saved["selected_prompt_version_id"]
    assert patch(client, url, confirmed, copy=confirmed["copy"],
                 visual_prompt=confirmed["visual_prompt"]).json() == confirmed
    assert len(history(client, url)) == 2 and history(client, url)[1] == original
    assert count_calls() == 0


@pytest.mark.parametrize("cancel", [False, True])
def test_stale_or_cancelled_candidate_is_history_only(client, cancel):
    root, _, url, draft = setup(client)
    identifier = submit(client, url, draft).json()["operation_id"]
    run_model(identifier)
    if cancel:
        assert act(client, root, identifier, "cancel").status_code == 200
    else:
        patch(client, url, draft, copy="后来保存的文案")
    run_local(identifier)
    current = client.get(url).json()
    candidate = history(client, url)[0]
    assert not candidate["applicable"]
    assert plan_action(client, url, current, candidate["id"]).status_code == 409
    assert client.get(url).json() == current and count_calls() == 1


def test_conflicting_copy_is_visible_and_confirmation_requires_acknowledgment(client):
    _, _, url, draft = setup(client)
    saved = patch(client, url, draft, copy="我的标题", visual_prompt="无文字图片，标题“其他文案”。").json()
    assert len(saved["plan_warnings"]) == 2
    assert plan_action(client, url, saved, saved["selected_prompt_version_id"], "plan-confirmations").status_code == 409
    confirmed = plan_action(
        client, url, saved, saved["selected_prompt_version_id"], "plan-confirmations", acknowledge=True
    )
    assert confirmed.status_code == 200, confirmed.text
    assert count_calls() == 0


@pytest.mark.parametrize(
    "invalid",
    [
        {"language": "ms"},
        {"visual_prompt": "按照图2生成"},
        {"visual_prompt": "data:image/png;base64,AAAA"},
        {"reference_observations": []},
        {"copy": "x" * 16001},
        {"product_anchors": [3]},
        {"extra": "not allowed"},
    ],
)
def test_invalid_output_preserves_raw_receipt_and_draft_without_repair_call(client, invalid):
    root, _, url, draft = setup(client)
    identifier = submit(client, url, draft).json()["operation_id"]

    class Invalid:
        def send(self, permit):
            result = {
                "language": "zh",
                "reference_observations": ["左侧留白"],
                "product_anchors": ["原图可见颜色"],
                "copy": "",
                "visual_prompt": "商品居中呈现。",
                "conflicts": [],
                "unknowns": [],
                **invalid,
            }
            return ImageSetAnalysisTransport.mock_response(permit, result)

    run_model(identifier, Invalid())
    run_local(identifier)
    run_local(identifier)
    assert operation(client, root, identifier)["state"] == "failed"
    assert client.get(url).json() == draft and history(client, url) == [] and count_calls() == 1
    with get_session_factory()() as session:
        call = session.scalar(select(ModelCall))
        assert call.response_hash and LocalStorage().resolve(call.response_path).is_file()


def test_repository_bundle_is_complete_and_does_not_read_personal_skill():
    version, content = reference_instructions()
    assert version == "reference_rebuild_v1"
    assert all(value in content for value in ("product_original", "target_reference", "copy", "content_language"))
    assert "C:/Users" not in content and "私有推理" in content
    assert len(json.dumps(content)) > 100
