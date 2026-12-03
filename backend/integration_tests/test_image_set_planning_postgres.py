"""Plan ownership/immutability and actual Redis delivery; mock transport only."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from test_image_set_postgres import image_set_client as image_set_client
from test_image_set_postgres import wait_until

from productflow_backend.application.image_sets.drafts import create_draft
from productflow_backend.application.image_sets.plans import save_plan, select_plan
from productflow_backend.domain.image_set_plans import PlanEdits
from productflow_backend.domain.image_sets import ImageSetDraft
from productflow_backend.domain.model_execution import ExecutionConflict
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionStage,
    ModelCall,
    OutboxEvent,
)
from productflow_backend.infrastructure.db.image_set_models import ImageSet, ImageSetPlanHead, ImageSetPlanVersion
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.verification import manifest


def edits(text="人工文案", language="zh"):
    return PlanEdits.model_validate({"language": language, "items": [{
        "kind": "selling", "number": 1, "purpose": "人工用途", "copy": text, "prompt": "原图视角",
    }]})


def test_plan_writers_serialize_and_versions_heads_have_database_guards(image_set_client):
    with get_session_factory()() as session, session.begin():
        root = create_draft(session, ImageSetDraft(), None)
        root_id = root.id
    barrier = Barrier(2)

    def edit(text):
        barrier.wait(timeout=5)
        try:
            with get_session_factory()() as session, session.begin():
                save_plan(session, root_id, 1, edits(text))
            return "saved"
        except ExecutionConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(edit, ["第一份", "第二份"])) == ["conflict", "saved"]
    with get_session_factory()() as session, session.begin():
        version = session.scalar(select(ImageSetPlanVersion).where(ImageSetPlanVersion.image_set_id == root_id))
        version_id, document, digest = version.id, version.document_json, version.input_hash
        another = create_draft(session, ImageSetDraft(), None)
        another_id = another.id
    with pytest.raises(IntegrityError, match="image_set_plan_immutable"):
        with get_session_factory()() as session, session.begin():
            session.execute(update(ImageSetPlanVersion).where(ImageSetPlanVersion.id == version_id)
                            .values(document_json=document))
    for target_root, language in [(another_id, "zh"), (root_id, "ms")]:
        with pytest.raises(IntegrityError, match="fk_image_set_plan_head"):
            with get_session_factory()() as session, session.begin():
                session.add(ImageSetPlanHead(image_set_id=target_root, language=language, version_id=version_id))
    with pytest.raises(IntegrityError, match="fk_image_set_plan_parent"):
        with get_session_factory()() as session, session.begin():
            session.add(ImageSetPlanVersion(image_set_id=another_id, language="zh", source="manual",
                parent_version_id=version_id, input_revision=1, input_hash=digest, document_json=document))
    with pytest.raises(IntegrityError, match="image_set_plan_document_language"):
        with get_session_factory()() as session, session.begin():
            session.add(ImageSetPlanVersion(image_set_id=root_id, language="ms", source="manual",
                input_revision=1, input_hash=digest, document_json=document))


def test_planning_real_redis_redelivery_creates_one_plan_version(image_set_client):
    import io

    from PIL import Image

    client = image_set_client

    def key():
        return {"Idempotency-Key": str(uuid4())}

    root = client.post("/api/image-sets", headers=key(), json={"draft": {"info": {"name": "策划独立集成样本"}}}).json()
    stream = io.BytesIO()
    Image.new("RGB", (64, 96), (50, 100, 180)).save(stream, format="PNG")
    uploaded = client.post(f"/api/image-sets/{root['id']}/assets", headers=key(),
        data={"expected_row_version": root["row_version"]},
        files=[("images", ("sample.png", stream.getvalue(), "image/png"))])
    assert uploaded.status_code == 200, uploaded.text
    root = uploaded.json()
    receipt = client.post(f"/api/image-sets/{root['id']}/planning", headers=key(),
                          json={"expected_row_version": root["row_version"]})
    assert receipt.status_code == 202, receipt.text
    operation_id = receipt.json()["operation_id"]

    def complete():
        response = client.get(f"/api/image-sets/{root['id']}/plans/history", params={"language": "zh"})
        assert response.status_code == 200, response.text
        return next((version for version in response.json() if version["operation_id"] == operation_id), None)

    version = wait_until(complete)
    state = client.get(f"/api/image-sets/{root['id']}").json()
    assert client.get(f"/api/image-sets/{root['id']}/plans", params={"language": "zh"}).json()["version"] is None
    selected = client.post(f"/api/image-sets/{root['id']}/plan-selection", headers=key(), json={
        "expected_row_version": state["row_version"], "expected_plan_id": None, "selected_version_id": version["id"],
    })
    assert selected.status_code == 200, selected.text
    with get_session_factory()() as session, session.begin():
        stage = session.scalar(select(ExecutionStage).join(ExecutionAttempt).where(
            ExecutionAttempt.operation_id == operation_id, ExecutionStage.kind == "model_text"))
        stage_id = stage.id
        event = session.scalar(select(OutboxEvent).where(OutboxEvent.stage_id == stage_id))
        event_id, deliveries = event.id, event.delivery_attempts
        event.publish_state = "pending"

    def redelivered():
        with get_session_factory()() as session:
            event = session.get(OutboxEvent, event_id)
            return event.publish_state == "sent" and event.delivery_attempts > deliveries

    wait_until(redelivered)
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(ModelCall).where(ModelCall.stage_id == stage_id)) == 1
        assert session.scalar(select(func.count()).select_from(ImageSetPlanVersion).where(
            ImageSetPlanVersion.operation_id == operation_id)) == 1
        assert session.get(ImageSetPlanHead, (root["id"], "zh")).version_id == version["id"]
    report = {"root_id": root["id"], "operation_id": operation_id, "version_id": version["id"],
              "model_calls": 1, "plan_versions": 1, "redis_redelivery": True}
    (Path(manifest()["run_root"]) / "evidence" / f"image-set-plan-integration-{uuid4()}.json").write_text(
        json.dumps(report), encoding="utf-8",
    )


def test_concurrent_plan_selections_cannot_replace_each_other(image_set_client):
    with get_session_factory()() as session, session.begin():
        root = create_draft(session, ImageSetDraft(), None)
        first = save_plan(session, root.id, root.row_version, edits("第一稿"))
        second = save_plan(session, root.id, root.row_version, edits("第二稿"), first.id)
        third = save_plan(session, root.id, root.row_version, edits("第三稿"), second.id)
        root_id, expected, head_id = root.id, root.row_version, third.id
        versions = [first.id, second.id]
    barrier = Barrier(2)

    def choose(version_id):
        barrier.wait(timeout=5)
        try:
            with get_session_factory()() as session, session.begin():
                select_plan(session, root_id, expected, head_id, version_id)
            return "selected"
        except ExecutionConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(choose, versions)) == ["conflict", "selected"]
    with get_session_factory()() as session:
        assert session.get(ImageSet, root_id).row_version == expected + 1
        assert session.get(ImageSetPlanHead, (root_id, "zh")).version_id in versions
        assert session.scalar(select(func.count()).select_from(ImageSetPlanVersion).where(
            ImageSetPlanVersion.image_set_id == root_id)) == 3
