"""Real PG ownership/immutability and Redis delivery; synthetic images only."""
from __future__ import annotations

import hashlib
import io
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from test_image_set_postgres import image_set_client as image_set_client
from test_image_set_postgres import wait_until

from productflow_backend.infrastructure.db.composition_models import (
    CompositeVersion,
    CompositionDraft,
    TextLayerVersion,
)
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionStage,
    ModelCall,
    OutboxEvent,
)
from productflow_backend.infrastructure.db.image_set_generation_models import (
    CompositeDownloadEvent,
    ImageSetGeneration,
    ImageSetGenerationItem,
)
from productflow_backend.infrastructure.db.session import get_session_factory


def key():
    return {"Idempotency-Key": str(uuid4())}


def prepared(client):
    response = client.post("/api/image-sets", headers=key(), json={"draft": {
        "info": {"name": "逐图生成独立集成样本"}, "groups": {"main": True, "detail": False},
        "types": {kind: {"enabled": kind in {"selling", "white"}, "count": 1}
                  for kind in ("selling", "scene", "white", "detail")},
        "sizes": {"main": {"width": 800, "height": 800}, "detail": {"width": 800, "height": 800}},
    }})
    assert response.status_code == 201, response.text
    root = response.json()
    output = io.BytesIO()
    Image.new("RGB", (64, 96), (100, 50, 180)).save(output, format="PNG")
    response = client.post(f"/api/image-sets/{root['id']}/assets", headers=key(),
                           data={"expected_row_version": root["row_version"]},
                           files=[("images", ("synthetic.png", output.getvalue(), "image/png"))])
    assert response.status_code == 200, response.text
    root = response.json()
    response = client.post(f"/api/image-sets/{root['id']}/plans", headers=key(), json={
        "expected_row_version": root["row_version"], "expected_plan_id": None,
        "edits": {"language": "zh", "items": [{"kind": kind, "number": 1, "purpose": "原图可见视角",
            "copy": "商品文案" if kind == "selling" else "", "prompt": "展示原图商品，无营销文字。",
            "layout": {"x": 40, "y": 40, "box_width": 720, "box_height": 160, "font_size": 32}}
            for kind in ("selling", "white")]},
    })
    assert response.status_code == 200, response.text
    plan = response.json()
    return root["id"], {"expected_row_version": plan["row_version"], "plan_version_id": plan["version"]["id"],
                         "language": "zh"}


def test_generation_pg_concurrency_redis_replay_and_layer_owner_guards(image_set_client):
    client = image_set_client
    root_id, payload = prepared(client)
    barrier = Barrier(2)
    keys = [key(), key()]

    def submit(headers):
        barrier.wait(timeout=5)
        return client.post(f"/api/image-sets/{root_id}/generations", headers=headers, json=payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(submit, keys))
    assert sorted(response.status_code for response in responses) == [202, 409]
    winner = next(index for index, response in enumerate(responses) if response.status_code == 202)
    accepted = responses[winner].json()
    replay = client.post(f"/api/image-sets/{root_id}/generations", headers=keys[winner], json=payload)
    assert replay.json() == accepted

    def completed():
        response = client.get(f"/api/image-sets/{root_id}/generations/{accepted['id']}")
        assert response.status_code == 200, response.text
        row = response.json()
        return row if all(item["composite"] for item in row["items"]) else None

    result = wait_until(completed, seconds=60)
    assert result["state"] == "finished"
    assert len(result["items"]) == 2
    operation_ids = [item["operation"]["id"] for item in result["items"]]
    with get_session_factory()() as session, session.begin():
        stage = session.scalar(select(ExecutionStage).join(ExecutionAttempt).where(
            ExecutionAttempt.operation_id == operation_ids[0], ExecutionStage.kind == "model_image"))
        event = session.scalar(select(OutboxEvent).where(OutboxEvent.stage_id == stage.id))
        event_id, deliveries = event.id, event.delivery_attempts
        event.publish_state = "pending"

    def delivered():
        with get_session_factory()() as session:
            event = session.get(OutboxEvent, event_id)
            return event.publish_state == "sent" and event.delivery_attempts > deliveries

    wait_until(delivered)
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(ModelCall).join(ExecutionStage).join(ExecutionAttempt)
                              .where(
            ExecutionAttempt.operation_id.in_(operation_ids))) == 2
        composites = session.scalars(select(CompositeVersion).where(CompositeVersion.image_set_id == root_id)).all()
        assert len(composites) == 2
        first, second = composites
        first_id, base_other, text_id = first.id, second.base_artifact_id, first.text_layer_version_id
    for model, identifier, changes, message in [
        (ImageSetGeneration, accepted["id"], {"input_hash": "0" * 64}, "image_set_generation_immutable"),
        (ImageSetGenerationItem, accepted["items"][0]["id"], {"snapshot_json": {}},
         "image_set_generation_item_immutable"),
        (TextLayerVersion, text_id, {"content_sha256": "0" * 64}, "composition_version_immutable"),
    ]:
        with pytest.raises(IntegrityError, match=message):
            with get_session_factory()() as session, session.begin():
                session.execute(update(model).where(model.id == identifier).values(**changes))
    response = client.post(f"/api/image-sets/{root_id}/composites/{first_id}/edit", headers=key(), json={})
    assert response.status_code == 201, response.text
    with pytest.raises(IntegrityError, match="image_set_composition_base_owner"):
        with get_session_factory()() as session, session.begin():
            session.execute(update(CompositionDraft).where(CompositionDraft.id == response.json()["id"])
                            .values(base_artifact_id=base_other))
    for item in result["items"]:
        composite = item["composite"]
        preview = client.get(composite["preview_url"])
        download = client.get(composite["download_url"])
        assert preview.content == download.content
        assert hashlib.sha256(download.content).hexdigest() == composite["sha256"]
        assert Image.open(io.BytesIO(download.content)).size == (800, 800)
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(CompositeDownloadEvent).join(CompositeVersion).where(
            CompositeVersion.image_set_id == root_id)) == 2


def test_generation_cancel_is_serialized_with_confirmation(image_set_client):
    client = image_set_client
    root_id, payload = prepared(client)
    accepted = client.post(f"/api/image-sets/{root_id}/generations", headers=key(), json=payload).json()
    response = client.post(f"/api/image-sets/{root_id}/generations/{accepted['id']}/cancel", headers=key(),
                           json={"expected_generation_version": accepted["row_version"]})
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "cancelled"
    root = client.get(f"/api/image-sets/{root_id}").json()
    payload["expected_row_version"] = root["row_version"]
    payload["acknowledge_possible_duplicate_charge"] = True
    newer = client.post(f"/api/image-sets/{root_id}/generations", headers=key(), json=payload)
    assert newer.status_code == 202, newer.text
    assert newer.json()["id"] != accepted["id"]
    with get_session_factory()() as session:
        cancelled = session.get(ImageSetGeneration, accepted["id"])
        calls = session.execute(select(ModelCall).join(ExecutionStage).join(ExecutionAttempt).where(
            ExecutionAttempt.operation_id.in_([item["operation"]["id"] for item in accepted["items"]]))).scalars().all()
        assert all(call.created_at <= cancelled.cancel_requested_at for call in calls)
