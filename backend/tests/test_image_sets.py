from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from random import Random
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from productflow_backend.application.image_sets.analysis import asset_snapshot
from productflow_backend.domain.image_sets import ImageSetDraft
from productflow_backend.infrastructure.db.image_set_models import ImageSetAsset
from productflow_backend.infrastructure.db.models import AppSetting
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.storage import LocalStorage
from productflow_backend.infrastructure.text.image_set_analysis import read_analysis_images
from productflow_backend.presentation.api import create_app


def headers(key: str | None = None) -> dict[str, str]:
    return {"Idempotency-Key": key or str(uuid4())}


def png(width: int = 32, height: int = 48) -> bytes:
    stream = BytesIO()
    Image.new("RGB", (width, height), "red").save(stream, format="PNG")
    return stream.getvalue()


@pytest.fixture()
def client(configured_env: Path):
    with TestClient(create_app()) as value:
        assert (
            value.post(
                "/api/auth/verified-session",
                json={"admin_key": "super-secret-access-key"},
            ).status_code
            == 200
        )
        yield value


def create(client: TestClient, **overrides) -> dict:
    result = client.post("/api/image-sets", json=overrides, headers=headers())
    assert result.status_code == 201, result.text
    return result.json()


def upload(client: TestClient, root: dict, files: list[tuple[str, bytes, str]] | None = None, **kwargs):
    return client.post(
        f"/api/image-sets/{root['id']}/assets",
        headers=kwargs.pop("headers", headers()),
        data={"expected_row_version": root["row_version"], **kwargs},
        files=[("images", value) for value in (files or [("sample.png", png(), "image/png")])],
    )


def test_verified_login_cannot_be_bypassed_in_public_mode(configured_env: Path, monkeypatch):
    monkeypatch.setenv("ADMIN_ACCESS_REQUIRED", "false")
    from productflow_backend.config import get_settings

    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        assert client.get("/api/auth/session").json()["authenticated"] is True
        assert client.get("/api/image-sets").status_code == 401
        client.post("/api/auth/session", json={"admin_key": "super-secret-access-key"})
        assert client.get("/api/auth/verified-session").json()["authenticated"] is False
        assert client.post("/api/image-sets", json={}, headers=headers()).status_code == 401
        assert client.post("/api/auth/verified-session", json={"admin_key": "wrong"}).status_code == 401
        assert (
            client.post("/api/auth/verified-session", json={"admin_key": "super-secret-access-key"}).status_code == 200
        )
        root = create(client)
        assert client.get(f"/api/image-sets/{root['id']}").status_code == 200
        client.delete("/api/auth/session")
        assert client.get(f"/api/image-sets/{root['id']}").status_code == 401


def test_draft_roundtrip_idempotency_and_stale_update(client: TestClient):
    key = headers()
    draft = ImageSetDraft().model_dump()
    draft["product_info_text"] = "用户已输入的商品"
    draft["language"] = "ms"
    draft["sizes"]["detail"] = {"width": 1536, "height": 2048, "ratio": "3:4", "locked": False}
    payload = {"draft": draft}
    first = client.post("/api/image-sets", json=payload, headers=key)
    assert first.status_code == 201
    assert client.post("/api/image-sets", json=payload, headers=key).json() == first.json()
    assert client.post("/api/image-sets", json={}, headers=key).status_code == 409
    root = first.json()
    draft["product_info_text"] += "\n手工输入，不能自动确认事实"
    payload = {"draft": draft, "expected_row_version": 1}
    saved = client.patch(f"/api/image-sets/{root['id']}", json=payload, headers=headers())
    assert saved.status_code == 200, saved.text
    assert saved.json()["draft_revision"] == 2
    assert client.get(f"/api/image-sets/{root['id']}").json()["draft"] == draft
    assert client.patch(f"/api/image-sets/{root['id']}", json=payload, headers=headers()).status_code == 409
    assert client.get("/api/image-sets").json()["total"] == 1
    assert client.post("/api/image-sets", json={}).status_code == 422


@pytest.mark.parametrize(
    "change",
    [
        {"sizes": {"main": {"width": 513}}},
        {"sizes": {"main": {"width": True}}},
        {"sizes": {"main": {"width": 4096}}},
        {"types": {"detail": {"count": 11, "enabled": False}}},
        {"types": {"detail": {"count": 10}}},
        {"info": {"unknown_field": "禁止隐式忽略"}},
    ],
)
def test_invalid_draft_rejected_without_normalizing(client: TestClient, change: dict):
    response = client.post("/api/image-sets", json={"draft": change}, headers=headers())
    assert response.status_code in {400, 422}
    assert client.get("/api/image-sets").json()["total"] == 0


def test_empty_plan_and_configured_info_limit(client: TestClient, monkeypatch):
    root = create(client, draft={"groups": {"main": False, "detail": False}})
    assert root["draft"]["groups"] == {"main": False, "detail": False}
    monkeypatch.setenv("IMAGE_SET_INFO_MAX_LENGTH", "5")
    from productflow_backend.config import get_settings

    get_settings.cache_clear()
    assert (
        client.post("/api/image-sets", json={"draft": {"info": {"name": "123456"}}}, headers=headers()).status_code
        == 400
    )
    assert client.get("/api/settings/runtime").json()["image_set_info_max_length"] == 5


def test_assets_replacement_removal_cross_root_and_replay(client: TestClient):
    root = create(client)
    key = headers()
    files = [(f"{i}.png", png(32 + i, 48), "image/png") for i in range(3)]
    saved = upload(client, root, files, headers=key)
    assert saved.status_code == 200, saved.text
    assert upload(client, root, files, headers=key).json() == saved.json()
    root = saved.json()
    original = root["assets"][0]
    replaced = upload(client, root, replace_asset_id=original["id"])
    assert replaced.status_code == 200, replaced.text
    root = replaced.json()
    assert root["assets"][0]["id"] != original["id"]
    assert client.get(original["preview_url"]).status_code == 200  # Evidence retained for history.
    other = create(client)
    assert upload(client, other, replace_asset_id=original["id"]).status_code == 404
    assert client.get(f"/api/image-sets/{other['id']}/assets/{original['id']}/preview").status_code == 404
    removed = client.request(
        "DELETE",
        f"/api/image-sets/{root['id']}/assets/{root['assets'][0]['id']}",
        json={"expected_row_version": root["row_version"]},
        headers=headers(),
    )
    assert removed.status_code == 200, removed.text
    root = removed.json()
    assert [a["filename"] for a in root["assets"]] == ["1.png", "2.png"]
    assert [a["position"] for a in root["assets"]] == [0, 1]
    assert client.get(f"/api/image-sets/{root['id']}").json()["assets"] == root["assets"]
    assert upload(client, root, [("x.png", png(), "image/png")] * 5).status_code == 400


def test_upload_actual_format_animation_and_exif(client: TestClient):
    root = create(client)
    assert upload(client, root, [("wrong.jpg", png(), "image/jpeg")]).status_code == 400
    assert upload(client, root, [("empty.png", b"", "image/png")]).status_code == 400
    animation = BytesIO()
    Image.new("RGB", (32, 48), "red").save(
        animation, format="WEBP", save_all=True, append_images=[Image.new("RGB", (32, 48), "blue")]
    )
    assert upload(client, root, [("movie.webp", animation.getvalue(), "image/webp")]).status_code == 400
    stream = BytesIO()
    image = Image.new("RGB", (32, 48), "red")
    exif = image.getexif()
    exif[274] = 6
    image.save(stream, format="JPEG", exif=exif)
    result = upload(client, root, [("rotated.jpg", stream.getvalue(), "image/jpeg")])
    assert result.status_code == 200, result.text
    asset = result.json()["assets"][0]
    assert (asset["width"], asset["height"]) == (48, 32)
    assert (asset["original_width"], asset["original_height"]) == (32, 48)
    assert asset["byte_size"] == len(stream.getvalue()) and asset["resized"] is False
    with get_session_factory()() as session:
        record = session.scalar(select(ImageSetAsset).where(ImageSetAsset.id == asset["id"]))
        assert LocalStorage().resolve(record.original_path).read_bytes() == stream.getvalue()
        assert asset["processed_byte_size"] == len(LocalStorage().resolve(record.normalized_path).read_bytes())
    with Image.open(BytesIO(client.get(asset["preview_url"]).content)) as preview:
        assert preview.size == (48, 32) and not preview.getexif()


def test_retired_raw_byte_setting_is_ignored_and_other_upload_limits_still_apply(client: TestClient, monkeypatch):
    from productflow_backend.config import get_settings

    monkeypatch.setenv("IMAGE_SET_UPLOAD_MAX_BYTES", "10")
    monkeypatch.setenv("UPLOAD_MAX_IMAGE_BYTES", "10")
    get_settings.cache_clear()
    with get_session_factory()() as session:
        session.add(AppSetting(key="image_set_upload_max_bytes", value="10"))
        session.commit()
    assert "image_set_upload_max_bytes" not in client.get("/api/settings/runtime").json()
    assert upload(client, create(client)).status_code == 200
    result = client.post("/api/products", data={"name": "其他模块"},
                         files={"image": ("photo.png", png(), "image/png")})
    assert result.status_code == 413
    with get_session_factory()() as session:
        assert session.get(AppSetting, "image_set_upload_max_bytes").value == "10"


@pytest.mark.parametrize("size", [(4188, 4096), (10000, 8000)])
def test_high_resolution_original_keeps_all_pixels_when_png_fits(client: TestClient, size: tuple[int, int]):
    content = png(*size)
    assert len(content) < 10 * 1024 * 1024 and size[0] * size[1] > 16_000_000
    result = upload(client, create(client), [("high-resolution.png", content, "image/png")])
    assert result.status_code == 200, result.text
    asset = result.json()["assets"][0]
    assert (asset["width"], asset["height"]) == (asset["original_width"], asset["original_height"]) == size
    assert asset["resized"] is False and asset["processed_byte_size"] <= 10 * 1024 * 1024
    with get_session_factory()() as session:
        row = session.get(ImageSetAsset, asset["id"])
        storage = LocalStorage()
        assert storage.resolve(row.original_path).read_bytes() == content
        assert row.original_sha256 == sha256(content).hexdigest()
        working = storage.resolve(row.normalized_path).read_bytes()
    assert client.get(asset["preview_url"]).content == working
    with Image.open(BytesIO(working)) as processed:
        assert processed.size == size and processed.format == "PNG"
        assert processed.getpixel((size[0] - 1, size[1] - 1)) == (255, 0, 0)


def test_image_set_pixel_limit_is_independent_and_enforced(client: TestClient, monkeypatch):
    from productflow_backend.config import get_settings

    monkeypatch.setenv("UPLOAD_MAX_PIXELS", "100")
    monkeypatch.setenv("IMAGE_SET_UPLOAD_MAX_PIXELS", "200")
    get_settings.cache_clear()
    runtime = client.get("/api/settings/runtime").json()
    assert runtime["upload_max_pixels"] == 100
    assert runtime["image_set_upload_max_pixels"] == 200
    accepted = png(20, 10)
    assert upload(client, create(client), [("exact.png", accepted, "image/png")]).status_code == 200
    root = create(client)
    rejected = upload(client, root, [("over.png", png(20, 11), "image/png")])
    assert rejected.status_code == 400
    assert "20 × 11" in rejected.json()["detail"]
    assert client.get(f"/api/image-sets/{root['id']}").json()["assets"] == []
    unrelated = client.post("/api/products", data={"name": "其他模块"},
                            files={"image": ("photo.png", accepted, "image/png")})
    assert unrelated.status_code == 400 and "像素" in unrelated.json()["detail"]


def test_storage_failure_does_not_commit_assets(client: TestClient, monkeypatch):
    root = create(client)

    def fail(*args, **kwargs):
        raise OSError("storage unavailable")

    monkeypatch.setattr(LocalStorage, "save_execution_bytes", fail)
    with pytest.raises(OSError, match="storage unavailable"):
        upload(client, root)
    saved = client.get(f"/api/image-sets/{root['id']}").json()
    assert saved["row_version"] == 1 and saved["assets"] == []


@pytest.mark.parametrize("image_format,size", [("JPEG", (2400, 1800)), ("PNG", (3200, 2800))])
def test_final_working_png_is_bounded_and_shared_by_preview_and_analysis(
    client: TestClient, image_format: str, size: tuple[int, int],
):
    original = BytesIO()
    with Image.frombytes("RGB", size, Random(18).randbytes(size[0] * size[1] * 3)) as image:
        image.save(original, format=image_format, quality=90, subsampling=0, compress_level=0)
    content = original.getvalue()
    if image_format == "JPEG":
        assert len(content) < 10 * 1024 * 1024
    else:
        assert len(content) > 25 * 1024 * 1024
    expanded = BytesIO()
    with Image.open(BytesIO(content)) as image:
        image.save(expanded, format="PNG", optimize=True)
    assert len(expanded.getvalue()) > 10 * 1024 * 1024
    result = upload(client, create(client), [("large-photo." + image_format.lower(), content,
                                            "image/" + image_format.lower())])
    assert result.status_code == 200, result.text
    asset = result.json()["assets"][0]
    assert asset["resized"] is True and asset["processed_byte_size"] <= 10 * 1024 * 1024
    assert asset["byte_size"] == len(content)
    assert (asset["original_width"], asset["original_height"]) == size
    assert abs(asset["width"] / asset["height"] - size[0] / size[1]) < 0.002
    with get_session_factory()() as session:
        row = session.get(ImageSetAsset, asset["id"])
        storage = LocalStorage()
        assert storage.resolve(row.original_path).read_bytes() == content
        assert row.original_sha256 == sha256(content).hexdigest()
        working = storage.resolve(row.normalized_path).read_bytes()
        assert len(working) == asset["processed_byte_size"]
        assert sha256(working).hexdigest() == row.normalized_sha256
        assert read_analysis_images({"provider": {"limits": {
            "image_input_max_count": 6, "image_input_max_bytes": 10 * 1024 * 1024,
            "image_request_max_bytes": 50 * 1024 * 1024,
        }}, "assets": [asset_snapshot(row)]}) == [working]
    assert client.get(asset["preview_url"]).content == working
