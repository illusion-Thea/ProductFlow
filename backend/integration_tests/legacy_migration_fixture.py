"""Synthetic 0029 history, including linked successful outputs beside active work."""

import hashlib
import io
import json
from datetime import timedelta

import sqlalchemy as sa
from PIL import Image

from productflow_backend.infrastructure.db.base import new_id, utcnow
from productflow_backend.infrastructure.storage import LocalStorage

TABLES = (
    "products",
    "source_assets",
    "creative_briefs",
    "copy_sets",
    "poster_variants",
    "product_workflows",
    "workflow_nodes",
    "workflow_edges",
    "workflow_runs",
    "workflow_node_runs",
    "image_sessions",
    "image_session_assets",
    "image_session_rounds",
    "image_session_generation_tasks",
    "image_gallery_entries",
)
QUARANTINED_TABLES = {"workflow_nodes", "workflow_runs", "workflow_node_runs", "image_session_generation_tasks"}
STATES = ("queued", "running", "succeeded", "failed", "cancelled")


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode()
    ).hexdigest()


def snapshot(engine):
    metadata = sa.MetaData()
    with engine.connect() as connection:
        tables = {name: sa.Table(name, metadata, autoload_with=connection) for name in TABLES}
        rows = {
            name: [dict(row) for row in connection.execute(sa.select(table).order_by(table.c.id)).mappings()]
            for name, table in tables.items()
        }
    return json.loads(json.dumps(rows, default=str))


def file_hashes(paths):
    storage = LocalStorage()
    return {path: hashlib.sha256(storage.resolve(path).read_bytes()).hexdigest() for path in sorted(paths)}


def seed_legacy_history(engine):
    metadata = sa.MetaData()
    tables = {name: sa.Table(name, metadata, autoload_with=engine) for name in TABLES}
    now = utcnow() - timedelta(days=3)
    old = now - timedelta(days=1)
    storage = LocalStorage()
    files = []
    coverage = []
    with engine.begin() as connection:

        def put(table, **values):
            connection.execute(tables[table].insert().values(**values))

        for index, state in enumerate(STATES):
            content = io.BytesIO()
            Image.new("RGB", (32, 32), (30 + index * 20, 70, 120)).save(content, format="PNG")
            content = content.getvalue()
            product, source, brief, copy, edited, poster, workflow, context_node, image_node = [
                new_id() for _ in range(9)
            ]
            source_path = storage.save_product_upload(product, "synthetic-original.png", content)
            poster_path = storage.save_generated_image(product, "main_image", content)
            files.extend((source_path, poster_path))
            put(
                "products",
                id=product,
                name=f"Legacy {state}",
                category="synthetic",
                price="12.34",
                source_note="preserve evidence",
                created_at=old,
                updated_at=now,
            )
            put(
                "source_assets",
                id=source,
                product_id=product,
                kind="original_image",
                mime_type="image/png",
                original_filename="synthetic-original.png",
                storage_path=source_path,
                created_at=old,
            )
            put(
                "creative_briefs",
                id=brief,
                product_id=product,
                payload={"evidence": [source], "note": state},
                provider_name="synthetic-history",
                model_name="never-called",
                prompt_version="legacy-v1",
                created_at=old,
            )
            for identifier, status, version in ((copy, "confirmed", 1), (edited, "draft", 2)):
                put(
                    "copy_sets",
                    id=identifier,
                    product_id=product,
                    creative_brief_id=brief,
                    status=status,
                    structured_payload={"summary": f"保留-{state}-{version}", "version": version},
                    model_structured_payload={"summary": f"原文-{state}"},
                    provider_name="synthetic-history",
                    model_name="never-called",
                    prompt_version="legacy-v1",
                    created_at=old,
                    updated_at=now,
                    edited_at=now if version == 2 else None,
                    confirmed_at=old if version == 1 else None,
                )
            connection.execute(
                tables["products"]
                .update()
                .where(tables["products"].c.id == product)
                .values(current_confirmed_copy_set_id=copy)
            )
            put(
                "poster_variants",
                id=poster,
                product_id=product,
                copy_set_id=copy,
                kind="main_image",
                template_name="synthetic-history",
                mime_type="image/png",
                storage_path=poster_path,
                width=32,
                height=32,
                created_at=old,
            )
            put(
                "product_workflows",
                id=workflow,
                product_id=product,
                title=f"Preserve {state}",
                active=True,
                created_at=old,
                updated_at=now,
            )
            # 0029 has no queued WorkflowRun or cancelled WorkflowNode status.
            # Its real representation is running+queued node, and cancelled+failed/已取消.
            node_status = "failed" if state == "cancelled" else state
            run_status = "running" if state == "queued" else state
            failure = "已取消" if state == "cancelled" else "synthetic_failure" if state == "failed" else None
            output = {"images": [{"poster_variant_id": poster, "storage_path": poster_path}], "copy_set_id": copy}
            for identifier, kind, status, x, result in (
                (context_node, "product_context", "succeeded", 0, {"source_asset_ids": [source]}),
                (image_node, "image_generation", node_status, 400, output),
            ):
                put(
                    "workflow_nodes",
                    id=identifier,
                    workflow_id=workflow,
                    node_type=kind,
                    title=kind,
                    position_x=x,
                    position_y=index * 20,
                    config_json={"prompt": f"原指令-{state}", "source": source},
                    status=status,
                    output_json=result,
                    failure_reason=failure if kind == "image_generation" else None,
                    last_run_at=now,
                    created_at=old,
                    updated_at=now,
                )
            put(
                "workflow_edges",
                id=new_id(),
                workflow_id=workflow,
                source_node_id=context_node,
                target_node_id=image_node,
                source_handle="product",
                target_handle="image",
                created_at=old,
            )
            for historical in (True, False):
                run = new_id()
                terminal = historical or state not in {"queued", "running"}
                put(
                    "workflow_runs",
                    id=run,
                    workflow_id=workflow,
                    status="succeeded" if historical else run_status,
                    started_at=old if historical else now,
                    finished_at=now if terminal else None,
                    failure_reason=None if historical else failure,
                    is_retryable=not historical,
                    progress_metadata={"original": state, "historical": historical, "completed": 2 if terminal else 1},
                )
                for node in (context_node, image_node):
                    succeeded = historical or node == context_node or state == "succeeded"
                    put(
                        "workflow_node_runs",
                        id=new_id(),
                        workflow_run_id=run,
                        node_id=node,
                        status="succeeded" if succeeded else node_status,
                        output_json=output
                        if succeeded and node == image_node
                        else {"source_asset_ids": [source]}
                        if succeeded
                        else None,
                        failure_reason=None if succeeded else failure,
                        copy_set_id=copy if succeeded else None,
                        poster_variant_id=poster if succeeded and node == image_node else None,
                        started_at=old if historical else now,
                        finished_at=now if succeeded or terminal else None,
                    )

            root, reference, generated, round_id, task, group = [new_id() for _ in range(6)]
            reference_path = storage.save_image_session_reference(root, "reference.png", content)
            generated_path = storage.save_image_session_generated(root, content)
            files.extend((reference_path, generated_path))
            put("image_sessions", id=root, title=f"Legacy session {state}", created_at=old, updated_at=now)
            for identifier, kind, path in (
                (reference, "reference_upload", reference_path),
                (generated, "generated_image", generated_path),
            ):
                put(
                    "image_session_assets",
                    id=identifier,
                    session_id=root,
                    kind=kind,
                    original_filename=kind + ".png",
                    mime_type="image/png",
                    storage_path=path,
                    created_at=old,
                )
            put(
                "image_session_rounds",
                id=round_id,
                session_id=root,
                prompt=f"历史指令-{state}",
                assistant_message="保留历史结果",
                size="32x32",
                model_name="never-called",
                provider_name="synthetic-history",
                prompt_version="legacy-v1",
                provider_response_id=f"synthetic-response-{state}",
                previous_response_id="synthetic-previous",
                image_generation_call_id=f"synthetic-call-{state}",
                provider_request_json={"prompt": state, "references": [reference]},
                provider_output_json={"bytes": "retained"},
                generation_group_id=group,
                candidate_index=1,
                candidate_count=1,
                base_asset_id=reference,
                selected_reference_asset_ids=[reference],
                generated_asset_id=generated,
                created_at=old,
            )
            put(
                "image_session_generation_tasks",
                id=task,
                session_id=root,
                status=state,
                prompt=f"提交原文-{state}",
                size="32x32",
                base_asset_id=reference,
                selected_reference_asset_ids=[reference],
                tool_options={"quality": "high", "output_format": "png"},
                generation_count=1,
                completed_candidates=int(state == "succeeded"),
                active_candidate_index=1,
                progress_phase="legacy",
                progress_updated_at=now,
                provider_response_id=f"synthetic-task-{state}",
                provider_response_status=state,
                progress_metadata={"retain": [state, 1]},
                failure_reason=failure,
                result_generation_group_id=group if state == "succeeded" else None,
                created_at=old,
                started_at=now if state != "queued" else None,
                finished_at=now if state not in {"queued", "running"} else None,
                attempts=2,
                is_retryable=True,
            )
            put(
                "image_gallery_entries",
                id=new_id(),
                image_session_asset_id=generated,
                image_session_round_id=round_id,
                created_at=old,
            )
            coverage.append(
                {
                    "scenario": state,
                    "workflow_run_status": run_status,
                    "node_status": node_status,
                    "node_failure_reason": failure,
                    "session_status": state,
                }
            )
    return {"files": file_hashes(files), "coverage": coverage, "before": snapshot(engine)}
