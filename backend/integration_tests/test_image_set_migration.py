"""Preserve populated 0036 history and execution accounting when adding image sets."""
from __future__ import annotations

import io
import json
from pathlib import Path

import sqlalchemy as sa
from alembic.config import Config
from legacy_migration_fixture import digest, file_hashes, seed_legacy_history
from PIL import Image
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from alembic import command
from productflow_backend.config import get_settings
from productflow_backend.domain.image_sets import ImageSetDraft
from productflow_backend.domain.model_execution import canonical_hash
from productflow_backend.infrastructure.db.base import new_id, utcnow
from productflow_backend.infrastructure.db.execution_models import ExecutionAttempt, ExecutionStage, ModelCall
from productflow_backend.infrastructure.db.session import get_engine, get_session_factory
from productflow_backend.infrastructure.storage import LocalStorage
from productflow_backend.infrastructure.verification import manifest


def history_hashes(engine, columns):
    metadata = sa.MetaData()
    with engine.connect() as connection:
        result = {}
        for name, names in columns.items():
            table = sa.Table(name, metadata, autoload_with=connection)
            rows = [dict(row) for row in connection.execute(sa.select(*(table.c[key] for key in names))).mappings()]
            result[name] = digest(sorted(rows, key=lambda row: str(row.get("id", row))))
        return result


def test_populated_0036_upgrade_preserves_history_and_accounting(monkeypatch):
    data = manifest()
    database = next(name for name in data["databases"] if name.endswith("_image_sets"))
    original_url = get_settings().database_url
    target = make_url(original_url).set(database=database)
    engine = sa.create_engine(target)
    evidence = Path(data["run_root"]) / "evidence/image-set-migration.json"
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    monkeypatch.setenv("DATABASE_URL", target.render_as_string(hide_password=False))
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_factory.cache_clear()
    try:
        if evidence.exists():
            report = json.loads(evidence.read_text())
            assert history_hashes(engine, report["columns"]) == report["after"]
            assert file_hashes(report["files"]) == report["files"]
            return
        assert not sa.inspect(engine).has_table("alembic_version"), "Never reset an unrecorded fixture"
        command.upgrade(config, "20260627_0029")
        seeded = seed_legacy_history(engine)
        command.upgrade(config, "20261130_0036")
        metadata = sa.MetaData()
        operations = sa.Table("execution_operations", metadata, autoload_with=engine)
        with engine.begin() as connection:
            source = connection.scalar(sa.text(
                "SELECT id FROM image_session_generation_tasks WHERE status='succeeded' LIMIT 1",
            ))
            operation_id = new_id()
            snapshot = {"fixture": "retained synthetic unknown request"}
            connection.execute(operations.insert().values(
                id=operation_id, created_at=utcnow(), kind="image", purpose="legacy", source_kind="image_session",
                image_session_task_id=source, release_id="migration-fixture", accepted_at=utcnow(),
                authorization_snapshot_json={"actor": "migration fixture"}, input_snapshot_json=snapshot,
                input_hash=canonical_hash(snapshot), state="unknown", row_version=1,
            ))
        with Session(engine) as session, session.begin():
            attempt = ExecutionAttempt(operation_id=operation_id)
            session.add(attempt)
            session.flush()
            stage = ExecutionStage(attempt_id=attempt.id, stage_key="image:1", kind="model_image", state="unknown",
                                   next_delivery_check_at=utcnow(), queue_deadline_at=utcnow(),
                                   input_hash=canonical_hash(snapshot))
            session.add(stage)
            session.flush()
            session.add(ModelCall(stage_id=stage.id, modality="image", purpose="legacy", transport_kind="real",
                                  provider_kind="fixture-no-network", model_snapshot_json={"model": "fixture"},
                                  request_hash=canonical_hash(snapshot), outcome="unknown", cost_state="unconfirmed",
                                  usage_json={"input_tokens": 37}, wait_deadline_at=utcnow()))
        columns = {name: [column["name"] for column in sa.inspect(engine).get_columns(name)]
                   for name in sa.inspect(engine).get_table_names() if name != "alembic_version"}
        before = history_hashes(engine, columns)
        command.upgrade(config, "20261202_0037")
        after = history_hashes(engine, columns)
        assert after == before
        assert file_hashes(seeded["files"]) == seeded["files"]
        with engine.connect() as connection:
            assert connection.scalar(sa.text("SELECT count(*) FROM image_sets")) == 0
            assert connection.scalar(sa.text(
                "SELECT count(*) FROM execution_operations WHERE image_set_id IS NOT NULL",
            )) == 0
            assert connection.scalar(sa.text("SELECT count(*) FROM model_calls WHERE cost_state='unconfirmed'")) == 1
        evidence.write_text(json.dumps({"columns": columns, "before": before, "after": after,
                                       "files": seeded["files"], "from": "20261130_0036", "to": "20261202_0037"},
                                      indent=2), encoding="utf-8")
    finally:
        engine.dispose()
        monkeypatch.setenv("DATABASE_URL", original_url)
        get_settings.cache_clear()
        get_engine.cache_clear()
        get_session_factory.cache_clear()


def test_upload_metadata_upgrade_preserves_existing_assets(monkeypatch):
    data = manifest()
    original_url = get_settings().database_url
    database = next(name for name in data["databases"] if name.endswith("_image_sets"))
    target = make_url(original_url).set(database=database)
    engine = sa.create_engine(target)
    evidence = Path(data["run_root"]) / "evidence/image-set-upload-migration.json"
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    monkeypatch.setenv("DATABASE_URL", target.render_as_string(hide_password=False))
    get_settings.cache_clear()
    try:
        if evidence.exists():
            report = json.loads(evidence.read_text())
            assert history_hashes(engine, report["columns"]) == report["after"]
            assert file_hashes(report["files"]) == report["files"]
            return
        with engine.connect() as connection:
            assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == "20261202_0037"
        root_id, asset_id = new_id(), new_id()
        image = io.BytesIO()
        Image.new("RGBA", (16, 24), (100, 80, 170, 190)).save(image, format="PNG")
        storage = LocalStorage()
        paths = [storage.save_execution_bytes(f"artifacts/{asset_id}/{name}.png", image.getvalue())[0]
                 for name in ("original", "normalized")]
        files = file_hashes(paths)
        metadata = sa.MetaData()
        roots = sa.Table("image_sets", metadata, autoload_with=engine)
        assets = sa.Table("image_set_assets", metadata, autoload_with=engine)
        with engine.begin() as connection:
            connection.execute(roots.insert().values(id=root_id, created_at=utcnow(), updated_at=utcnow(),
                draft_json=ImageSetDraft().model_dump(), draft_revision=1, row_version=1))
            connection.execute(assets.insert().values(id=asset_id, created_at=utcnow(), image_set_id=root_id,
                filename="existing-0037.png", original_path=paths[0], original_sha256=files[paths[0]],
                normalized_path=paths[1], normalized_sha256=files[paths[1]], mime_type="image/png",
                byte_size=len(image.getvalue()), width=16, height=24, position=0, active=True))
        columns = {table.name: list(table.c.keys()) for table in (roots, assets)}
        before = history_hashes(engine, columns)
        command.upgrade(config, "20261202_0038")
        after = history_hashes(engine, columns)
        assert before == after
        assert file_hashes(paths) == files
        with engine.connect() as connection:
            values = connection.execute(sa.text("SELECT processed_byte_size,original_width,original_height,resized "
                                                "FROM image_set_assets WHERE id=:id"), {"id": asset_id}).one()
            assert tuple(values) == (None, None, None, None)
        evidence.write_text(json.dumps({"columns": columns, "after": after, "files": files,
                                       "from": "20261202_0037", "to": "20261202_0038"}, indent=2), encoding="utf-8")
    finally:
        engine.dispose()
        monkeypatch.setenv("DATABASE_URL", original_url)
        get_settings.cache_clear()


def test_plan_migration_preserves_populated_0038_history(monkeypatch):
    data = manifest()
    original_url = get_settings().database_url
    database = next(name for name in data["databases"] if name.endswith("_image_sets"))
    target = make_url(original_url).set(database=database)
    engine = sa.create_engine(target)
    evidence = Path(data["run_root"]) / "evidence/image-set-plan-migration.json"
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    monkeypatch.setenv("DATABASE_URL", target.render_as_string(hide_password=False))
    get_settings.cache_clear()
    try:
        if evidence.exists():
            report = json.loads(evidence.read_text())
            assert history_hashes(engine, report["columns"]) == report["after"]
            return
        with engine.connect() as connection:
            assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == "20261202_0038"
        columns = {name: [column["name"] for column in sa.inspect(engine).get_columns(name)]
                   for name in sa.inspect(engine).get_table_names() if name != "alembic_version"}
        before = history_hashes(engine, columns)
        command.upgrade(config, "20261202_0039")
        after = history_hashes(engine, columns)
        assert before == after
        with engine.connect() as connection:
            assert connection.scalar(sa.text("SELECT count(*) FROM image_set_plan_versions")) == 0
            assert connection.scalar(sa.text("SELECT count(*) FROM image_set_plan_heads")) == 0
            assert connection.scalar(sa.text(
                "SELECT count(*) FROM image_sets WHERE active_planning_operation_id IS NOT NULL",
            )) == 0
        evidence.write_text(json.dumps({"columns": columns, "before": before, "after": after,
                                       "from": "20261202_0038", "to": "20261202_0039"}, indent=2), encoding="utf-8")
    finally:
        engine.dispose()
        monkeypatch.setenv("DATABASE_URL", original_url)
        get_settings.cache_clear()


def test_generation_migration_preserves_populated_0039_and_original_guards(monkeypatch):
    data = manifest()
    original_url = get_settings().database_url
    database = next(name for name in data["databases"] if name.endswith("_image_sets"))
    target = make_url(original_url).set(database=database)
    engine = sa.create_engine(target)
    evidence = Path(data["run_root"]) / "evidence/image-set-generation-migration.json"
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    monkeypatch.setenv("DATABASE_URL", target.render_as_string(hide_password=False))
    get_settings.cache_clear()
    try:
        if evidence.exists():
            report = json.loads(evidence.read_text(encoding="utf-8"))
            assert history_hashes(engine, report["columns"]) == report["after"]
            return
        with engine.connect() as connection:
            assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == "20261202_0039"
            original_guard = connection.scalar(sa.text(
                "SELECT pg_get_functiondef(oid) FROM pg_proc WHERE proname='m102_composition_guard'",
            ))
            assert original_guard
        metadata = sa.MetaData()
        plans = sa.Table("image_set_plan_versions", metadata, autoload_with=engine)
        heads = sa.Table("image_set_plan_heads", metadata, autoload_with=engine)
        with engine.begin() as connection:
            root_id = connection.scalar(sa.text("SELECT id FROM image_sets LIMIT 1"))
            version_id = new_id()
            # Retain a v1 manual document without layout fields through this additive migration.
            connection.execute(plans.insert().values(id=version_id, image_set_id=root_id, language="zh",
                created_at=utcnow(), source="manual", input_revision=1, input_hash="0" * 64, schema_version=1,
                document_json={"language": "zh", "items": []}))
            connection.execute(heads.insert().values(image_set_id=root_id, language="zh", version_id=version_id,
                                                     updated_at=utcnow()))
        columns = {name: [column["name"] for column in sa.inspect(engine).get_columns(name)]
                   for name in sa.inspect(engine).get_table_names() if name != "alembic_version"}
        before = history_hashes(engine, columns)
        command.upgrade(config, "20261202_0040")
        after = history_hashes(engine, columns)
        assert before == after
        with engine.connect() as connection:
            assert connection.scalar(sa.text("SELECT count(*) FROM image_set_generations")) == 0
            assert connection.scalar(sa.text(
                "SELECT pg_get_functiondef(oid) FROM pg_proc WHERE proname='m102_composition_guard'",
            )) == original_guard
            guards = connection.execute(sa.text(
                "SELECT tgname FROM pg_trigger WHERE tgrelid='composite_versions'::regclass AND NOT tgisinternal",
            )).scalars().all()
            assert len(guards) >= 2
        evidence.write_text(json.dumps({"columns": columns, "before": before, "after": after,
                                       "from": "20261202_0039", "to": "20261202_0040"}, indent=2), encoding="utf-8")
    finally:
        engine.dispose()
        monkeypatch.setenv("DATABASE_URL", original_url)
        get_settings.cache_clear()


def test_result_migration_preserves_all_preexisting_history(monkeypatch):
    data = manifest()
    original_url = get_settings().database_url
    database = next(name for name in data["databases"] if name.endswith("_image_sets"))
    target = make_url(original_url).set(database=database)
    engine = sa.create_engine(target)
    evidence = Path(data["run_root"]) / "evidence/image-set-result-legacy-migration.json"
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    monkeypatch.setenv("DATABASE_URL", target.render_as_string(hide_password=False))
    get_settings.cache_clear()
    try:
        if evidence.exists():
            report = json.loads(evidence.read_text(encoding="utf-8"))
            assert history_hashes(engine, report["columns"]) == report["after"]
            return
        with engine.connect() as connection:
            assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == "20261202_0040"
            guard = connection.scalar(sa.text(
                "SELECT pg_get_functiondef(oid) FROM pg_proc WHERE proname='m102_composition_guard'",
            ))
        columns = {name: [column["name"] for column in sa.inspect(engine).get_columns(name)]
                   for name in sa.inspect(engine).get_table_names() if name != "alembic_version"}
        before = history_hashes(engine, columns)
        command.upgrade(config, "20261202_0041")
        after = history_hashes(engine, columns)
        assert before == after
        with engine.connect() as connection:
            assert connection.scalar(sa.text(
                "SELECT pg_get_functiondef(oid) FROM pg_proc WHERE proname='m102_composition_guard'",
            )) == guard
        evidence.write_text(json.dumps({"columns": columns, "before": before, "after": after,
                                       "from": "20261202_0040", "to": "20261202_0041"}, indent=2), encoding="utf-8")
    finally:
        engine.dispose()
        monkeypatch.setenv("DATABASE_URL", original_url)
        get_settings.cache_clear()
