import hashlib
import json
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from test_execution_vertical import drain_inline

from alembic import command
from productflow_backend.application.composition.resources import register_verification_template
from productflow_backend.application.prototype import create_task, generate, store_plan
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.composition_models import CompositeVersion
from productflow_backend.infrastructure.db.execution_models import ExecutionArtifact
from productflow_backend.infrastructure.db.session import get_engine, get_session_factory
from productflow_backend.infrastructure.provider_config import ensure_provider_config_bootstrapped
from productflow_backend.infrastructure.storage import LocalStorage
from productflow_backend.infrastructure.verification import manifest


def table_hashes(engine, tables):
    with engine.connect() as connection:
        return {name: hashlib.sha256(json.dumps(list(connection.scalars(text(
            f'SELECT row_to_json(t) FROM "{name}" t ORDER BY row_to_json(t)::text'
        ))), sort_keys=True).encode()).hexdigest() for name in tables}


def test_upgrade_0035_retains_layered_composite_and_ledger(monkeypatch):
    from conftest import synthetic_case

    data = manifest()
    database = next(name for name in data["databases"] if name.endswith("_mask_migration"))
    original_url = get_settings().database_url
    target = make_url(original_url).set(database=database)
    engine = create_engine(target)
    evidence = Path(data["run_root"]) / "evidence/mask-migration.json"
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    monkeypatch.setenv("DATABASE_URL", target.render_as_string(hide_password=False))
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_factory.cache_clear()
    try:
        if evidence.exists():
            report = json.loads(evidence.read_text())
            assert table_hashes(engine, report["tables"]) == report["after"]
            for path, digest in report["files"].items():
                assert hashlib.sha256(LocalStorage().resolve(path).read_bytes()).hexdigest() == digest
            return
        assert not inspect(engine).has_table("alembic_version"), "Never reset an existing migration fixture"
        command.upgrade(config, "20261124_0035")
        ensure_provider_config_bootstrapped()
        template_id = register_verification_template(Path(get_settings().poster_font_path))
        fixture = synthetic_case.__wrapped__()
        case = next(fixture)
        with get_session_factory()() as session, session.begin():
            task = create_task(session, case["product_id"], {
                **{k: v for k, v in case.items() if k != "product_id"},
                "composition_template_id": template_id,
                "output_spec": {"width": 800, "height": 800, "test_only": True},
            }, "migration_fixture")
            slots = [{"slot_index": i, "copy_payload": {"summary": "migration", "content": {
                "kind": "freeform", "text": "Original text"}}, "base_prompt": "No text"} for i in range(1, 11)]
            plan = store_plan(session, task, slots, language="zh-CN", source_revision=1, snapshot=task.draft_json)
            plan.status, plan.confirmed_at, plan.confirmed_by_label = "accepted", utcnow(), "migration_fixture"
            session.flush()
            operations = generate(session, task.id, {
                "expected_row_version": task.row_version, "accepted_plan_id": plan.id,
            }, "migration_fixture")
            operation_id = operations[0].id
        drain_inline([operation_id])
        # End the fixture's other accepted operations before taking the preservation snapshot.
        next(fixture, None)
        with get_session_factory()() as session:
            assert session.scalar(select(CompositeVersion.id))
            files = {row.storage_path: row.sha256 for row in session.scalars(select(ExecutionArtifact))}
        tables = [name for name in inspect(engine).get_table_names() if name != "alembic_version"]
        before = table_hashes(engine, tables)
        command.upgrade(config, "20261130_0036")
        after = table_hashes(engine, tables)
        assert before == after
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM mask_assets")) == 0
        for path, digest in files.items():
            assert hashlib.sha256(LocalStorage().resolve(path).read_bytes()).hexdigest() == digest
        evidence.write_text(json.dumps({"database": database, "tables": tables, "before": before, "after": after,
                                        "files": files, "from": "20261124_0035", "to": "20261130_0036"}, indent=2))
    finally:
        engine.dispose()
        monkeypatch.setenv("DATABASE_URL", original_url)
        get_settings.cache_clear()
        get_engine.cache_clear()
        get_session_factory.cache_clear()
