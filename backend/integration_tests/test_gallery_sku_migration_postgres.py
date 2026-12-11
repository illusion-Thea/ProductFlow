"""Opt-in migration regression on a fresh registered mock database; retain all evidence."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_image_set_migration import history_hashes
from test_image_set_results import completed

from alembic import command
from productflow_backend.config import get_settings
from productflow_backend.domain.enums import ImageSessionAssetKind
from productflow_backend.infrastructure.db.base import new_id, utcnow
from productflow_backend.infrastructure.db.models import ImageSession, ImageSessionAsset
from productflow_backend.presentation.api import create_app


def test_export_then_sku_migration_preserves_postgres_evidence(monkeypatch):
    contract_path = os.environ.get("PF_RUNTIME_CONTRACT")
    if not contract_path:
        pytest.skip("requires a fresh registered mock database and the migrate role")
    contract = json.loads(Path(contract_path).read_text(encoding="utf-8"))
    assert contract["role"] == "migrate" and contract["mock_only"]
    settings = get_settings()
    assert settings.execution_stub_only and settings.image_set_real_request_limit == 0
    assert settings.poster_font_path.is_file(), "Configure the owned fixture's POSTER_FONT_PATH before migrations"
    engine = sa.create_engine(settings.database_url)
    assert engine.dialect.name == "postgresql"
    evidence = Path(contract["run_root"]) / "gallery-sku-chain.json"
    monkeypatch.setattr("logging.config.fileConfig", lambda *_args, **_kwargs: None)
    backend = Path(__file__).resolve().parents[1]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))

    def snapshot():
        columns = {name: [column["name"] for column in sa.inspect(engine).get_columns(name)]
                   for name in sa.inspect(engine).get_table_names() if name != "alembic_version"}
        return columns, history_hashes(engine, columns)

    try:
        if evidence.exists():
            report = json.loads(evidence.read_text(encoding="utf-8"))
            assert history_hashes(engine, report["columns"]) == report["after"]
            with engine.connect() as connection:
                assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == "20261204_0045"
            return
        assert not sa.inspect(engine).get_table_names(), "Never migrate/reset a preexisting unrecorded database"
        command.upgrade(config, "20261203_0043")
        with Session(engine) as session:
            parent = ImageSession(title="迁移保留样本")
            session.add(parent)
            session.flush()
            asset = ImageSessionAsset(session_id=parent.id, kind=ImageSessionAssetKind.GENERATED_IMAGE,
                original_filename="sample.png", mime_type="image/png", storage_path="migration/sample.png")
            session.add(asset)
            session.flush()
            session.execute(sa.text(
                "INSERT INTO image_gallery_entries (id,image_session_asset_id,created_at) VALUES (:id,:asset,:at)"
            ), {"id": new_id(), "asset": asset.id, "at": utcnow()})
            session.commit()
        with TestClient(create_app()) as client:
            login = client.post("/api/auth/verified-session", json={"admin_key": settings.admin_access_key})
            assert login.status_code == 200
            root, result = completed(client)
            composite = result["items"][0]["composite"]
        # Seed a historical original-download record using the 0043 table. The
        # combined application's current download handler already requires 0044.
        with engine.begin() as connection:
            source = connection.execute(sa.text(
                "SELECT c.artifact_id,c.output_sha256,a.storage_path,a.byte_size FROM composite_versions c "
                "JOIN execution_artifacts a ON a.id=c.artifact_id WHERE c.id=:id"
            ), {"id": composite["id"]}).mappings().one()
            historical_downloads = sa.Table("composite_download_events", sa.MetaData(), autoload_with=connection)
            connection.execute(historical_downloads.insert().values(
                id=new_id(), created_at=utcnow(), composite_id=composite["id"], actor_label="migration-evidence",
                sha256=source["output_sha256"], byte_size=source["byte_size"],
            ))
        columns_0043, before_0044 = snapshot()
        command.upgrade(config, "20261203_0044")
        assert history_hashes(engine, columns_0043) == before_0044
        metadata = sa.MetaData()
        variants = sa.Table("image_set_export_variants", metadata, autoload_with=engine)
        downloads = sa.Table("composite_download_events", metadata, autoload_with=engine)
        variant_id, transfer_id = new_id(), new_id()
        with engine.begin() as connection:
            connection.execute(variants.insert().values(
                id=variant_id, created_at=utcnow(), image_set_id=root, composite_id=composite["id"],
                source_artifact_id=source["artifact_id"], source_sha256=source["output_sha256"],
                spec_id=800, width=800, height=800, transform_version="migration-evidence",
                storage_path=source["storage_path"], sha256=source["output_sha256"], byte_size=source["byte_size"],
            ))
            connection.execute(downloads.insert().values(
                id=new_id(), created_at=utcnow(), composite_id=composite["id"], actor_label="migration-evidence",
                sha256=source["output_sha256"], byte_size=source["byte_size"],
                export_variant_id=variant_id, transfer_id=transfer_id,
            ))
        columns_0044, before_0045 = snapshot()
        command.upgrade(config, "20261204_0045")
        assert history_hashes(engine, columns_0044) == before_0045
        with engine.connect() as connection:
            assert connection.execute(sa.text("SELECT sku,row_version FROM image_gallery_entries")).one() == (None, 1)
            assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == "20261204_0045"
        for statement in (
            "UPDATE image_set_export_variants SET byte_size=1",
            "DELETE FROM composite_download_events",
            "UPDATE image_gallery_entries SET sku=' '",
            "UPDATE image_gallery_entries SET row_version=0",
        ):
            with pytest.raises(sa.exc.DBAPIError), engine.begin() as connection:
                connection.execute(sa.text(statement))
        # Only this owned fixture is downgraded. Export/download records must survive.
        command.downgrade(config, "20261203_0044")
        assert history_hashes(engine, columns_0044) == before_0045
        assert "sku" not in {column["name"] for column in sa.inspect(engine).get_columns("image_gallery_entries")}
        command.upgrade(config, "20261204_0045")
        assert history_hashes(engine, columns_0044) == before_0045
        columns, after = snapshot()
        evidence.write_text(json.dumps({"columns": columns, "after": after,
            "chain": ["20261203_0043", "20261203_0044", "20261204_0045"],
            "preserved_export": variant_id, "preserved_transfer": transfer_id,
            "0043_history_preserved": True, "0044_history_preserved": True,
            "sku_downgrade_preserved_exports": True}, indent=2), encoding="utf-8")
    finally:
        engine.dispose()
