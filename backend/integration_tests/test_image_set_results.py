"""Real PostgreSQL ledger and revision lineage constraints; no external model requests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from test_image_set_generation import key, prepared
from test_image_set_postgres import image_set_client as image_set_client

from productflow_backend.application.composition.execution import execute_compose
from productflow_backend.application.execution.dispatch import execute_stage
from productflow_backend.application.execution.result_store import execute_local
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.base import new_id, utcnow
from productflow_backend.infrastructure.db.composition_models import CompositeVersion, TextLayerVersion
from productflow_backend.infrastructure.db.execution_models import ExecutionAttempt, ExecutionStage
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGeneration
from productflow_backend.infrastructure.db.image_set_models import ImageSet
from productflow_backend.infrastructure.db.image_set_result_models import (
    ImageSetFeedbackEvent,
    ImageSetFeedbackState,
    ImageSetImageRevisionDraft,
    ImageSetSelectionEvent,
    ImageSetSelectionState,
)
from productflow_backend.infrastructure.db.session import get_session_factory


def finish(operation_id):
    settings = get_settings()
    for kind in ("model_image", "local_store", "local_compose", "local_store"):
        with get_session_factory()() as session:
            stages = list(session.scalars(select(ExecutionStage).join(ExecutionAttempt).where(
                ExecutionAttempt.operation_id == operation_id, ExecutionStage.kind == kind,
            )))
        for stage in stages:
            if kind == "model_image":
                execute_stage(stage.id, stage.schedule_generation,
                              settings.execution_environment_id, settings.execution_release_id)
            else:
                (execute_compose if kind == "local_compose" else execute_local)(stage.id, stage.schedule_generation)


def completed(client):
    root, payload = prepared(client)
    response = client.post(f"/api/image-sets/{root}/generations", headers=key(), json=payload)
    assert response.status_code == 202, response.text
    generation = response.json()
    for item in generation["items"]:
        finish(item["operation"]["id"])
    result = client.get(f"/api/image-sets/{root}/generations/{generation['id']}").json()
    assert result["state"] == "finished" and all(row["composite"] for row in result["items"]), result
    return root, result


def test_pg_feedback_ledger_selection_and_concurrent_revocation(image_set_client):
    client = image_set_client
    root, generation = completed(client)
    item = generation["items"][0]
    comp = item["composite"]
    feedback_url = f"/api/image-sets/{root}/composites/{comp['id']}/feedback"
    selection_url = f"/api/image-sets/{root}/generations/{generation['id']}/items/{item['id']}/selection"
    response = client.put(feedback_url, headers=key(), json={"expected_feedback_version": 0, "feedback": "adopted"})
    assert response.status_code == 200, response.text
    barrier = Barrier(2)

    def race(action):
        barrier.wait(timeout=5)
        if action == "revoke":
            return client.put(feedback_url, headers=key(),
                              json={"expected_feedback_version": 1, "feedback": "discarded"})
        return client.put(selection_url, headers=key(),
                          json={"expected_selection_version": 0, "composite_id": comp["id"]})

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(race, ("revoke", "select")))
    assert responses[0].status_code == 200
    assert responses[1].status_code in {200, 409}
    with get_session_factory()() as session:
        assert session.get(ImageSetFeedbackState, comp["id"]).feedback == "discarded"
        state = session.get(ImageSetSelectionState, item["id"])
        assert state is None or state.composite_id is None
        event = session.scalar(select(ImageSetFeedbackEvent).where(ImageSetFeedbackEvent.composite_id == comp["id"]))
        event_id = event.id
    with pytest.raises(IntegrityError, match="image_set_feedback_protected"):
        with get_session_factory()() as session, session.begin():
            session.execute(update(ImageSetFeedbackEvent).where(ImageSetFeedbackEvent.id == event_id)
                            .values(reason="rewritten"))
    with pytest.raises(IntegrityError, match="image_set_feedback_state_order"):
        with get_session_factory()() as session, session.begin():
            session.get(ImageSetFeedbackState, comp["id"]).feedback = "adopted"
    with pytest.raises(IntegrityError, match="image_set_feedback_orphan_event"):
        with get_session_factory()() as session, session.begin():
            session.add(ImageSetFeedbackEvent(composite_id=comp["id"], revision=3,
                previous_feedback="discarded", feedback="adopted", actor_label="bad-sql", created_at=utcnow()))
    with get_session_factory()() as session:
        assert session.scalar(text("SELECT count(*) FROM image_set_feedback_events WHERE composite_id=:id"),
                              {"id": comp["id"]}) == 2


def test_pg_revision_cross_base_and_cancelled_round_layer_lineage(image_set_client):
    client = image_set_client
    root, generation = completed(client)
    source = generation["items"][0]["composite"]
    for new_round in (False, True):
        if new_round:
            response = client.post(f"/api/image-sets/{root}/generations/{generation['id']}/cancel", headers=key(),
                                   json={"expected_generation_version": generation["row_version"]})
            assert response.status_code == 200, response.text
        response = client.post(f"/api/image-sets/{root}/composites/{source['id']}/image-revisions", headers=key())
        assert response.status_code == 201, response.text
        draft = response.json()
        prefix = f"/api/image-sets/{root}/image-revisions/{draft['id']}"
        response = client.post(prefix + "/preflight", headers=key(),
                               json={"expected_draft_version": draft["row_version"]})
        assert response.status_code == 200, response.text
        draft = response.json()
        response = client.post(prefix + "/confirm", headers=key(), json={
            "expected_draft_version": draft["row_version"], "input_sha256": draft["input_sha256"],
        })
        assert response.status_code == 202, response.text
        accepted = response.json()
        finish(accepted["operation_id"])
        result = client.get(f"/api/image-sets/{root}/generations/{accepted['generation_id']}").json()
        revised = result["items"][0]["composite"]
        assert revised and revised["id"] != source["id"], result
        assert result["state"] == "finished"
        if new_round:
            assert len(result["items"]) == 1 and result["kind"] == "single_revision"
            assert result["source_composite_id"] == source["id"]
        with get_session_factory()() as session:
            parent = session.get(CompositeVersion, source["id"])
            child = session.get(CompositeVersion, revised["id"])
            assert child.parent_composite_id == parent.id and child.base_artifact_id != parent.base_artifact_id
            layer = session.get(TextLayerVersion, child.text_layer_version_id)
            assert layer.parent_id == parent.text_layer_version_id
        source = revised


def test_pg_revision_and_selection_guards_reject_foreign_owners_and_unrelated_lineage(image_set_client):
    client = image_set_client
    root, generation = completed(client)
    first, second = generation["items"]
    source = first["composite"]
    with get_session_factory()() as session, session.begin():
        foreign = ImageSet(draft_json={}, draft_revision=1, row_version=1)
        session.add(foreign)
        session.flush()
        foreign_id = foreign.id
    with pytest.raises(IntegrityError, match="image_set_revision_draft_owner"):
        with get_session_factory()() as session, session.begin():
            session.add(ImageSetImageRevisionDraft(image_set_id=foreign_id, source_composite_id=source["id"],
                                                   prompt="wrong root", selected_asset_ids_json=[]))
    with pytest.raises(IntegrityError, match="image_set_revision_round_source"):
        with get_session_factory()() as session, session.begin():
            session.add(ImageSetGeneration(
                id=new_id(), image_set_id=root, plan_version_id=generation["plan_version_id"],
                language="zh", kind="single_revision", source_composite_id=source["id"], state="finished",
                snapshot_json={"source_composite_id": source["id"]}, input_hash="0" * 64, accepted_by_label="bad-sql"))
    with pytest.raises(IntegrityError, match="image_set_selection"):
        with get_session_factory()() as session, session.begin():
            session.add(ImageSetSelectionEvent(generation_item_id=second["id"], composite_id=source["id"],
                                               revision=1, actor_label="bad-sql"))
    with get_session_factory()() as session:
        source_row = session.get(CompositeVersion, source["id"])
        assert session.scalar(text("SELECT image_set_revision_parent_allowed(:position,:base,:parent)"),
            {"position": second["id"], "base": source_row.base_artifact_id, "parent": source_row.id}) is False
        assert session.scalar(text("SELECT image_set_revision_layer_allowed(:position,:parent,'text')"),
            {"position": second["id"], "parent": source_row.text_layer_version_id}) is False
