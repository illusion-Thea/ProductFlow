from __future__ import annotations

import ast
import shutil
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.script import ScriptDirectory

from alembic import command
from productflow_backend.config import get_settings

BACKEND = Path(__file__).resolve().parents[1]


def migration_config(script_path: Path = BACKEND / "alembic") -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(script_path))
    return config


def test_revision_ids_are_unique_and_export_precedes_sku():
    revisions = {}
    for path in (BACKEND / "alembic/versions").glob("*.py"):
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "revision" for target in node.targets
            ):
                revision = ast.literal_eval(node.value)
                assert revision not in revisions, f"Duplicate revision {revision}: {revisions.get(revision)}, {path}"
                revisions[revision] = path
    scripts = ScriptDirectory.from_config(migration_config())
    assert scripts.get_heads() == ["20261211_0047"]
    assert scripts.get_revision("20261211_0047").down_revision == "20261210_0046"
    assert scripts.get_revision("20261210_0046").down_revision == "20261204_0045"
    assert scripts.get_revision("20261204_0045").down_revision == "20261203_0044"
    assert scripts.get_revision("20261203_0044").down_revision == "20261203_0043"
    assert scripts.get_revision("20261203_0044").path.endswith("20261203_0044_image_set_exports.py")


def test_legacy_sku_only_0044_is_rejected_without_changing_data(configured_env, tmp_path, monkeypatch):
    monkeypatch.setattr("logging.config.fileConfig", lambda *_args, **_kwargs: None)
    url = f"sqlite:///{tmp_path / 'legacy-sku.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    engine = sa.create_engine(url)
    # Reproduce the original branch's migration history with real upgrade DDL.
    # No stamp/version-table rewrite is used to construct or repair the fixture.
    legacy = tmp_path / "legacy-alembic"
    shutil.copytree(BACKEND / "alembic", legacy, ignore=shutil.ignore_patterns("__pycache__"))
    (legacy / "versions/20261203_0044_image_set_exports.py").unlink()
    (legacy / "versions/20261204_0045_gallery_sku.py").unlink()
    (legacy / "versions/20261210_0046_image_set_workflows.py").unlink()
    (legacy / "versions/20261211_0047_image_set_revision_binding.py").unlink()
    (legacy / "versions/20261203_0044_gallery_sku.py").write_text('''
import sqlalchemy as sa
from alembic import op
revision = "20261203_0044"
down_revision = "20261203_0043"
branch_labels = depends_on = None

def upgrade():
    with op.batch_alter_table("image_gallery_entries") as batch:
        batch.add_column(sa.Column("sku", sa.String(160), nullable=True))
        batch.add_column(sa.Column("row_version", sa.Integer(), nullable=False, server_default="1"))
        batch.create_check_constraint("ck_image_gallery_entries_sku",
            "sku IS NULL OR (length(sku) BETWEEN 1 AND 160 AND sku = trim(sku))")
        batch.create_check_constraint("ck_image_gallery_entries_row_version", "row_version > 0")
        batch.create_index("ix_image_gallery_entries_sku", ["sku"])
''', encoding="utf-8")
    try:
        command.upgrade(migration_config(legacy), "head")
        with engine.begin() as connection:
            connection.execute(sa.text(
                "INSERT INTO image_sessions (id,title,created_at,updated_at) "
                "VALUES ('session','legacy','2026-12-01','2026-12-01')"
            ))
            connection.execute(sa.text(
                "INSERT INTO image_session_assets "
                "(id,session_id,kind,original_filename,mime_type,storage_path,created_at) "
                "VALUES ('asset','session','generated_image','old.png','image/png','existing/old.png','2026-12-01')"
            ))
            connection.execute(sa.text(
                "INSERT INTO image_gallery_entries (id,image_session_asset_id,created_at,sku,row_version) "
                "VALUES ('entry','asset','2026-12-01','SKU-KEEP',3)"
            ))
            before = connection.execute(sa.text("SELECT * FROM image_gallery_entries")).all()
        with pytest.raises(RuntimeError, match="requires the export schema.*do not stamp"):
            command.upgrade(migration_config(), "head")
        with engine.connect() as connection:
            assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == "20261203_0044"
            assert connection.execute(sa.text("SELECT * FROM image_gallery_entries")).all() == before
        assert not sa.inspect(engine).has_table("image_set_export_variants")
    finally:
        engine.dispose()
        get_settings.cache_clear()
