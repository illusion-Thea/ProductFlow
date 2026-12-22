"""Seed historical rows through reflected 0045 tables, without providers or delivery."""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from decimal import Decimal

import sqlalchemy as sa
from PIL import Image

from productflow_backend.domain.image_sets import ImageSetDraft
from productflow_backend.infrastructure.db.base import new_id, utcnow


def seed_history(engine, evidence):
    metadata = sa.MetaData()
    metadata.reflect(engine)
    now = utcnow()
    digest = "a" * 64
    picture = evidence / "preserved.png"
    Image.new("RGB", (32, 48), (10, 60, 90)).save(picture)
    sha = hashlib.sha256(picture.read_bytes()).hexdigest()

    def add(conn, table, **values):
        values = {"id": new_id(), "created_at": now, **values}
        conn.execute(metadata.tables[table].insert().values(**values))
        return values["id"]

    with engine.begin() as conn:
        for index, state in enumerate(("queued", "running", "succeeded", "failed", "unknown")):
            root = add(
                conn,
                "image_sets",
                updated_at=now,
                draft_revision=1,
                row_version=1,
                draft_json=ImageSetDraft().model_dump(),
            )
            add(
                conn,
                "image_set_assets",
                image_set_id=root,
                filename="preserved.png",
                original_path=f"{root}/raw",
                normalized_path=f"{root}/normalized",
                original_sha256=sha,
                normalized_sha256=sha,
                byte_size=picture.stat().st_size,
                mime_type="image/png",
                width=32,
                height=48,
                position=0,
                active=True,
            )
            plan = add(
                conn,
                "image_set_plan_versions",
                image_set_id=root,
                language="zh",
                source="manual",
                input_revision=1,
                input_hash=digest,
                schema_version=1,
                document_json={"language": "zh", "items": []},
            )
            item = add(conn, "image_set_items", image_set_id=root, kind="selling", number=1)
            generation = add(
                conn,
                "image_set_generations",
                image_set_id=root,
                plan_version_id=plan,
                language="zh",
                snapshot_json={"retained": state},
                input_hash=digest,
                accepted_by_label="synthetic history",
                state="finished",
                row_version=1,
                status_version=1,
                confirmation_mode="all",
            )
            position = add(
                conn,
                "image_set_generation_items",
                image_set_id=root,
                generation_id=generation,
                item_id=item,
                snapshot_json={"retained": state},
                input_hash=digest,
                row_version=1,
            )
            operation = add(
                conn,
                "execution_operations",
                image_set_id=root,
                image_set_item_id=item,
                image_set_generation_id=generation,
                image_set_generation_item_id=position,
                kind="image",
                purpose="initial",
                source_kind="image_set",
                release_id="synthetic-0045",
                accepted_at=now,
                authorization_snapshot_json={"fixture": True},
                input_snapshot_json={"retained": state},
                input_hash=digest,
                state=state,
                row_version=1,
            )
            attempt = add(conn, "execution_attempts", operation_id=operation)
            stage = add(
                conn,
                "execution_stages",
                attempt_id=attempt,
                stage_key="image",
                kind="model_image",
                state=state,
                claim_epoch=0,
                schedule_generation=1,
                queued_at=now,
                next_delivery_check_at=now,
                queue_deadline_at=now + timedelta(hours=1),
                input_hash=digest,
            )
            if state != "queued":
                # Synthetic ledger rows exercise all billing states. No request is made.
                cost = ("actual", "estimated", "unconfirmed", "unconfirmed")[index - 1]
                add(
                    conn,
                    "model_calls",
                    stage_id=stage,
                    modality="image",
                    purpose="initial",
                    transport_kind="real",
                    provider_kind="synthetic-ledger-only",
                    model_snapshot_json={"synthetic": True},
                    requested_candidate_count=1,
                    dispatch_intent_at=now,
                    outcome=state,
                    request_hash=digest,
                    cost_state=cost,
                    currency="USD",
                    cost_actual=Decimal("0.125") if cost == "actual" else None,
                    cost_estimated=Decimal("0.250") if cost == "estimated" else None,
                    wait_deadline_at=now + timedelta(hours=1),
                )
    return {"preserved.png": sha}


def history_snapshot(engine, columns=None):
    metadata = sa.MetaData()
    if columns is None:
        names = [name for name in sa.inspect(engine).get_table_names() if name != "alembic_version"]
        metadata.reflect(engine, only=names)
        with engine.connect() as conn:
            columns = {
                name: {
                    "columns": [column.name for column in table.columns],
                    "keys": [column.name for column in table.primary_key],
                    "values": [list(row) for row in conn.execute(sa.select(*table.primary_key.columns))],
                }
                for name, table in metadata.tables.items()
            }
    result = {}
    with engine.connect() as conn:
        for name, spec in columns.items():
            table = sa.Table(name, metadata, autoload_with=engine, extend_existing=True)
            query = sa.select(*(table.c[name] for name in spec["columns"]))
            query = query.where(sa.tuple_(*(table.c[key] for key in spec["keys"])).in_(spec["values"]))
            rows = [dict(row) for row in conn.execute(query).mappings()]
            serialized = sorted(json.dumps(row, sort_keys=True, default=str, ensure_ascii=False) for row in rows)
            result[name] = {"count": len(rows), "sha256": hashlib.sha256("\n".join(serialized).encode()).hexdigest()}
    return columns, result
