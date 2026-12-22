from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from fastapi.testclient import TestClient
from helpers import _login
from sqlalchemy.orm import Session

from alembic import command
from productflow_backend.config import get_settings
from productflow_backend.domain.enums import ImageSessionAssetKind
from productflow_backend.infrastructure.db.models import ImageGalleryEntry, ImageSession, ImageSessionAsset
from productflow_backend.presentation.api import create_app


@pytest.fixture()
def gallery_client(configured_env: Path, db_session):
    parent = ImageSession(title="SKU 整理")
    db_session.add(parent)
    db_session.flush()
    for index in range(3):
        asset = ImageSessionAsset(
            id=f"asset-{index}", session_id=parent.id, kind=ImageSessionAssetKind.GENERATED_IMAGE,
            original_filename=f"sample-{index}.png", mime_type="image/png", storage_path=f"sku/{index}.png",
        )
        db_session.add(asset)
        db_session.flush()
        db_session.add(ImageGalleryEntry(
            id=f"entry-{index}", image_session_asset_id=asset.id,
            created_at=datetime(2026, 12, index + 1, 10, tzinfo=UTC),
        ))
    db_session.commit()
    client = TestClient(create_app())
    _login(client)
    return client


def update(client, ids, sku, version=1):
    return client.patch("/api/gallery/sku", json={
        "items": [{"id": item, "row_version": version} for item in ids], "sku": sku,
    })


def test_sku_bind_rebind_unbind_preserves_source_and_saved_time(gallery_client, db_session):
    client = gallery_client
    original = {entry["id"]: entry for entry in client.get("/api/gallery").json()["items"]}
    assert all(entry["sku"] is None and entry["row_version"] == 1 for entry in original.values())
    response = update(client, ["entry-0", "entry-1"], "  0007-a  ")
    assert response.status_code == 200
    assert all(entry["sku"] == "0007-a" and entry["row_version"] == 2 for entry in response.json()["items"])
    for entry in response.json()["items"]:
        before = original[entry["id"]]
        assert entry["created_at"] == before["created_at"]
        assert entry["image"] == before["image"]
        assert entry["image_session_id"] == before["image_session_id"]
    assert client.get("/api/gallery/skus").json() == {"items": [{"sku": "0007-a", "count": 2}]}
    assert update(client, ["entry-0"], "OTHER", 2).status_code == 200
    assert update(client, ["entry-0"], None, 3).status_code == 200
    assert update(client, ["entry-1"], None, 2).status_code == 200
    assert client.get("/api/gallery/skus").json() == {"items": []}
    assert db_session.query(ImageSessionAsset).count() == 3
    assert db_session.query(ImageGalleryEntry).count() == 3


def test_repeated_gallery_save_preserves_sku_and_version(gallery_client):
    client = gallery_client
    bound = update(client, ["entry-0"], "SKU-001").json()["items"][0]
    saved = client.post("/api/gallery", json={"image_session_asset_id": "asset-0"})
    assert saved.status_code == 200
    assert saved.json() == bound


def test_sku_search_is_literal_case_insensitive_and_intersects_saved_dates(gallery_client):
    client = gallery_client
    assert update(client, ["entry-0", "entry-1"], "Ab_10%").status_code == 200
    assert update(client, ["entry-2"], "abX10x").status_code == 200
    response = client.get("/api/gallery", params={"sku_query": "  b_10%  "})
    assert [entry["id"] for entry in response.json()["items"]] == ["entry-1", "entry-0"]
    combined = client.get("/api/gallery", params={
        "sku_query": "AB_", "start_date": "2026-12-02", "end_date": "2026-12-02",
    })
    assert [entry["id"] for entry in combined.json()["items"]] == ["entry-1"]
    assert len(client.get("/api/gallery", params={"sku_query": " "}).json()["items"]) == 3
    assert client.get("/api/gallery", params={"sku_query": "missing"}).json() == {"items": []}
    assert update(client, ["entry-2"], "ab_10%", 2).status_code == 200
    assert client.get("/api/gallery/skus").json() == {"items": [
        {"sku": "Ab_10%", "count": 2}, {"sku": "ab_10%", "count": 1},
    ]}


@pytest.mark.parametrize(("ids", "status"), [(["entry-0", "missing"], 404), (["entry-0", "entry-1"], 409)])
def test_batch_rolls_back_prior_updates_on_missing_or_stale_entry(gallery_client, ids, status):
    client = gallery_client
    assert update(client, ["entry-1"], "EXISTING").status_code == 200
    before = client.get("/api/gallery").json()
    assert update(client, ids, "NEW").status_code == status
    assert client.get("/api/gallery").json() == before


@pytest.mark.parametrize(("payload", "status"), [
    ({"items": [], "sku": "A"}, 422),
    ({"items": [{"id": "entry-0", "row_version": 0}], "sku": "A"}, 422),
    ({"items": [{"id": "entry-0", "row_version": True}], "sku": "A"}, 422),
    ({"items": [{"id": "entry-0", "row_version": 1}]}, 422),
    ({"items": [{"id": "entry-0", "row_version": 1}] * 2, "sku": "A"}, 400),
    ({"items": [{"id": "entry-0", "row_version": 1}], "sku": "  "}, 400),
    ({"items": [{"id": "entry-0", "row_version": 1}], "sku": "a" * 161}, 400),
    ({"items": [{"id": str(i), "row_version": 1} for i in range(501)], "sku": "A"}, 422),
])
def test_invalid_sku_batch_is_rejected_without_changes(gallery_client, payload, status):
    client = gallery_client
    before = client.get("/api/gallery").json()
    assert client.patch("/api/gallery/sku", json=payload).status_code == status
    assert client.get("/api/gallery").json() == before


def test_sku_endpoints_require_existing_auth(configured_env: Path):
    client = TestClient(create_app())
    assert client.get("/api/gallery/skus").status_code == 401
    assert client.get("/api/gallery", params={"sku_query": "A"}).status_code == 401
    assert update(client, ["entry-0"], "A").status_code == 401


def test_gallery_sku_migration_preserves_historical_rows(configured_env, tmp_path, monkeypatch):
    # Alembic's CLI logging setup disables existing loggers; keep this in-process test isolated.
    monkeypatch.setattr("logging.config.fileConfig", lambda *_args, **_kwargs: None)
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("ADMIN_ACCESS_KEY", "test-gallery-migration")
    monkeypatch.setenv("SESSION_SECRET", "test-gallery-migration-session")
    get_settings.cache_clear()
    backend = Path(__file__).resolve().parents[1]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))
    command.upgrade(config, "20261203_0043")
    engine = sa.create_engine(url)
    saved_at = datetime(2026, 12, 1, 4, tzinfo=UTC)
    with Session(engine) as session:
        parent = ImageSession(id="legacy-session", title="已有画廊")
        session.add(parent)
        session.flush()
        session.add(ImageSessionAsset(
            id="legacy-asset", session_id=parent.id, kind=ImageSessionAssetKind.GENERATED_IMAGE,
            original_filename="legacy.png", mime_type="image/png", storage_path="existing/legacy.png",
        ))
        session.commit()
    table = sa.Table("image_gallery_entries", sa.MetaData(), autoload_with=engine)
    with engine.begin() as connection:
        connection.execute(table.insert().values(id="legacy-entry", image_session_asset_id="legacy-asset",
                                                created_at=saved_at))
        before = dict(connection.execute(sa.select(table)).mappings().one())
    engine.dispose()
    command.upgrade(config, "20261203_0044")
    assert sa.inspect(engine).has_table("image_set_export_variants")
    assert "sku" not in {column["name"] for column in sa.inspect(engine).get_columns("image_gallery_entries")}
    command.upgrade(config, "20261204_0045")
    table = sa.Table("image_gallery_entries", sa.MetaData(), autoload_with=engine)
    with engine.connect() as connection:
        after = dict(connection.execute(sa.select(table)).mappings().one())
        assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == "20261204_0045"
    assert after == {**before, "sku": None, "row_version": 1}
    for values in ({"sku": ""}, {"sku": "x" * 161}, {"sku": " A "}, {"row_version": 0}):
        with pytest.raises(sa.exc.IntegrityError), engine.begin() as connection:
            connection.execute(table.update().values(**values))
    command.downgrade(config, "20261203_0044")
    assert sa.inspect(engine).has_table("image_set_export_variants")
    assert {"export_variant_id", "transfer_id"}.issubset(
        column["name"] for column in sa.inspect(engine).get_columns("composite_download_events")
    )
    table = sa.Table("image_gallery_entries", sa.MetaData(), autoload_with=engine)
    with engine.connect() as connection:
        assert dict(connection.execute(sa.select(table)).mappings().one()) == before
        assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == "20261203_0044"
    engine.dispose()
    get_settings.cache_clear()
