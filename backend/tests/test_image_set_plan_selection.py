from __future__ import annotations

from copy import deepcopy

import pytest
from test_image_set_analysis import act, count_calls, ready, run_local, run_model
from test_image_set_analysis import client as client
from test_image_set_planning import choose, complete, current, edit_entry, history, plan, save, submit, update
from test_image_sets import create, headers

from productflow_backend.application.image_sets.plans import advance_head
from productflow_backend.infrastructure.db.image_set_models import ImageSet, ImageSetPlanVersion
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.presentation.routes import image_set_plans as routes


def test_selection_is_idempotent_retains_versions_and_never_dispatches(client):
    root = ready(client)
    complete(client, root)
    first = plan(client, root)["version"]
    edited = save(client, current(client, root), [edit_entry(first["document"]["items"][0], copy="我的旧稿")]).json()
    manual = edited["version"]
    root = current(client, root)
    key = headers()
    selected = choose(client, root, first["id"], headers=key, expected_plan_id=manual["id"])
    assert selected.status_code == 200 and selected.json()["version"] == first
    assert choose(client, root, first["id"], headers=key, expected_plan_id=manual["id"]).json() == selected.json()
    assert choose(client, root, manual["id"], headers=key, expected_plan_id=manual["id"]).status_code == 409
    assert choose(client, current(client, root), manual["id"]).status_code == 200
    assert plan(client, root)["version"] == manual
    assert len(history(client, root)) == 2 and count_calls() == 1


def test_selection_rejects_wrong_owner_language_active_work_and_stale_head(client):
    root = ready(client)
    complete(client, root)
    first = plan(client, root)["version"]
    another = create(client)
    assert choose(client, another, first["id"]).status_code == 404
    other_language = update(client, current(client, root), language="ms")
    assert choose(client, other_language, first["id"]).status_code == 409
    root = update(client, other_language, language="zh")
    operation_id = submit(client, root).json()["operation_id"]
    assert choose(client, current(client, root), first["id"]).status_code == 409
    assert act(client, current(client, root), "cancel").status_code == 200
    run_model(operation_id)
    root = current(client, root)
    saved = save(client, root, [edit_entry(first["document"]["items"][0], copy="另一窗口的手稿")]).json()["version"]
    assert choose(client, root, first["id"]).status_code == 409
    assert choose(client, current(client, root), first["id"], expected_plan_id=first["id"]).status_code == 409
    assert plan(client, root)["version"]["id"] == saved["id"] and count_calls() == 1


def test_choosing_old_version_does_not_refresh_its_evidence(client):
    root = ready(client)
    complete(client, root)
    first = plan(client, root)["version"]
    root = update(client, current(client, root), info={**root["draft"]["info"], "name": "已改变的商品输入"})
    complete(client, root)
    selected = choose(client, current(client, root), first["id"])
    assert selected.status_code == 200 and selected.json()["stale"]
    assert selected.json()["version"]["input_hash"] == first["input_hash"]
    assert count_calls() == 2


def test_new_candidate_remains_unselected_even_after_duplicate_local_delivery(client):
    root = ready(client)
    operation_id = submit(client, root).json()["operation_id"]
    run_model(operation_id)
    run_local(operation_id)
    run_local(operation_id)
    assert plan(client, root)["version"] is None
    versions = history(client, root)
    assert len(versions) == 1 and len(versions[0]["document"]["items"]) == 10
    assert choose(client, current(client, root), versions[0]["id"]).status_code == 200
    assert count_calls() == 1


@pytest.mark.parametrize("mode", [None, "preserve_manual"])
def test_legacy_accepted_snapshot_keeps_its_manual_merge_and_auto_head_contract(client, monkeypatch, mode):
    root = ready(client)
    saved = save(client, root, [{"kind": "selling", "number": 1, "purpose": "旧快照人工用途",
                                 "copy": "", "prompt": "只展示原图视角"}]).json()["version"]
    with get_session_factory()() as session, session.begin():
        original = session.get(ImageSetPlanVersion, saved["id"])
        document = deepcopy(original.document_json)
        for field in ("purpose", "copy", "prompt"):
            document["items"][0][field]["user_locked"] = True
        legacy = ImageSetPlanVersion(
            image_set_id=root["id"], language="zh", source="manual", parent_version_id=original.id,
            input_revision=original.input_revision, input_hash=original.input_hash,
            document_json=document, suggestions_json=None,
        )
        session.add(legacy)
        advance_head(session, legacy)
        session.get(ImageSet, root["id"]).row_version += 1
        legacy_id = legacy.id
    prepare = routes.prepare_planning

    def legacy_prepare(*args):
        snapshot = prepare(*args)
        snapshot["planning_prompt_version"] = 2
        if mode is None:
            snapshot.pop("planning_mode")
        else:
            snapshot["planning_mode"] = mode
        return snapshot

    monkeypatch.setattr(routes, "prepare_planning", legacy_prepare)
    operation_id = submit(client, current(client, root)).json()["operation_id"]
    run_model(operation_id)
    run_local(operation_id)
    version = plan(client, root)["version"]
    assert version["id"] != legacy_id and version["operation_id"] == operation_id
    assert version["document"]["items"][0]["purpose"]["text"] == "旧快照人工用途"
    assert version["document"]["items"][0]["copy"]["text"] == ""
    assert version["document"]["items"][0]["copy"]["user_locked"]
    assert len(version["document"]["items"]) == 10 and count_calls() == 1
    assert next(item for item in history(client, root) if item["id"] == legacy_id)["document"] == document
