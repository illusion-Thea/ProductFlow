"""Image-set PG constraints and real Redis delivery in the registered mock-only environment."""
from __future__ import annotations

import io
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from productflow_backend.application.image_sets.drafts import create_draft, update_draft
from productflow_backend.config import get_settings
from productflow_backend.domain.image_sets import ImageSetDraft
from productflow_backend.domain.model_execution import ExecutionConflict
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionStage,
    ModelCall,
    OutboxEvent,
)
from productflow_backend.infrastructure.db.image_set_models import ImageSet, ImageSetAnalysis, ImageSetAsset
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.verification import manifest
from productflow_backend.presentation.api import create_app


@pytest.fixture
def image_set_client(monkeypatch):
    assert get_settings().app_env == "verification" and get_settings().execution_stub_only
    with get_session_factory()() as session:
        assert session.get_bind().dialect.name == "postgresql"
    monkeypatch.setenv("IMAGE_SET_EXECUTION_ENABLED", "true")
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        response = client.post("/api/auth/verified-session", json={"admin_key": get_settings().admin_access_key})
        assert response.status_code == 200
        yield client
    get_settings.cache_clear()


def wait_until(predicate, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.1)
    pytest.fail("isolated worker did not reach the required condition")


def test_concurrent_postgres_draft_writers_keep_one_winner(image_set_client):
    with get_session_factory()() as session, session.begin():
        root = create_draft(session, ImageSetDraft(), None)
        root_id = root.id
    barrier = Barrier(2)

    def edit(name):
        barrier.wait(timeout=5)
        try:
            with get_session_factory()() as session, session.begin():
                update_draft(session, root_id, 1, ImageSetDraft(info={"name": name}), None)
            return "saved"
        except ExecutionConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(edit, ["first concurrent edit", "second concurrent edit"])) == ["conflict", "saved"]
    with get_session_factory()() as session:
        root = session.get(ImageSet, root_id)
        assert root.row_version == root.draft_revision == 2
        assert root.draft_json["info"]["name"] in {"first concurrent edit", "second concurrent edit"}


def test_real_redis_duplicate_delivery_and_postgres_evidence_guards(image_set_client):
    client = image_set_client
    def key():
        return {"Idempotency-Key": str(uuid4())}
    root = client.post("/api/image-sets", headers=key(), json={"draft": {"info": {"name": "独立集成样本"}}}).json()
    output = io.BytesIO()
    Image.new("RGB", (64, 96), (100, 50, 180)).save(output, format="PNG")
    upload = client.post(f"/api/image-sets/{root['id']}/assets", headers=key(),
                         data={"expected_row_version": root["row_version"]},
                         files=[("images", ("synthetic.png", output.getvalue(), "image/png"))])
    assert upload.status_code == 200, upload.text
    root = upload.json()
    receipt = client.post(f"/api/image-sets/{root['id']}/analyses", headers=key(),
                          json={"expected_row_version": root["row_version"]})
    assert receipt.status_code == 202, receipt.text
    operation_id = receipt.json()["operation_id"]

    def complete():
        record = client.get(f"/api/image-sets/{root['id']}").json()
        return record if record["latest_analysis_id"] else None

    record = wait_until(complete)
    assert record["draft"]["info"]["name"] == "独立集成样本"
    with get_session_factory()() as session, session.begin():
        stage = session.scalar(select(ExecutionStage).join(ExecutionAttempt).where(
            ExecutionAttempt.operation_id == operation_id, ExecutionStage.kind == "model_text"))
        stage_id = stage.id
        event = session.scalar(select(OutboxEvent).where(OutboxEvent.stage_id == stage_id))
        event_id, deliveries = event.id, event.delivery_attempts
        event.publish_state = "pending"  # Deliver the same accepted stage again through the real Redis broker.

    def redelivered():
        with get_session_factory()() as session:
            event = session.get(OutboxEvent, event_id)
            return event.publish_state == "sent" and event.delivery_attempts > deliveries

    wait_until(redelivered)
    time.sleep(1)
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(ModelCall).where(ModelCall.stage_id == stage_id)) == 1
        assert session.scalar(select(func.count()).select_from(ImageSetAnalysis).where(
            ImageSetAnalysis.image_set_id == root["id"])) == 1
        call = session.scalar(select(ModelCall).where(ModelCall.stage_id == stage_id))
        assert call.transport_kind == "stub"
        analysis = session.get(ImageSetAnalysis, record["latest_analysis_id"])
        result = analysis.result_json
    with pytest.raises(IntegrityError, match="image_set_analysis_immutable"):
        with get_session_factory()() as session, session.begin():
            session.execute(update(ImageSetAnalysis).where(ImageSetAnalysis.id == record["latest_analysis_id"])
                            .values(result_json=result))
    with pytest.raises(IntegrityError, match="image_set_evidence_immutable"):
        with get_session_factory()() as session, session.begin():
            session.get(ImageSetAsset, record["assets"][0]["id"]).filename = "changed.png"
    with pytest.raises(IntegrityError, match="image_set_analysis_pointer_mismatch"):
        with get_session_factory()() as session, session.begin():
            other = create_draft(session, ImageSetDraft(), None)
            other.latest_analysis_id = record["latest_analysis_id"]
    evidence = {"root_id": root["id"], "operation_id": operation_id, "stage_id": stage_id,
                "model_calls": 1, "analysis_rows": 1, "redis_redelivery": True, "immutable_guards": True}
    path = Path(manifest()["run_root"]) / "evidence" / f"image-set-integration-{uuid4()}.json"
    path.write_text(json.dumps(evidence), encoding="utf-8")
