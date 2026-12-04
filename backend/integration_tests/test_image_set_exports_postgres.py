"""Run with a registered mock PG environment and workers stopped; retain all evidence."""

from __future__ import annotations

import io
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from productflow_backend.application.execution.dispatch import execute_stage
from productflow_backend.application.execution.ports import TransportResult
from productflow_backend.application.execution.result_store import execute_local
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.execution_models import ExecutionAttempt, ExecutionStage, ModelCall
from productflow_backend.infrastructure.db.image_set_export_models import ImageSetExportVariant
from productflow_backend.infrastructure.db.session import get_engine, get_session_factory
from productflow_backend.presentation.api import create_app


def finish(operation_id: str, content: bytes | None = None) -> None:
    settings = get_settings()

    class LocalImage:
        def send(self, permit):
            assert content is not None
            return TransportResult("mock-local-export-evidence", content, "image/png")

    for kind in ("model_text", "model_image", "local_store"):
        with get_session_factory()() as session:
            stages = session.scalars(select(ExecutionStage).join(ExecutionAttempt).where(
                ExecutionAttempt.operation_id == operation_id, ExecutionStage.kind == kind,
            )).all()
        for stage in stages:
            if kind == "local_store":
                execute_local(stage.id, stage.schedule_generation)
            else:
                execute_stage(stage.id, stage.schedule_generation, settings.execution_environment_id,
                              settings.execution_release_id, LocalImage() if content else None)


def write(client, path, payload):
    response = client.post(path, json=payload, headers={"Idempotency-Key": str(uuid4())})
    assert response.status_code in {200, 201, 202}, response.text
    return response.json()


def seed_source(client, content: bytes | None = None):
    if content is None:
        image = io.BytesIO()
        Image.new("RGB", (2048, 2048), "#d2bca5").save(image, "PNG")
        content = image.getvalue()
    root = write(client, "/api/image-sets", {"draft": {
        "info": {"name": "双规格导出验收 · 本地样图"}, "groups": {"main": True, "detail": False},
        "types": {kind: {"enabled": kind == "selling", "count": 1}
                  for kind in ("selling", "white", "scene", "detail")},
    }})
    prefix = f"/api/image-sets/{root['id']}"
    response = client.post(prefix + "/assets", headers={"Idempotency-Key": str(uuid4())},
        data={"expected_row_version": root["row_version"]}, files=[("images", ("sample.png", content, "image/png"))])
    assert response.status_code == 200, response.text
    root = response.json()
    accepted = write(client, prefix + "/planning", {"expected_row_version": root["row_version"]})
    finish(accepted["operation_id"])
    root = client.get(prefix).json()
    candidates = client.get(prefix + "/plans/history?language=zh").json()
    version = next(row for row in candidates if row["operation_id"] == accepted["operation_id"])
    selected = write(client, prefix + "/plan-selection", {"expected_row_version": root["row_version"],
        "expected_plan_id": None, "selected_version_id": version["id"]})
    generation = write(client, prefix + "/generations", {"expected_row_version": selected["row_version"],
        "plan_version_id": version["id"], "language": "zh"})
    finish(generation["items"][0]["operation"]["id"], content)
    round_path = prefix + f"/generations/{generation['id']}"
    composite = client.get(round_path).json()["items"][0]["composite"]
    assert composite and composite["width"] == composite["height"] == 2048
    return root["id"], composite


@pytest.fixture
def export_pg_client():
    settings = get_settings()
    if not (os.environ.get("PF_RUNTIME_CONTRACT") or os.environ.get("M101_MANIFEST")):
        pytest.skip("requires an isolated registered runtime")
    assert settings.execution_stub_only and settings.image_set_real_request_limit == 0
    assert get_engine().dialect.name == "postgresql"
    with TestClient(create_app()) as client:
        logged_in = client.post("/api/auth/verified-session", json={"admin_key": settings.admin_access_key})
        assert logged_in.status_code == 200
        yield client


def test_postgres_exports_concurrent_cache_immutable_provenance_and_downloads(export_pg_client):
    client = export_pg_client
    root, composite = seed_source(client)
    prefix = f"/api/image-sets/{root}/composites/{composite['id']}/exports"
    with get_session_factory()() as session:
        calls = session.scalar(select(func.count()).select_from(ModelCall))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: write(client, prefix, {"spec_ids": [800, 1200]}), range(2)))
    assert results[0] == results[1]
    files = [row["file"] for row in results[0]["variants"]]
    assert all(files)
    for file in files:
        assert client.get(file["preview_url"]).content == client.get(file["download_url"]).content
    assert client.get(composite["download_url"]).status_code == 200
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(ModelCall)) == calls
        assert session.scalar(select(func.count()).select_from(ImageSetExportVariant).where(
            ImageSetExportVariant.composite_id == composite["id"],
        )) == 2
        ids = {"id": files[0]["id"], "composite": composite["id"]}
        statements = [
            "UPDATE image_set_export_variants SET spec_id=1200 WHERE id=:id",
            "DELETE FROM image_set_export_variants WHERE id=:id",
            "UPDATE composite_download_events SET byte_size=1 WHERE export_variant_id=:id",
            "INSERT INTO composite_download_events (id,created_at,composite_id,actor_label,sha256,byte_size,"
            "export_variant_id,transfer_id) VALUES (gen_random_uuid(),now(),:composite,'test',repeat('0',64),10,"
            ":id,gen_random_uuid())",
            "INSERT INTO image_set_export_variants SELECT gen_random_uuid(), created_at, image_set_id, composite_id,"
            "source_artifact_id, repeat('0',64), spec_id, width, height, repeat('1',64), storage_path,sha256,byte_size "
            "FROM image_set_export_variants WHERE id=:id",
        ]
        for statement in statements:
            with pytest.raises(DBAPIError), session.begin_nested():
                session.execute(text(statement), ids)
