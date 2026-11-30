import json
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.script import ScriptDirectory
from legacy_migration_fixture import QUARANTINED_TABLES, STATES, digest, file_hashes, seed_legacy_history, snapshot

from alembic import command
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.verification import manifest


def test_all_legacy_states_inputs_and_successful_outputs_survive_migration(monkeypatch):
    data = manifest()
    database = next((name for name in data["databases"] if name.endswith("_legacy_matrix")), None)
    assert database, "Register a fresh legacy_matrix fixture with verify_m101.py add-fixture; never reset old data"
    original_url = get_settings().database_url
    url = sa.engine.make_url(original_url).set(database=database)
    engine = sa.create_engine(url)
    evidence = Path(data["run_root"]) / "evidence/migration-legacy-matrix.json"
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    scripts = ScriptDirectory.from_config(config)
    assert scripts.get_heads() == ["20261130_0036"]
    head = scripts.get_current_head()
    monkeypatch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
    get_settings.cache_clear()

    def save(report):
        evidence.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    try:
        with engine.connect() as connection:
            assert (
                connection.scalar(
                    sa.text(
                        "SELECT shobj_description(oid,'pg_database') FROM pg_database WHERE datname=current_database()"
                    )
                )
                == data["environment_id"]
            )
            initialized = sa.inspect(connection).has_table("alembic_version")
        if evidence.exists():
            report = json.loads(evidence.read_text(encoding="utf-8"))
            assert report["database"] == database and report["environment_id"] == data["environment_id"]
        else:
            assert not initialized, "Never adopt or reset an unrecorded initialized fixture"
            command.upgrade(config, "20260627_0029")
            report = {"database": database, "environment_id": data["environment_id"], "initial_head": "20260627_0029"}
            save(report)
        if "before" not in report:
            assert all(not rows for rows in snapshot(engine).values()), "Never overwrite existing fixture rows"
            report.update(seed_legacy_history(engine))
            report["before_hashes"] = {name: digest(rows) for name, rows in report["before"].items()}
            save(report)
        assert {item["scenario"] for item in report["coverage"]} == set(STATES)
        assert len(report["files"]) == 20
        if not report.get("A_commit_B_rollback_preserved_every_row_and_file"):
            command.upgrade(config, "20261123_0030")

            def fail_after_legacy_updates(connection, cursor, statement, parameters, context, executemany):
                if statement.startswith("UPDATE workflow_nodes SET status"):
                    raise RuntimeError("synthetic_failure_after_partial_legacy_quarantine")

            sa.event.listen(sa.engine.Engine, "before_cursor_execute", fail_after_legacy_updates)
            try:
                with pytest.raises(RuntimeError, match="synthetic_failure_after_partial"):
                    command.upgrade(config, "head")
            finally:
                sa.event.remove(sa.engine.Engine, "before_cursor_execute", fail_after_legacy_updates)
            with engine.connect() as connection:
                assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == "20261123_0030"
                assert not sa.inspect(connection).has_table("execution_events")
            assert snapshot(engine) == report["before"]
            assert file_hashes(report["files"]) == report["files"]
            report["A_commit_B_rollback_preserved_every_row_and_file"] = True
            save(report)

        command.upgrade(config, "head")
        after = snapshot(engine)
        quarantined = []
        for table, old_rows in report["before"].items():
            assert len(after[table]) == len(old_rows), table
            current = {row["id"]: row for row in after[table]}
            restored = []
            for old in old_rows:
                projected = {column: current[old["id"]][column] for column in old}
                if table in QUARANTINED_TABLES and old["status"] in {"queued", "running"}:
                    assert projected["status"] == "unknown"
                    projected["status"] = old["status"]
                    quarantined.append((table, old["id"], old["status"]))
                assert projected == old, (table, old["id"])
                restored.append(projected)
            assert digest(restored) == report["before_hashes"][table]
        assert len(quarantined) == 8
        assert file_hashes(report["files"]) == report["files"]
        with engine.connect() as connection:
            assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == head
            for table in ("model_calls", "execution_attempts", "execution_operations"):
                assert connection.scalar(sa.text(f"SELECT count(*) FROM {table}")) == 0
            events = connection.execute(sa.text("SELECT * FROM execution_events")).mappings().all()
            assert len(events) == 16
            for table, identifier, original_status in quarantined:
                original_event = next(
                    row
                    for row in events
                    if row["event_type"] == "legacy_unverified"
                    and row["legacy_source_kind"] == table
                    and row["legacy_source_id"] == identifier
                )
                receipt = next(
                    row
                    for row in events
                    if row["event_type"] == "legacy_quarantine_snapshot"
                    and row["legacy_source_kind"] == table
                    and row["legacy_source_id"] == identifier
                )
                full_record = next(row for row in after[table] if row["id"] == identifier)
                reconstructed = {**full_record, "status": original_status}
                assert original_event["payload_json"] == {"previous_status": original_status}
                assert receipt["payload_json"]["payload_sha256"] == digest(reconstructed)
                assert receipt["payload_json"]["source_event_id"] == original_event["id"]
                assert receipt["payload_json"]["columns"] == sorted(reconstructed)
        report.update(
            head=head,
            counts={name: len(rows) for name, rows in after.items()},
            preserved_row_hashes=report["before_hashes"],
            retained_file_hashes=file_hashes(report["files"]),
            expected_quarantined_records=len(quarantined),
            passed=True,
        )
        save(report)
    finally:
        monkeypatch.setenv("DATABASE_URL", original_url)
        get_settings.cache_clear()
        engine.dispose()
