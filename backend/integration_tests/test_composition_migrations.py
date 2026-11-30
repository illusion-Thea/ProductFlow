import hashlib
import io
import json
from pathlib import Path

from alembic.config import Config
from PIL import Image
from sqlalchemy import create_engine, inspect, select, text

from alembic import command
from productflow_backend.application.prototype import create_task, generate, store_plan
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.base import new_id, utcnow
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionStage,
    ModelCall,
    OutboxEvent,
)
from productflow_backend.infrastructure.db.models import Product, SourceAsset
from productflow_backend.infrastructure.db.prototype_models import ExperimentRun
from productflow_backend.infrastructure.db.session import get_engine, get_session_factory
from productflow_backend.infrastructure.provider_config import ensure_provider_config_bootstrapped
from productflow_backend.infrastructure.storage import LocalStorage
from productflow_backend.infrastructure.verification import manifest

TABLES = (
    "production_tasks",
    "production_batches",
    "production_items",
    "plan_snapshots",
    "slot_plans",
    "execution_operations",
    "execution_attempts",
    "execution_stages",
    "model_calls",
    "execution_artifacts",
    OutboxEvent.__tablename__,
    "experiment_runs",
)


def hashes(engine):
    with engine.connect() as connection:
        return {
            table: hashlib.sha256(
                json.dumps(
                    list(connection.scalars(text(f"SELECT row_to_json(t) FROM {table} t ORDER BY id"))), sort_keys=True
                ).encode()
            ).hexdigest()
            for table in TABLES
        }


def test_upgrade_0034_preserves_base_attempt_plan_and_accounting(monkeypatch):
    data = manifest()
    database = next(name for name in reversed(data["databases"]) if name.endswith("_composition"))
    original_url = get_settings().database_url
    from sqlalchemy.engine import make_url

    target = make_url(original_url).set(database=database)
    engine = create_engine(target)
    evidence = Path(data["run_root"]) / "evidence/composition-migration.json"
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    monkeypatch.setenv("DATABASE_URL", target.render_as_string(hide_password=False))
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_factory.cache_clear()
    try:
        if evidence.exists():
            report = json.loads(evidence.read_text())
            assert report["database"] == database
            assert hashes(engine) == report["before"]
            with engine.connect() as connection:
                assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "20261124_0035"
            return
        assert not inspect(engine).has_table("alembic_version"), "Never reset an unrecorded migration fixture"
        command.upgrade(config, "20261124_0034")
        ensure_provider_config_bootstrapped()
        product_id, asset_id, experiment_id = new_id(), new_id(), new_id()
        buffer = io.BytesIO()
        Image.new("RGB", (64, 64), "#508090").save(buffer, format="PNG")
        storage_path, digest = LocalStorage().save_execution_bytes(
            f"artifacts/migration/{asset_id}.png", buffer.getvalue()
        )
        with get_session_factory()() as session, session.begin():
            session.add(Product(id=product_id, name="M102 pre-upgrade synthetic fixture"))
            session.flush()
            session.add(
                SourceAsset(
                    id=asset_id,
                    product_id=product_id,
                    kind="original_image",
                    original_filename="synthetic.png",
                    mime_type="image/png",
                    storage_path=storage_path,
                )
            )
            session.add(
                ExperimentRun(
                    id=experiment_id,
                    mode="synthetic",
                    status="active",
                    image_limit=12,
                    image_reserved_count=0,
                    authorization_ref="M102 migration fixture, no actual requests",
                    baseline_reconciled_at=utcnow(),
                    evidence_manifest_json={"synthetic_assets": {asset_id: {"sha256": digest}}},
                )
            )
        with get_session_factory()() as session, session.begin():
            task = create_task(
                session,
                product_id,
                {
                    "experiment_run_id": experiment_id,
                    "sku": "MIGRATION",
                    "source_asset_ids": [asset_id],
                    "output_spec": {"width": 64, "height": 64, "test_only": True},
                },
                "fixture",
            )
            slots = [
                {
                    "slot_index": index,
                    "copy_payload": {
                        "summary": "fixture",
                        "content": {"kind": "freeform", "text": "Migration fixture"},
                    },
                    "base_prompt": "No text",
                }
                for index in range(1, 11)
            ]
            plan = store_plan(session, task, slots, language="zh-CN", source_revision=1, snapshot=task.draft_json)
            plan.status, plan.confirmed_at, plan.confirmed_by_label = "accepted", utcnow(), "fixture"
            session.flush()
            operation = generate(
                session, task.id, {"expected_row_version": task.row_version, "accepted_plan_id": plan.id}, "fixture"
            )[0]
            attempt = session.scalar(select(ExecutionAttempt).where(ExecutionAttempt.operation_id == operation.id))
            stage = session.scalar(select(ExecutionStage).where(ExecutionStage.attempt_id == attempt.id))
            session.get(ExperimentRun, experiment_id).image_reserved_count = 1
            session.add(
                ModelCall(
                    id=new_id(),
                    stage_id=stage.id,
                    experiment_run_id=experiment_id,
                    modality="image",
                    purpose="initial",
                    item_id=operation.item_id,
                    transport_kind="stub",
                    provider_kind="mock",
                    model_snapshot_json={"fixture": "migration-only"},
                    request_hash=operation.input_hash,
                    requested_candidate_count=1,
                    quota_sequence=1,
                    cost_state="not_applicable",
                    outcome="succeeded",
                    wait_deadline_at=utcnow(),
                    wait_closed_at=utcnow(),
                )
            )
            stage.state = "succeeded"
            local = ExecutionStage(
                id=new_id(),
                attempt_id=attempt.id,
                stage_key="store:request",
                kind="local_store",
                state="succeeded",
                input_hash=operation.input_hash,
                next_delivery_check_at=utcnow(),
                queue_deadline_at=utcnow(),
            )
            session.add(local)
            session.flush()
            session.add(
                ExecutionArtifact(
                    id=new_id(),
                    attempt_id=attempt.id,
                    stage_id=local.id,
                    artifact_index=1,
                    asset_kind="base_image",
                    storage_path=storage_path,
                    sha256=digest,
                    byte_size=len(buffer.getvalue()),
                    mime_type="image/png",
                    width=64,
                    height=64,
                    availability="available",
                )
            )
            operation.state = "succeeded"
            attempt.initial_outcome = attempt.resolved_outcome = "succeeded"
            attempt.terminal_at = utcnow()
        before = hashes(engine)
        command.upgrade(config, "20261124_0035")
        after = hashes(engine)
        assert before == after
        with engine.connect() as connection:
            for table in (
                "font_versions",
                "composition_template_versions",
                "text_layer_versions",
                "layout_versions",
                "composition_drafts",
                "composite_versions",
            ):
                assert connection.scalar(text(f"SELECT count(*) FROM {table}")) == 0
            assert connection.scalar(text("SELECT asset_kind FROM execution_artifacts")) == "base_image"
            assert connection.scalar(text("SELECT image_reserved_count FROM experiment_runs")) == 1
        assert hashlib.sha256(LocalStorage().resolve(storage_path).read_bytes()).hexdigest() == digest
        evidence.write_text(
            json.dumps(
                {
                    "before": before,
                    "after": after,
                    "base_sha256": digest,
                    "database": database,
                    "head": "20261124_0035",
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    finally:
        engine.dispose()
        get_engine().dispose()
        monkeypatch.setenv("DATABASE_URL", original_url)
        get_settings.cache_clear()
        get_engine.cache_clear()
        get_session_factory.cache_clear()
