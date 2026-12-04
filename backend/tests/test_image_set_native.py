from __future__ import annotations

import hashlib
import io

import pytest
from PIL import Image
from sqlalchemy import func, select
from test_image_set_analysis import client as client
from test_image_set_analysis import count_calls, ready, stages
from test_image_set_generation import finish_image, round_detail, start
from test_image_set_image_revisions import confirm, revision
from test_image_set_planning import complete, current, edit_entry, plan, save, update
from test_image_set_slots import slot_path
from test_image_sets import headers

from productflow_backend.config import get_settings
from productflow_backend.domain.image_set_plans import NativePlanSuggestions, OverlayPlanSuggestions
from productflow_backend.infrastructure.db.composition_models import CompositeVersion, LayoutVersion, TextLayerVersion
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.outbox import delivery_target
from productflow_backend.infrastructure.text.image_set_planning import mock_plan, planning_response_schema


@pytest.fixture(params=[5, 6])
def native_ready(request, client, monkeypatch):
    from productflow_backend.presentation.routes import image_set_plans

    prepare = image_set_plans.prepare_planning

    def versioned_prepare(*args, **kwargs):
        snapshot = prepare(*args, **kwargs)
        snapshot["planning_prompt_version"] = request.param
        if request.param == 5:
            snapshot.pop("creative_context")
            snapshot["draft"].pop("market")
        return snapshot

    monkeypatch.setattr(image_set_plans, "prepare_planning", versioned_prepare)
    # No local font/template exists: native admission and completion must not require one.
    monkeypatch.setenv("POSTER_FONT_PATH", "/missing-native-font.ttf")
    get_settings.cache_clear()
    root = ready(client)
    draft = root["draft"]
    draft["groups"] = {"main": True, "detail": True}
    for kind, value in draft["types"].items():
        value.update(enabled=kind in {"selling", "detail"}, count=1)
    for size in draft["sizes"].values():
        size.update(width=800, height=800)
    root = update(client, root, **draft)
    complete(client, root)
    return {**current(client, root), "expected_native_prompt_version": 1 if request.param == 5 else 2}


def test_native_complete_result_keeps_provider_bytes_and_has_no_fictional_layers(client, native_ready):
    root = native_ready
    key = headers()
    accepted = start(client, root, headers=key)
    assert accepted.status_code == 202, accepted.text
    assert start(client, root, headers=key).json() == accepted.json()
    generation = accepted.json()
    assert all(item["render_mode"] == "native" and item["layout"] is None for item in generation["items"])
    assert count_calls() == 1  # Only the explicit suite planning call so far.
    for item in generation["items"]:
        finish_image(item["operation"]["id"])
        finish_image(item["operation"]["id"])
        assert not stages(item["operation"]["id"], "local_compose")
    result = round_detail(client, root, generation)
    assert result["state"] == "finished" and count_calls() == 3
    for item in result["items"]:
        output = item["composite"]
        assert output["render_mode"] == "native" and output["layout"] is output["base_artifact_id"] is None
        assert output["feedback"] == "undecided" and item["current_composite"] is None
        preview = client.get(output["preview_url"]).content
        assert hashlib.sha256(preview).hexdigest() == output["sha256"]
        assert client.get(output["download_url"]).content == preview
        with Image.open(io.BytesIO(preview)) as image:
            # The stub echoes its tiny synthetic original. Report actual provider pixels, never upscale silently.
            assert image.size == (output["width"], output["height"]) == (32, 48)
        rejected = client.post(f"/api/image-sets/{root['id']}/composites/{output['id']}/edit", headers=headers())
        assert rejected.status_code == 409, rejected.text
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(TextLayerVersion)) == 0
        assert session.scalar(select(func.count()).select_from(LayoutVersion)) == 0
        operation = session.get(ExecutionOperation, generation["items"][0]["operation"]["id"])
        inputs = operation.input_snapshot_json
        assert inputs["native_prompt_version"] == root["expected_native_prompt_version"]
        assert "composition" not in inputs and inputs["assets"] and inputs["provider"]["n"] == 1
        assert inputs["copy"] and inputs["style_brief"] and "copy_lines" in inputs["base_prompt"]


def test_native_copy_revision_uses_original_and_selected_poster_once(client, native_ready):
    root = native_ready
    generation = start(client, root).json()
    finish_image(generation["items"][0]["operation"]["id"])
    source = round_detail(client, root, generation)["items"][0]["composite"]
    prefix, draft = revision(client, root, source)
    assert draft["copy"] == source["copy"]
    saved = client.patch(prefix, headers=headers(), json={
        "expected_draft_version": draft["row_version"], "prompt": draft["prompt"],
        "selected_asset_ids": draft["selected_asset_ids"], "copy": "新标题\n精确标签",
    })
    assert saved.status_code == 200, saved.text
    # Editing invalidates the earlier preflight; the stale acceptance cannot dispatch.
    assert confirm(client, prefix, draft).status_code == 409
    checked = client.post(prefix + "/preflight", headers=headers(), json={
        "expected_draft_version": saved.json()["row_version"],
    })
    assert checked.status_code == 200 and checked.json()["preflight"]["ready"], checked.text
    accepted = confirm(client, prefix, checked.json())
    assert accepted.status_code == 202, accepted.text
    operation_id = accepted.json()["operation_id"]
    finish_image(operation_id)
    finish_image(operation_id)
    assert count_calls() == 3  # Plan + initial selling + revision; other detail remains queued.
    output = round_detail(client, root, generation)["items"][0]["composite"]
    assert output["copy"] == "新标题\n精确标签" and output["id"] != source["id"]
    assert client.get(source["preview_url"]).status_code == 200
    with get_session_factory()() as session:
        parent = session.get(CompositeVersion, source["id"])
        child = session.get(CompositeVersion, output["id"])
        inputs = session.get(ExecutionOperation, operation_id).input_snapshot_json
        assert inputs["native_prompt_version"] == root["expected_native_prompt_version"]
        assert child.parent_composite_id == parent.id
        assert inputs["source_base"]["id"] == parent.artifact_id
        assert inputs["assets"] == inputs["evidence_pool"] and len(inputs["assets"]) == 1
        assert inputs["copy"] == output["copy"] and inputs["render_mode"] == "native"


def test_saved_manual_copy_keeps_native_style_and_mode(client, native_ready):
    root = native_ready
    before = plan(client, root)["version"]["document"]
    result = save(client, root, [edit_entry(before["items"][0], copy="用户修改标题")])
    assert result.status_code == 200, result.text
    after = result.json()["version"]["document"]
    assert after["render_mode"] == "native" and after["style_brief"] == before["style_brief"]
    assert before["native_prompt_version"] == after["native_prompt_version"] == root["expected_native_prompt_version"]
    assert after["items"][0]["copy"]["text"] == "用户修改标题"
    assert count_calls() == 1


def test_versioned_planning_schema_retains_legacy_overlay_contract():
    snapshot = {"language": "id", "positions": [{"kind": "selling", "number": 1, "width": 800, "height": 800}]}
    old = mock_plan({**snapshot, "planning_prompt_version": 4})
    assert OverlayPlanSuggestions.model_validate(old).items[0].layout is not None
    new = mock_plan({**snapshot, "planning_prompt_version": 5})
    assert NativePlanSuggestions.model_validate(new).items[0].layout is None
    schema = planning_response_schema()
    assert "style_brief" in schema["required"]
    assert schema["$defs"]["NativePlanSuggestion"]["properties"]["layout"]["type"] == "null"


def test_local_delivery_has_own_queue_without_changing_formal_queue(client):
    remote = delivery_target("image_set", "model_image")
    assert remote == delivery_target("image_set", "model_text")
    local = delivery_target("image_set", "local_store")
    assert local == delivery_target("image_set", "local_compose") and local != remote
    assert delivery_target("prototype", "local_store") == (get_settings().execution_queue_name, "m101_execute_stage")


def test_native_pending_slot_saves_visible_copy_and_dispatches_once_without_overlay(client, native_ready):
    root = native_ready
    response = start(client, root, position_key="selling-1")
    assert response.status_code == 202, response.text
    generation = response.json()
    first, second = generation["items"]
    assert generation["confirmation_mode"] == "per_slot"
    assert second["operation"] is None and second["layout"] is None
    finish_image(first["operation"]["id"])
    assert round_detail(client, root, generation)["state"] == "active" and count_calls() == 2
    path = slot_path(root, generation, second)
    payload = {"expected_item_version": second["row_version"], "copy": "Detail baru\nKancing praktis",
               "prompt": "A close-up of the original nursing clasp with a clear callout."}
    saved = client.patch(path, headers=headers(), json=payload)
    assert saved.status_code == 200, saved.text
    second = saved.json()["items"][1]
    assert second["copy"] == payload["copy"] and second["prompt"] == payload["prompt"]
    assert second["row_version"] == 2 and count_calls() == 2
    assert client.patch(path, headers=headers(), json=payload).status_code == 409
    key = headers()
    confirm_payload = {"expected_item_version": second["row_version"]}
    accepted = client.post(path + "/confirm", headers=key, json=confirm_payload)
    assert accepted.status_code == 202, accepted.text
    assert client.post(path + "/confirm", headers=key, json=confirm_payload).json() == accepted.json()
    operation_id = accepted.json()["items"][1]["operation"]["id"]
    with get_session_factory()() as session:
        inputs = session.get(ExecutionOperation, operation_id).input_snapshot_json
        assert inputs["copy"] == payload["copy"] and inputs["user_prompt"] == payload["prompt"]
        assert inputs["native_prompt_version"] == root["expected_native_prompt_version"]
        assert "Kancing praktis" in inputs["base_prompt"] and "composition" not in inputs
    finish_image(operation_id)
    result = round_detail(client, root, generation)
    assert result["state"] == "finished" and count_calls() == 3
    assert result["items"][1]["composite"]["copy"] == payload["copy"]
    assert all(item["composite"]["render_mode"] == "native" for item in result["items"])
