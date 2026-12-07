from __future__ import annotations

import asyncio
import hashlib
import io
from uuid import UUID
from zipfile import ZipFile

import pytest
from PIL import Image
from sqlalchemy import func, select
from test_image_set_analysis import client as client
from test_image_set_analysis import count_calls
from test_image_set_generation import finish_image, round_detail, start
from test_image_set_planning import complete, current, plan
from test_image_sets import create, headers, png, upload

from productflow_backend.application.execution.ports import TransportResult
from productflow_backend.application.image_sets import exports
from productflow_backend.domain.image_set_exports import ImageSetExportError
from productflow_backend.infrastructure.db.image_set_export_models import ImageSetExportVariant
from productflow_backend.infrastructure.db.image_set_generation_models import CompositeDownloadEvent
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.image.exports import resize_export
from productflow_backend.infrastructure.storage import LocalStorage
from productflow_backend.presentation.routes.image_set_exports import download_exports_zip


@pytest.fixture
def export_source(client, request):
    dimensions = getattr(request, "param", (2048, 2048))
    root = create(
        client,
        draft={
            "info": {"name": "本地导出测试"},
            "groups": {"main": True, "detail": False},
            "types": {
                kind: {"enabled": kind == "selling", "count": 1} for kind in ("selling", "scene", "white", "detail")
            },
        },
    )
    root = upload(client, root, [("master.png", png(*dimensions), "image/png")]).json()
    complete(client, root)
    root = current(client, root)
    generation = start(client, root).json()

    class LocalImage:
        def send(self, permit):
            return TransportResult("mock-local-export-source", png(*dimensions), "image/png")

    finish_image(generation["items"][0]["operation"]["id"], LocalImage())
    composite = round_detail(client, root, generation)["items"][0]["composite"]
    assert composite and (composite["width"], composite["height"]) == dimensions
    return root, composite, f"/api/image-sets/{root['id']}/composites/{composite['id']}/exports"


def prepare(client, path, sizes, key=None):
    result = client.post(path, json={"spec_ids": sizes}, headers=key or headers())
    assert result.status_code == 200, result.text
    return result.json()


def event_count():
    with get_session_factory()() as session:
        return session.scalar(select(func.count()).select_from(CompositeDownloadEvent))


def test_exact_independent_outputs_replay_preview_download_and_zip(client, export_source, monkeypatch):
    root, source, path = export_source
    before_root, before_plan, calls = current(client, root), plan(client, root), count_calls()
    original = client.get(source["preview_url"]).content
    key = headers()
    first = prepare(client, path, [800], key)
    assert [v["status"] for v in first["variants"]] == ["ready", "not_prepared"]
    assert prepare(client, path, [800], key) == first
    assert client.post(path, json={"spec_ids": [1200]}, headers=key).status_code == 409
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(ImageSetExportVariant)) == 1
    small = first["variants"][0]["file"]
    preview = client.get(small["preview_url"])
    assert event_count() == 0
    assert Image.open(io.BytesIO(preview.content)).size == (800, 800)
    assert client.get(small["download_url"]).content == preview.content
    assert event_count() == 1
    second = prepare(client, path, [1200])
    large = second["variants"][1]["file"]
    large_bytes = client.get(large["preview_url"]).content
    assert Image.open(io.BytesIO(large_bytes)).size == (1200, 1200)
    archive = client.get(path + "/download.zip", params=[("variant_id", small["id"]), ("variant_id", large["id"])])
    assert archive.status_code == 200
    with ZipFile(io.BytesIO(archive.content)) as bundle:
        assert set(bundle.namelist()) == {small["filename"], large["filename"]}
        assert bundle.read(small["filename"]) == preview.content
        assert bundle.read(large["filename"]) == large_bytes
    assert event_count() == 3
    with get_session_factory()() as session:
        records = session.scalars(select(CompositeDownloadEvent)).all()
        assert all(row.export_variant_id and row.transfer_id for row in records)
        assert {row.sha256 for row in records} == {small["sha256"], large["sha256"]}
    monkeypatch.setattr(exports, "resize_export", lambda *a: pytest.fail("cached files must not be resized"))
    assert prepare(client, path, [800, 1200]) == second
    assert client.get(source["preview_url"]).content == original
    assert hashlib.sha256(original).hexdigest() == source["sha256"]
    assert current(client, root) == before_root and plan(client, root) == before_plan
    assert count_calls() == calls


def test_missing_file_local_recovery_corrupt_cache_and_partial_failure(client, export_source, monkeypatch):
    _, _, path = export_source
    calls = count_calls()
    resize = exports.resize_export

    def partial(content, size, source_size):
        if size == 1200:
            raise ImageSetExportError("模拟本地保存失败")
        return resize(content, size, source_size)

    monkeypatch.setattr(exports, "resize_export", partial)
    result = prepare(client, path, [800, 1200])
    assert [row["status"] for row in result["variants"]] == ["ready", "failed"]
    assert client.get(result["variants"][0]["file"]["download_url"]).status_code == 200
    monkeypatch.setattr(exports, "resize_export", resize)
    assert prepare(client, path, [1200])["variants"][1]["status"] == "ready"
    with get_session_factory()() as session:
        row = session.scalar(select(ImageSetExportVariant).where(ImageSetExportVariant.spec_id == 800))
        file_id, file_path = row.id, LocalStorage().resolve(row.storage_path)
    file_path.unlink()
    assert client.get(path).json()["variants"][0]["status"] == "failed"
    repaired = prepare(client, path, [800])
    assert repaired["variants"][0]["file"]["id"] == file_id
    file_path.unlink()
    monkeypatch.setattr(exports, "resize_export", lambda *args: b"changed transform bytes")
    assert prepare(client, path, [800])["variants"][0]["status"] == "failed"
    assert not file_path.exists()
    monkeypatch.setattr(exports, "resize_export", resize)
    assert prepare(client, path, [800])["variants"][0]["file"]["id"] == file_id
    file_path.write_bytes(b"corrupt")
    assert prepare(client, path, [800])["variants"][0]["status"] == "failed"
    assert count_calls() == calls


@pytest.mark.parametrize(
    "export_source, statuses",
    [
        ((1024, 1024), ["ready", "unavailable"]),
        ((800, 1200), ["unavailable", "unavailable"]),
    ],
    indirect=["export_source"],
)
def test_actual_dimensions_no_crop_stretch_or_upscale(client, export_source, statuses):
    _, _, path = export_source
    result = prepare(client, path, [800, 1200])
    assert [row["status"] for row in result["variants"]] == statuses


def test_zip_complete_callback_is_atomic_idempotent_and_interrupt_safe(client, export_source):
    root, composite, path = export_source
    variants = prepare(client, path, [800, 1200])["variants"]
    with get_session_factory()() as session:
        response = download_exports_zip(
            UUID(root["id"]),
            UUID(composite["id"]),
            [UUID(row["file"]["id"]) for row in variants],
            "shared_admin",
            session,
        )

    async def disconnected(message):
        if message["type"] == "http.response.body":
            raise OSError("disconnected")

    with pytest.raises(OSError, match="disconnected"):
        asyncio.run(response({"type": "http", "method": "GET"}, None, disconnected))
    assert event_count() == 0
    asyncio.run(response.background())
    asyncio.run(response.background())
    assert event_count() == 2


def test_export_validation_auth_and_wrong_root(client, export_source):
    root, composite, path = export_source
    for sizes in ([], [800, 800], [800, 1200, 800], [1024], ["800"], [True]):
        assert client.post(path, json={"spec_ids": sizes}, headers=headers()).status_code == 422
    wrong_root = create(client)
    assert client.get(path.replace(root["id"], wrong_root["id"])).status_code == 404
    file = prepare(client, path, [800])["variants"][0]["file"]
    assert client.get(file["download_url"].replace(root["id"], wrong_root["id"])).status_code == 404
    assert client.get(path + "/download.zip", params=[("variant_id", file["id"])]).status_code == 422
    client.cookies.clear()
    assert client.get(file["download_url"]).status_code == 401
    assert client.get(path).status_code == 401


def test_transform_preserves_alpha_orientation_and_decodes_actual_pixels():
    source = Image.new("RGBA", (1600, 1600), (255, 0, 0, 0))
    source.paste((0, 255, 0, 255), (0, 0, 800, 800))
    exif = source.getexif()
    exif[274] = 3
    stream = io.BytesIO()
    source.save(stream, "PNG", exif=exif)
    result = Image.open(io.BytesIO(resize_export(stream.getvalue(), 800, (1600, 1600))))
    assert result.mode == "RGBA" and result.size == (800, 800)
    assert result.getpixel((700, 700)) == (0, 255, 0, 255) and result.getpixel((100, 100))[3] == 0
    assert result.getexif().get(274, 1) == 1
    for raw, size in ((b"bad", (1600, 1600)), (stream.getvalue(), (2048, 2048))):
        with pytest.raises(ImageSetExportError):
            resize_export(raw, 800, size)
