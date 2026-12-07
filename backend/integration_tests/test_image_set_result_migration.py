"""Fresh chain and populated 0040 upgrade in a separately registered, retained database."""
from __future__ import annotations

import json
from pathlib import Path

import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy.engine import make_url
from test_image_set_migration import history_hashes

from alembic import command
from productflow_backend.config import get_settings
from productflow_backend.domain.image_sets import ImageSetDraft
from productflow_backend.domain.model_execution import canonical_hash
from productflow_backend.infrastructure.db.base import new_id, utcnow
from productflow_backend.infrastructure.verification import manifest


def seed_0040(engine):
    metadata = sa.MetaData()
    tables = {name: sa.Table(name, metadata, autoload_with=engine) for name in (
        "image_sets", "image_set_plan_versions", "image_set_items",
        "image_set_generations", "image_set_generation_items",
    )}
    root, plan, item, generation, position = (new_id() for _ in range(5))
    snapshot = {"kind": "selling", "number": 1, "purpose": "保留既有轮次", "copy": "旧文案"}
    with engine.begin() as connection:
        connection.execute(tables["image_sets"].insert().values(id=root, created_at=utcnow(), updated_at=utcnow(),
            draft_json=ImageSetDraft().model_dump(), draft_revision=1, row_version=1))
        connection.execute(tables["image_set_plan_versions"].insert().values(id=plan, created_at=utcnow(),
            image_set_id=root, language="zh", source="manual", input_revision=1, input_hash=canonical_hash(snapshot),
            schema_version=1, document_json={"language": "zh", "items": []}))
        connection.execute(tables["image_set_items"].insert().values(id=item, created_at=utcnow(), image_set_id=root,
                                                                    kind="selling", number=1))
        connection.execute(tables["image_set_generations"].insert().values(id=generation, created_at=utcnow(),
            image_set_id=root, plan_version_id=plan, language="zh", snapshot_json=snapshot,
            input_hash=canonical_hash(snapshot), accepted_by_label="migration fixture", state="finished",
            row_version=1, status_version=4))
        connection.execute(tables["image_set_generation_items"].insert().values(id=position, created_at=utcnow(),
            image_set_id=root, generation_id=generation, item_id=item, snapshot_json=snapshot,
            input_hash=canonical_hash(snapshot)))
    return generation


def test_result_migration_preserves_populated_0040_and_prototype_guard(monkeypatch):
    data = manifest()
    original_url = get_settings().database_url
    database = next(name for name in data["databases"] if name.endswith("_result_actions"))
    target = make_url(original_url).set(database=database)
    engine = sa.create_engine(target)
    evidence = Path(data["run_root"]) / "evidence/image-set-result-migration.json"
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    monkeypatch.setenv("DATABASE_URL", target.render_as_string(hide_password=False))
    get_settings.cache_clear()
    try:
        if evidence.exists():
            report = json.loads(evidence.read_text(encoding="utf-8"))
            assert history_hashes(engine, report["columns"]) == report["after"]
        else:
            assert not sa.inspect(engine).has_table("alembic_version"), "Never reset an unrecorded fixture"
            command.upgrade(config, "20261202_0040")
            generation = seed_0040(engine)
            columns = {name: [column["name"] for column in sa.inspect(engine).get_columns(name)]
                       for name in sa.inspect(engine).get_table_names() if name != "alembic_version"}
            before = history_hashes(engine, columns)
            with engine.connect() as connection:
                original_guard = connection.scalar(sa.text(
                    "SELECT pg_get_functiondef(oid) FROM pg_proc WHERE proname='m102_composition_guard'",
                ))
            assert original_guard
            # This retained fixture verifies the result-actions revision, independent of later feature heads.
            command.upgrade(config, "20261203_0043")
            after = history_hashes(engine, columns)
            assert before == after
            report = {"columns": columns, "before": before, "after": after, "generation": generation,
                          "prototype_guard": original_guard, "from": "20261202_0040", "to": "20261203_0043"}
            evidence.write_text(json.dumps(report, indent=2), encoding="utf-8")
        with engine.connect() as connection:
            assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == "20261203_0043"
            assert connection.scalar(sa.text(
                "SELECT count(*) FROM image_set_generations WHERE confirmation_mode <> 'all'",
            )) == 0
            assert connection.scalar(sa.text(
                "SELECT count(*) FROM image_set_generation_items WHERE row_version <> 1",
            )) == 0
            row = connection.execute(sa.text("SELECT kind,source_composite_id FROM image_set_generations WHERE id=:id"),
                                     {"id": report["generation"]}).one()
            assert tuple(row) == ("whole", None)
            assert connection.scalar(sa.text(
                "SELECT pg_get_functiondef(oid) FROM pg_proc WHERE proname='m102_composition_guard'",
            )) == report["prototype_guard"]
            for table in ("image_set_image_revision_drafts", "image_set_feedback_events", "image_set_selection_states"):
                assert connection.scalar(sa.text(f"SELECT count(*) FROM {table}")) == 0
    finally:
        engine.dispose()
        monkeypatch.setenv("DATABASE_URL", original_url)
        get_settings.cache_clear()
