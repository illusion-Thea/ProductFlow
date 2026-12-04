from __future__ import annotations

import asyncio
import io
from uuid import UUID

import pytest
from PIL import Image
from sqlalchemy import func, select
from test_composition_rendering import render_input as render_input
from test_image_set_analysis import client as client
from test_image_set_analysis import count_calls, ready, run_local, stages
from test_image_set_planning import current, plan, save, update
from test_image_sets import headers

from productflow_backend.application.composition.execution import execute_compose
from productflow_backend.application.execution.dispatch import execute_stage
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation
from productflow_backend.infrastructure.db.image_set_generation_models import (
    CompositeDownloadEvent,
    CompositeDownloadState,
)
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.presentation.routes.image_set_generation import download_composite


@pytest.fixture
def generation_ready(client, render_input, tmp_path, monkeypatch):
    _, _, font = render_input
    path = tmp_path / "synthetic.ttf"
    path.write_bytes(font)
    monkeypatch.setenv("POSTER_FONT_PATH", str(path))
    get_settings.cache_clear()
    root = ready(client)
    draft = root["draft"]
    draft["groups"] = {"main": True, "detail": False}
    for kind, value in draft["types"].items():
        value.update(enabled=kind in {"selling", "white"}, count=1)
    draft["sizes"]["main"].update(width=800, height=800)
    root = update(client, root, **draft)
    layout = {"x": 80, "y": 580, "box_width": 640, "box_height": 160, "font_size": 32}
    saved = save(client, root, [
        {"kind": kind, "number": 1, "purpose": "有依据的商品视角", "copy": "Hello" if kind == "selling" else "",
         "prompt": "只展示商品原图可见视角，不画营销文字。", "layout": layout}
        for kind in ("selling", "white")
    ])
    assert saved.status_code == 200, saved.text
    return current(client, root)


def start(client, root, **kwargs):
    version = plan(client, root)["version"]
    return client.post(f"/api/image-sets/{root['id']}/generations", headers=kwargs.pop("headers", headers()), json={
        "expected_row_version": root["row_version"], "plan_version_id": version["id"], "language": "zh", **kwargs,
    })


def round_detail(client, root, generation):
    response = client.get(f"/api/image-sets/{root['id']}/generations/{generation['id']}")
    assert response.status_code == 200, response.text
    return response.json()


def finish_image(operation_id, transport=None):
    settings = get_settings()
    for stage in stages(operation_id, "model_image"):
        execute_stage(stage.id, stage.schedule_generation, settings.execution_environment_id,
                      settings.execution_release_id, transport)
    run_local(operation_id)
    for stage in stages(operation_id, "local_compose"):
        execute_compose(stage.id, stage.schedule_generation)
    run_local(operation_id)


def test_confirmation_is_async_replay_safe_and_next_draft_does_not_change_inputs(client, generation_ready):
    root = generation_ready
    key = headers()
    response = start(client, root, headers=key)
    assert response.status_code == 202, response.text
    generation = response.json()
    assert len(generation["items"]) == 2 and count_calls() == 0
    assert start(client, root, headers=key).json() == generation
    assert start(client, current(client, root)).status_code == 409
    newer = current(client, root)
    newer = update(client, newer, info={**newer["draft"]["info"], "name": "下一稿"})
    for item in generation["items"]:
        finish_image(item["operation"]["id"])
        finish_image(item["operation"]["id"])
    assert count_calls() == 2
    result = round_detail(client, root, generation)
    assert result["state"] == "finished"
    assert all(item["operation"]["state"] == "succeeded" for item in result["items"])
    assert all(item["composite"] is not None for item in result["items"])
    assert current(client, root)["row_version"] == newer["row_version"]
    with get_session_factory()() as session:
        operations = session.scalars(select(ExecutionOperation).where(
            ExecutionOperation.image_set_generation_id == generation["id"],
        )).all()
        assert len({operation.input_snapshot_json["assets"][0]["normalized_sha256"] for operation in operations}) == 1
        assert all(operation.input_snapshot_json["composition"]["copy"] in {"Hello", ""} for operation in operations)
        assert all(operation.input_snapshot_json["provider"]["n"] == 1 for operation in operations)


def test_flattened_preview_download_empty_copy_and_completed_transfer_marker(client, generation_ready):
    root = generation_ready
    response = start(client, root)
    assert response.status_code == 202, response.text
    generation = response.json()
    for item in generation["items"]:
        finish_image(item["operation"]["id"])
    result = round_detail(client, root, generation)
    for index, item in enumerate(result["items"]):
        composite = item["composite"]
        preview = client.get(composite["preview_url"])
        assert preview.status_code == 200
        with Image.open(io.BytesIO(preview.content)) as image:
            assert image.size == (800, 800)
        with get_session_factory()() as session:
            assert session.scalar(select(func.count()).select_from(CompositeDownloadEvent)) == index
        downloaded = client.get(composite["download_url"])
        assert downloaded.status_code == 200 and downloaded.content == preview.content
        assert downloaded.headers["X-Image-Sha256"] == composite["sha256"]
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(CompositeDownloadEvent)) == 2
        assert session.scalar(select(func.count()).select_from(CompositeDownloadState)) == 2
    assert next(item for item in result["items"] if item["kind"] == "white")["composite"]["copy"] == ""


def test_interrupted_server_send_is_not_successful_download(client, generation_ready):
    root = generation_ready
    response = start(client, root)
    assert response.status_code == 202, response.text
    generation = response.json()
    finish_image(generation["items"][0]["operation"]["id"])
    composite = round_detail(client, root, generation)["items"][0]["composite"]
    with get_session_factory()() as session:
        response = download_composite(UUID(root["id"]), UUID(composite["id"]), "shared_admin", session)

    async def disconnected(message):
        if message["type"] == "http.response.body":
            raise OSError("disconnected")

    with pytest.raises(OSError, match="disconnected"):
        asyncio.run(response({"type": "http", "method": "GET"}, None, disconnected))
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(CompositeDownloadEvent)) == 0


def test_round_cancel_retains_finished_images_and_allows_explicit_new_round(client, generation_ready):
    root = generation_ready
    response = start(client, root)
    assert response.status_code == 202, response.text
    generation = response.json()
    finish_image(generation["items"][0]["operation"]["id"])
    cancelled = client.post(f"/api/image-sets/{root['id']}/generations/{generation['id']}/cancel", headers=headers(),
                            json={"expected_generation_version": generation["row_version"]})
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["state"] == "cancelled"
    finish_image(generation["items"][1]["operation"]["id"])
    assert count_calls() == 1
    assert round_detail(client, root, generation)["items"][0]["composite"] is not None
    second = start(client, current(client, root))
    assert second.status_code == 202 and second.json()["id"] != generation["id"], second.text
    assert count_calls() == 1


def test_edit_copy_size_position_reuses_base_without_model_calls(client, generation_ready):
    root = generation_ready
    response = start(client, root)
    assert response.status_code == 202, response.text
    generation = response.json()
    for item in generation["items"]:
        finish_image(item["operation"]["id"])
    result = round_detail(client, root, generation)
    source = next(item for item in result["items"] if item["kind"] == "white")["composite"]
    source_content = client.get(source["preview_url"]).content
    key = headers()
    created = client.post(f"/api/image-sets/{root['id']}/composites/{source['id']}/edit", headers=key)
    assert created.status_code == 201, created.text
    draft = created.json()
    prefix = f"/api/image-sets/{root['id']}/compositions/{draft['id']}"
    body = {"expected_draft_version": draft["row_version"], "copy": "中文 Hello",
            "layout": {**draft["layout"], "x": 100, "y": 100, "font_size": 48}}
    preview = client.post(prefix + "/preview", json=body)
    assert preview.status_code == 200 and preview.content != source_content, preview.text[:150]
    assert count_calls() == 2
    saved = client.patch(prefix, headers=headers(), json=body)
    assert saved.status_code == 200, saved.text
    assert client.patch(prefix, headers=headers(), json=body).status_code == 409
    draft = saved.json()
    checked = client.post(prefix + "/preflight", headers=headers(),
                          json={"expected_draft_version": draft["row_version"]})
    assert checked.status_code == 200 and checked.json()["preflight"]["ready"], checked.text
    confirm_body = {"expected_draft_version": draft["row_version"], "language": draft["language"],
                    "input_sha256": checked.json()["input_sha256"]}
    key = headers()
    confirmed = client.post(prefix + "/confirm", headers=key, json=confirm_body)
    assert confirmed.status_code == 202, confirmed.text
    assert client.post(prefix + "/confirm", headers=key, json=confirm_body).json() == confirmed.json()
    operation = confirmed.json()["operation_id"]
    assert not stages(operation, "model_image") and not stages(operation, "model_text")
    finish_image(operation)
    assert count_calls() == 2
    updated = round_detail(client, root, generation)
    composite = next(item for item in updated["items"] if item["kind"] == "white")["composite"]
    assert composite["id"] != source["id"] and composite["version_no"] == source["version_no"] + 1
    assert client.get(composite["preview_url"]).content == preview.content
    assert client.get(source["preview_url"]).content == source_content
