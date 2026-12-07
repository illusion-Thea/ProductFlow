from __future__ import annotations

import base64
import hashlib
import json
from datetime import timedelta

from sqlalchemy import func, select

from productflow_backend.application.composition.resources import read_base, read_font
from productflow_backend.application.composition.submission import create_layers
from productflow_backend.application.execution.dispatch import cancelled
from productflow_backend.application.execution.result_store import project_task, schedule_local
from productflow_backend.config import get_settings
from productflow_backend.domain.composition import CompositionError
from productflow_backend.domain.model_execution import canonical_hash, expired
from productflow_backend.infrastructure.db.base import new_id, utcnow
from productflow_backend.infrastructure.db.composition_models import CompositeVersion
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionArtifact,
    ExecutionEvent,
    ExecutionStage,
    LocalRecoveryExecution,
)
from productflow_backend.infrastructure.db.execution_repository import append_event, lock_stage
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.poster.compositor import compose, renderer_config
from productflow_backend.infrastructure.storage import LocalStorage


def attach_to_base(session, operation, attempt, base: ExecutionArtifact) -> bool:
    config = operation.input_snapshot_json.get("composition")
    if (not config or not (operation.item_id or operation.image_set_item_id)
            or operation.kind != "image" or base.asset_kind != "base_image"):
        return False
    if session.scalar(
        select(ExecutionStage.id).where(ExecutionStage.attempt_id == attempt.id, ExecutionStage.stage_key == "compose")
    ):
        return True
    snapshot = {
        **config,
        "base": {
            "id": base.id,
            "sha256": base.sha256,
            "storage_path": base.storage_path,
            "attempt_id": base.attempt_id,
        },
        "source_plan_id": operation.plan_id,
        "parent_composite_id": config.get("parent_composite_id"),
    }
    if operation.image_set_item_id:
        from productflow_backend.application.image_sets.rendering import create_overlay_layers

        text_id, layout_id = create_overlay_layers(
            session, operation, snapshot, operation.authorization_snapshot_json["actor_label"],
        )
    elif operation.input_snapshot_json.get("mask_edit"):
        text_id, layout_id = config["text_layer_version_id"], config["layout_version_id"]
        snapshot["mask_edit"] = operation.input_snapshot_json["mask_edit"]
        snapshot["mask_asset_id"] = operation.input_snapshot_json["mask_asset_id"]
    else:
        text_id, layout_id = create_layers(
            session,
            operation.prototype_task_id,
            operation.item_id,
            operation.plan_id,
            snapshot,
            operation.authorization_snapshot_json["actor_label"],
        )
    snapshot.update(text_layer_version_id=text_id, layout_version_id=layout_id)
    append_event(
        session,
        "composition_input_frozen",
        f"composition-input:{attempt.id}",
        operation_id=operation.id,
        payload=snapshot,
    )
    stage = ExecutionStage(
        id=new_id(),
        attempt_id=attempt.id,
        stage_key="compose",
        kind="local_compose",
        state="queued",
        input_hash=operation.input_hash,
        schedule_generation=1,
        claim_epoch=0,
        next_delivery_check_at=utcnow(),
        queue_deadline_at=utcnow() + timedelta(seconds=get_settings().execution_queue_seconds),
    )
    session.add(stage)
    session.flush()
    schedule_local(session, operation, attempt, stage, "accepted_composition")
    operation.state = "running"
    return True


def accepted_snapshot(session, operation, attempt) -> dict:
    if operation.kind == "local_composition":
        return operation.input_snapshot_json["composition"]
    event = session.scalar(select(ExecutionEvent).where(ExecutionEvent.dedupe_key == f"composition-input:{attempt.id}"))
    if not event:
        raise CompositionError("composition_input_missing")
    return event.payload_json


def register_composite(session, operation, attempt, artifact: ExecutionArtifact, receipt: dict) -> CompositeVersion:
    existing = session.scalar(select(CompositeVersion).where(CompositeVersion.artifact_id == artifact.id))
    if existing:
        return existing
    snapshot = receipt["composition"]
    version = 1 + (
        session.scalar(
            select(func.max(CompositeVersion.version_no)).where(
                CompositeVersion.image_set_item_id == operation.image_set_item_id if operation.image_set_item_id
                else CompositeVersion.item_id == operation.item_id,
            )
        )
        or 0
    )
    row = CompositeVersion(
        id=new_id(),
        task_id=operation.prototype_task_id,
        item_id=operation.item_id,
        image_set_id=operation.image_set_id,
        image_set_item_id=operation.image_set_item_id,
        image_set_generation_id=operation.image_set_generation_id,
        image_set_generation_item_id=operation.image_set_generation_item_id,
        artifact_id=artifact.id,
        base_artifact_id=snapshot["base"]["id"],
        text_layer_version_id=snapshot["text_layer_version_id"],
        layout_version_id=snapshot["layout_version_id"],
        parent_composite_id=snapshot.get("parent_composite_id"),
        execution_attempt_id=attempt.id,
        origin_base_attempt_id=snapshot["base"]["attempt_id"],
        source_plan_id=operation.plan_id,
        input_sha256=canonical_hash(snapshot),
        output_sha256=artifact.sha256,
        version_no=version,
        is_original_composite=operation.purpose == "initial",
        layout_report_json=receipt["layout_report"],
    )
    session.add(row)
    session.flush()
    return row


def local_error(stage_id: str, recovery_id: str, epoch: int, error: Exception) -> None:
    with get_session_factory()() as session, session.begin():
        operation, _, stage = lock_stage(session, stage_id)
        recovery = session.get(LocalRecoveryExecution, recovery_id)
        if stage.claim_epoch != epoch or recovery.state != "running":
            return
        deterministic = isinstance(error, CompositionError)
        recovery.last_error = error.diagnostic.code if deterministic else "composition_storage_unavailable"
        if deterministic:
            stage.state, recovery.state, operation.state = "failed", "timed_out", "awaiting_local_decision"
            append_event(
                session,
                "composition_diagnostic",
                f"composition-error:{recovery.id}:{recovery.delivery_attempts}",
                operation_id=operation.id,
                payload=error.diagnostic.as_dict(),
            )
        else:
            stage.state, recovery.state = "queued", "queued"
            recovery.next_retry_at = utcnow() + timedelta(seconds=min(2 ** min(recovery.delivery_attempts, 4), 16))
            stage.next_delivery_check_at = recovery.next_retry_at
        project_task(session, operation)


def execute_compose(stage_id: str, generation: int) -> None:
    with get_session_factory()() as session, session.begin():
        operation, attempt, stage = lock_stage(session, stage_id)
        if stage.kind != "local_compose" or stage.state != "queued" or stage.schedule_generation != generation:
            return
        if (
            cancelled(session, operation)
            or attempt.terminal_at
            or operation.release_id != get_settings().execution_release_id
        ):
            return
        recovery = session.scalar(
            select(LocalRecoveryExecution)
            .where(LocalRecoveryExecution.stage_id == stage.id, LocalRecoveryExecution.state == "queued")
            .with_for_update()
        )
        if not recovery or expired(utcnow(), recovery.deadline_at):
            return
        snapshot = accepted_snapshot(session, operation, attempt)
        stage.state, stage.claim_token, recovery.state = "claimed", new_id(), "running"
        recovery.delivery_attempts += 1
        epoch, recovery_id, attempt_id = stage.claim_epoch, recovery.id, attempt.id
    # A single immutable bundle is the durable success receipt for the render step.
    # A crash after it is published never calls Pillow again for this stage/input.
    try:
        from productflow_backend.infrastructure.poster.overlay import compose_overlay, overlay_renderer_config

        overlay = snapshot["renderer"].get("version") == "image-set-overlay-v1"
        if snapshot["renderer"] != (overlay_renderer_config() if overlay else renderer_config()):
            raise CompositionError("render_config_mismatch", "renderer")
        storage = LocalStorage()
        bundle_path = f"spool/{attempt_id}/{stage_id}/composition.json"
        bundle_file = storage.resolve(bundle_path)
        if bundle_file.exists():
            bundle = json.loads(bundle_file.read_bytes())
            if bundle["input_sha256"] != canonical_hash(snapshot):
                raise CompositionError("composition_receipt_mismatch")
            output = base64.b64decode(bundle["png"], validate=True)
            if hashlib.sha256(output).hexdigest() != bundle["sha256"]:
                raise CompositionError("composition_receipt_mismatch")
            report = bundle["layout_report"]
        else:
            base_bytes = read_base(snapshot)
            comparison = None
            if snapshot.get("mask_edit"):
                from productflow_backend.infrastructure.image.masks import compare_result, read_saved_input

                comparison = compare_result(
                    read_saved_input(snapshot, "base"), read_saved_input(snapshot, "alpha"), base_bytes
                )
            output, report = (compose_overlay if overlay else compose)(snapshot, base_bytes, read_font(snapshot))
            if comparison is not None:
                report["mask_comparison"] = comparison
                report["mask_asset_id"] = snapshot["mask_asset_id"]
            bundle = {
                "input_sha256": canonical_hash(snapshot),
                "png": base64.b64encode(output).decode("ascii"),
                "sha256": hashlib.sha256(output).hexdigest(),
                "layout_report": report,
            }
            storage.save_execution_bytes(bundle_path, json.dumps(bundle, sort_keys=True).encode())
        path, digest = storage.save_execution_bytes(f"spool/{attempt_id}/{stage_id}/response.bin", output)
    except (CompositionError, OSError) as exc:
        local_error(stage_id, recovery_id, epoch, exc)
        return
    except (ValueError, KeyError, TypeError):
        local_error(stage_id, recovery_id, epoch, CompositionError("composition_receipt_invalid"))
        return
    with get_session_factory()() as session, session.begin():
        operation, attempt, stage = lock_stage(session, stage_id)
        recovery = session.get(LocalRecoveryExecution, recovery_id)
        stale = (
            stage.claim_epoch != epoch
            or recovery.state != "running"
            or expired(utcnow(), recovery.deadline_at)
            or attempt.terminal_at is not None
        )
        late = cancelled(session, operation) or stale
        receipt = {
            "path": path,
            "sha256": digest,
            "mime_type": "image/png",
            "asset_kind": "composite_image",
            "composition": snapshot,
            "layout_report": report,
        }
        append_event(
            session,
            "local_response_spooled",
            f"local-response:{attempt.id}:compose",
            operation_id=operation.id,
            payload=receipt,
        )
        store_stage = session.scalar(
            select(ExecutionStage).where(
                ExecutionStage.attempt_id == attempt.id, ExecutionStage.stage_key == "store:compose"
            )
        )
        if store_stage is None:
            store_stage = ExecutionStage(
                id=new_id(),
                attempt_id=attempt.id,
                stage_key="store:compose",
                kind="local_store",
                state="dispatch_blocked",
                input_hash=operation.input_hash,
                schedule_generation=1,
                claim_epoch=0,
                next_delivery_check_at=utcnow(),
                queue_deadline_at=stage.queue_deadline_at,
            )
            session.add(store_stage)
            session.flush()
        if late:
            artifact = session.scalar(select(ExecutionArtifact).where(ExecutionArtifact.stage_id == store_stage.id))
            if artifact is None:
                artifact = ExecutionArtifact(
                    id=new_id(),
                    stage_id=store_stage.id,
                    attempt_id=attempt.id,
                    artifact_index=1,
                    asset_kind="composite_image",
                    storage_path=path,
                    sha256=digest,
                    byte_size=len(output),
                    mime_type="image/png",
                    width=report["width"],
                    height=report["height"],
                    availability="available",
                    is_late=True,
                    feedback="undecided",
                )
                session.add(artifact)
                session.flush()
                register_composite(session, operation, attempt, artifact, receipt)
            append_event(
                session, "stale_local_result_archived", f"stale-compose:{recovery.id}", operation_id=operation.id
            )
            project_task(session, operation)
            return
        stage.state, recovery.state = "succeeded", "succeeded"
        store_stage.schedule_generation += 1
        schedule_local(session, operation, attempt, store_stage, "accepted_composition_store")
        project_task(session, operation)
