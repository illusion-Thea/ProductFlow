from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select
from test_composition_rendering import render_input as render_input
from test_image_set_analysis import client as client
from test_image_set_analysis import count_calls
from test_image_set_generation import finish_image, round_detail, start
from test_image_set_generation import generation_ready as generation_ready
from test_image_set_generation_recovery import act
from test_image_set_planning import current, edit_entry, plan, save, update
from test_image_sets import create, headers, png, upload

from productflow_backend.application.execution.recovery import scan_deadlines
from productflow_backend.application.image_sets import image_revisions
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.composition_models import CompositeVersion
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation
from productflow_backend.infrastructure.db.session import get_session_factory


def revision(client, root, source, *, prompt="调整为更明亮的背景，保留商品结构。"):
    created = client.post(f"/api/image-sets/{root['id']}/composites/{source['id']}/image-revisions", headers=headers())
    assert created.status_code == 201, created.text
    draft = created.json()
    prefix = f"/api/image-sets/{root['id']}/image-revisions/{draft['id']}"
    saved = client.patch(prefix, headers=headers(), json={
        "expected_draft_version": draft["row_version"], "prompt": prompt,
        "selected_asset_ids": draft["selected_asset_ids"],
    })
    assert saved.status_code == 200, saved.text
    draft = saved.json()
    checked = client.post(prefix + "/preflight", headers=headers(), json={
        "expected_draft_version": draft["row_version"],
    })
    assert checked.status_code == 200 and checked.json()["preflight"]["ready"], checked.text
    return prefix, checked.json()


def confirm(client, prefix, draft, **kwargs):
    return client.post(prefix + "/confirm", headers=kwargs.pop("headers", headers()), json={
        "expected_draft_version": draft["row_version"], "input_sha256": draft["input_sha256"], **kwargs,
    })


def test_revision_runs_only_chosen_position_keeps_source_inputs_and_supports_other_initial_work(
    client, generation_ready,
):
    root = generation_ready
    generation = start(client, root).json()
    finish_image(generation["items"][0]["operation"]["id"])
    source = round_detail(client, root, generation)["items"][0]["composite"]
    prefix, draft = revision(client, root, source)
    assert draft["source_composite"]["copy"] == "Hello" and not draft["creates_new_round"]
    assert "第一张商品原图" not in draft["prompt"]
    assert count_calls() == 1
    newer = current(client, root)
    update(client, newer, product_info_text="与修订无关的下一稿")
    key = headers()
    accepted = confirm(client, prefix, draft, headers=key)
    assert accepted.status_code == 202, accepted.text
    assert accepted.json()["generation_id"] == generation["id"]
    assert confirm(client, prefix, draft, headers=key).json() == accepted.json()
    other_prefix, other = revision(client, root, source)
    assert confirm(client, other_prefix, other).status_code == 409
    op_id = accepted.json()["operation_id"]
    finish_image(op_id)
    finish_image(op_id)
    assert count_calls() == 2  # The untouched second position remains queued.
    result = round_detail(client, root, generation)
    output = result["items"][0]["composite"]
    assert output["id"] != source["id"] and output["copy"] == source["copy"]
    assert output["layout"] == source["layout"] and output["feedback"] == "undecided"
    assert result["items"][0]["current_composite"] is None
    with get_session_factory()() as session:
        operation = session.get(ExecutionOperation, op_id)
        inputs = operation.input_snapshot_json
        before = session.get(CompositeVersion, source["id"])
        after = session.get(CompositeVersion, output["id"])
        assert after.parent_composite_id == before.id and after.base_artifact_id != before.base_artifact_id
        assert inputs["source_base"]["id"] == before.base_artifact_id
        assert inputs["assets"] == inputs["evidence_pool"] and len(inputs["assets"]) == 1
        assert inputs["composition"]["copy"] == source["copy"] and inputs["provider"]["n"] == 1
    assert client.get(draft["source_base_url"]).status_code == 200


def test_finished_round_reactivates_and_cancelled_source_creates_independent_single_round(client, generation_ready):
    root = generation_ready
    generation = start(client, root).json()
    for item in generation["items"]:
        finish_image(item["operation"]["id"])
    source = round_detail(client, root, generation)["items"][0]["composite"]
    prefix, draft = revision(client, root, source)
    accepted = confirm(client, prefix, draft)
    assert accepted.status_code == 202, accepted.text
    assert round_detail(client, root, generation)["state"] == "active"
    assert start(client, current(client, root)).status_code == 409
    finish_image(accepted.json()["operation_id"])
    result = round_detail(client, root, generation)
    assert result["state"] == "finished"
    response = client.post(f"/api/image-sets/{root['id']}/generations/{generation['id']}/cancel",
                           headers=headers(), json={"expected_generation_version": result["row_version"]})
    assert response.status_code == 200, response.text
    prefix, draft = revision(client, root, result["items"][0]["composite"])
    assert draft["creates_new_round"]
    accepted = confirm(client, prefix, draft)
    assert accepted.status_code == 202, accepted.text
    next_id = accepted.json()["generation_id"]
    assert next_id != generation["id"]
    finish_image(accepted.json()["operation_id"])
    result = round_detail(client, root, {"id": next_id})
    assert result["kind"] == "single_revision" and len(result["items"]) == 1
    assert result["items"][0]["composite"] is not None and result["items"][0]["current_composite"] is None
    assert round_detail(client, root, generation)["state"] == "cancelled"
    with get_session_factory()() as session:
        operation = session.get(ExecutionOperation, accepted.json()["operation_id"])
        assert len(operation.input_snapshot_json["evidence_pool"]) == 1
        assert len(operation.input_snapshot_json["assets"]) == 1
        assert len(list(session.scalars(select(CompositeVersion)))) == 4


def test_completed_late_composite_from_cancelled_render_can_start_only_a_new_round(
    client, generation_ready, monkeypatch,
):
    from productflow_backend.infrastructure.poster.overlay import compose_overlay

    root = generation_ready
    generation = start(client, root).json()

    def cancel_after_render(*args, **kwargs):
        output = compose_overlay(*args, **kwargs)
        response = client.post(f"/api/image-sets/{root['id']}/generations/{generation['id']}/cancel",
                               headers=headers(), json={"expected_generation_version": generation["row_version"]})
        assert response.status_code == 200, response.text
        return output

    with monkeypatch.context() as patch:
        patch.setattr("productflow_backend.infrastructure.poster.overlay.compose_overlay", cancel_after_render)
        finish_image(generation["items"][0]["operation"]["id"])
    cancelled = round_detail(client, root, generation)
    source = cancelled["items"][0]["composite"]
    assert source and source["is_late"] and source["feedback"] == "undecided"
    assert cancelled["state"] == "cancelled" and cancelled["items"][0]["current_composite"] is None
    assert cancelled["items"][0]["operation"]["state"] == "cancelled"
    prefix, draft = revision(client, root, source)
    accepted = confirm(client, prefix, draft)
    assert accepted.status_code == 202, accepted.text
    assert accepted.json()["generation_id"] != generation["id"]
    finish_image(accepted.json()["operation_id"])
    new = round_detail(client, root, {"id": accepted.json()["generation_id"]})
    assert new["state"] == "finished" and len(new["items"]) == 1
    assert new["items"][0]["composite"]["id"] != source["id"] and new["items"][0]["current_composite"] is None
    assert round_detail(client, root, generation)["state"] == "cancelled" and count_calls() == 2


def edit_locally(client, root, source):
    created = client.post(f"/api/image-sets/{root['id']}/composites/{source['id']}/edit", headers=headers())
    assert created.status_code == 201, created.text
    draft = created.json()
    prefix = f"/api/image-sets/{root['id']}/compositions/{draft['id']}"
    response = client.patch(prefix, headers=headers(), json={
        "expected_draft_version": draft["row_version"], "copy": "中文 Hello",
        "layout": {**draft["layout"], "x": 50, "y": 40, "font_size": 40},
    })
    assert response.status_code == 200, response.text
    draft = response.json()
    response = client.post(prefix + "/preflight", headers=headers(),
                           json={"expected_draft_version": draft["row_version"]})
    assert response.status_code == 200, response.text
    response = client.post(prefix + "/confirm", headers=headers(), json={
        "expected_draft_version": draft["row_version"], "input_sha256": response.json()["input_sha256"],
        "language": draft["language"],
    })
    assert response.status_code == 202, response.text
    finish_image(response.json()["operation_id"])


def test_local_text_edits_and_removed_originals_are_inherited_from_selected_version(client, generation_ready):
    root = generation_ready
    generation = start(client, root).json()
    for item in generation["items"]:
        finish_image(item["operation"]["id"])
    source = round_detail(client, root, generation)["items"][0]["composite"]
    edit_locally(client, root, source)
    edited = round_detail(client, root, generation)["items"][0]["composite"]
    assert edited["copy"] == "中文 Hello" and edited["base_artifact_id"] == source["base_artifact_id"]
    now = current(client, root)
    primary = now["assets"][0]["id"]
    deleted = client.request("DELETE", f"/api/image-sets/{root['id']}/assets/{primary}", headers=headers(),
                             json={"expected_row_version": now["row_version"]})
    assert deleted.status_code == 200, deleted.text
    assert upload(client, deleted.json()).status_code == 200
    prefix, draft = revision(client, root, edited)
    assert draft["assets"][0]["id"] == primary and draft["assets"][0]["primary"]
    assert client.get(draft["assets"][0]["preview_url"]).status_code == 200
    accepted = confirm(client, prefix, draft)
    assert accepted.status_code == 202, accepted.text
    finish_image(accepted.json()["operation_id"])
    result = round_detail(client, root, generation)["items"][0]["composite"]
    assert result["copy"] == edited["copy"] and result["layout"] == edited["layout"]
    assert count_calls() == 3  # Two originals plus exactly one changed-prompt request.


def test_six_originals_require_explicit_subset_primary_and_changed_limits_invalidate_confirmation(
    client, generation_ready, monkeypatch,
):
    root = generation_ready
    previous = plan(client, root)["version"]
    root = create(client, draft=root["draft"])
    response = upload(client, root, [(f"angle-{i}.png", png(33 + i, 48), "image/png") for i in range(6)])
    assert response.status_code == 200, response.text
    root = response.json()
    response = save(client, root, [edit_entry(entry, layout=entry["layout"], purpose="新增原图的可见视角")
                                  for entry in previous["document"]["items"]])
    assert response.status_code == 200, response.text
    response = start(client, current(client, root))
    assert response.status_code == 202, response.text
    generation = response.json()
    finish_image(generation["items"][0]["operation"]["id"])
    source = round_detail(client, root, generation)["items"][0]["composite"]
    prefix, draft = revision(client, root, source)
    ids = [asset["id"] for asset in draft["assets"]]
    assert len(ids) == 6 and draft["selected_asset_ids"] == ids[:1]
    for selection in (ids[1:3], [ids[0], ids[0]], [ids[0], str(uuid4())]):
        response = client.patch(prefix, headers=headers(), json={"expected_draft_version": draft["row_version"],
            "prompt": draft["prompt"], "selected_asset_ids": selection})
        assert response.status_code == 409, response.text
    response = client.patch(prefix, headers=headers(), json={"expected_draft_version": draft["row_version"],
        "prompt": draft["prompt"], "selected_asset_ids": ids})
    assert response.status_code == 200, response.text
    draft = response.json()
    assert client.post(prefix + "/preflight", headers=headers(),
                       json={"expected_draft_version": draft["row_version"]}).status_code == 409
    response = client.patch(prefix, headers=headers(), json={"expected_draft_version": draft["row_version"],
        "prompt": draft["prompt"], "selected_asset_ids": list(reversed(ids[:5]))})
    assert response.status_code == 200, response.text
    draft = response.json()
    assert draft["selected_asset_ids"] == ids[:5]
    draft = client.post(prefix + "/preflight", headers=headers(),
                        json={"expected_draft_version": draft["row_version"]}).json()
    resolver = image_revisions.snapshot_image_set_provider

    def lower(session):
        original = resolver(session)
        return {**original, "limits": {**original["limits"], "image_input_max_count": 1}}

    monkeypatch.setattr(image_revisions, "snapshot_image_set_provider", lower)
    assert confirm(client, prefix, draft).status_code == 409
    assert count_calls() == 1
    monkeypatch.setattr(image_revisions, "snapshot_image_set_provider", resolver)
    accepted = confirm(client, prefix, draft)
    assert accepted.status_code == 202, accepted.text
    with get_session_factory()() as session:
        inputs = session.get(ExecutionOperation, accepted.json()["operation_id"]).input_snapshot_json
        assert len(inputs["evidence_pool"]) == 6 and [row["id"] for row in inputs["assets"]] == ids[:5]


def test_closed_unknown_revision_needs_acknowledgement_and_does_not_block_later_local_edit(
    client, generation_ready,
):
    root = generation_ready
    generation = start(client, root).json()
    for item in generation["items"]:
        finish_image(item["operation"]["id"])
    source = round_detail(client, root, generation)["items"][0]["composite"]
    prefix, draft = revision(client, root, source)
    accepted = confirm(client, prefix, draft).json()

    class Lost:
        def send(self, permit):
            raise TimeoutError("synthetic lost revision")

    finish_image(accepted["operation_id"], Lost())
    scan_deadlines(utcnow() + timedelta(hours=1), source_kind="image_set")
    prefix, draft = revision(client, root, source)
    assert confirm(client, prefix, draft, acknowledge_possible_duplicate_charge=True).status_code == 409
    assert act(client, root, generation, 0, "close-wait").status_code == 200
    assert confirm(client, prefix, draft).status_code == 409
    accepted = confirm(client, prefix, draft, acknowledge_possible_duplicate_charge=True)
    assert accepted.status_code == 202, accepted.text
    finish_image(accepted.json()["operation_id"])
    result = round_detail(client, root, generation)["items"][0]["composite"]
    edit_locally(client, root, result)
    assert count_calls() == 4


def test_pre_workflow_revision_save_replays_only_the_original_payload(client, generation_ready):
    from productflow_backend.domain.model_execution import canonical_hash
    from productflow_backend.infrastructure.db.execution_models import RequestIdempotency

    root = generation_ready
    generation = start(client, root).json()
    finish_image(generation["items"][0]["operation"]["id"])
    source = round_detail(client, root, generation)["items"][0]["composite"]
    prefix, draft = revision(client, root, source)
    key = headers()
    body = {"expected_draft_version": draft["row_version"], "prompt": "original prompt",
            "selected_asset_ids": draft["selected_asset_ids"], "copy": None}
    saved = client.patch(prefix, headers=key, json=body)
    assert saved.status_code == 200, saved.text
    assert client.patch(prefix, headers=key, json=body).json() == saved.json()
    # Emulate the pre-upgrade ledger, when feedback was not part of RevisionDraftEdit.
    with get_session_factory()() as session, session.begin():
        row = session.scalar(select(RequestIdempotency).where(
            RequestIdempotency.idempotency_key == key["Idempotency-Key"],
        ))
        legacy = {**body, "copy_text": body["copy"]}
        del legacy["copy"]
        row.payload_sha256 = canonical_hash(legacy)
    assert client.patch(prefix, headers=key, json=body).json() == saved.json()
    for change in ({"prompt": "changed"}, {"natural_language_feedback": "new"}, {"natural_language_feedback": ""}):
        assert client.patch(prefix, headers=key, json={**body, **change}).status_code == 409
    assert client.get(prefix).json() == saved.json()
