from __future__ import annotations

import base64
import binascii
import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.composition.queries import owned_composite
from productflow_backend.application.composition.resources import read_base, read_font, template_config, text_snapshot
from productflow_backend.application.composition.submission import check_base
from productflow_backend.application.execution.submission import accept_operation
from productflow_backend.application.prototype import authorization
from productflow_backend.config import get_settings
from productflow_backend.domain.errors import BusinessValidationError, NotFoundError
from productflow_backend.domain.model_execution import ExecutionConflict, canonical_hash, require_version
from productflow_backend.domain.prototype import require_live
from productflow_backend.infrastructure.db.base import new_id
from productflow_backend.infrastructure.db.composition_models import CompositeVersion, LayoutVersion, TextLayerVersion
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionOperation,
)
from productflow_backend.infrastructure.db.execution_repository import has_blocking_item_operation, lock_task
from productflow_backend.infrastructure.db.mask_models import MaskAsset
from productflow_backend.infrastructure.db.prototype_models import PlanSnapshot
from productflow_backend.infrastructure.image.masks import MAX_BYTES, normalize_base, png_bytes, prepare_inputs
from productflow_backend.infrastructure.image.masks import read_saved_input as read_input
from productflow_backend.infrastructure.poster.compositor import preflight_composition
from productflow_backend.infrastructure.storage import LocalStorage


def source(session: Session, task_id: str, item_id: str, payload: dict) -> tuple[
    CompositeVersion, ExecutionArtifact, ExecutionOperation, ExecutionOperation, ExecutionAttempt
]:
    parent = owned_composite(session, task_id, item_id, payload["parent_composite_id"])
    base, operation = check_base(session, task_id, item_id, payload["base_artifact_id"])
    artifact = session.get(ExecutionArtifact, parent.artifact_id)
    if parent.base_artifact_id != base.id or artifact.is_late or artifact.availability != "available":
        raise ExecutionConflict("mask_parent_mismatch")
    # The selected composite may itself be a local revision; anchor admission to that latest source.
    attempt = session.get(ExecutionAttempt, parent.execution_attempt_id)
    source_operation = session.get(ExecutionOperation, attempt.operation_id)
    if attempt.terminal_at is None or source_operation.state != "succeeded":
        raise ExecutionConflict("mask_source_not_terminal")
    if source_operation.release_id != get_settings().execution_release_id:
        raise ExecutionConflict("compatible_execution_release_unavailable")
    if has_blocking_item_operation(session, source_operation):
        raise ExecutionConflict("slot_already_active")
    return parent, base, operation, source_operation, attempt


def prepare(session: Session, task_id: str, item_id: str, payload: dict) -> dict:
    parent, base, operation, _, _ = source(session, task_id, item_id, payload)
    layout = session.get(LayoutVersion, parent.layout_version_id)
    text = session.get(TextLayerVersion, parent.text_layer_version_id)
    config = template_config(session, layout.template_version_id, layout.output_spec_json, layout.resolved_params_json)
    config["renderer"] = layout.renderer_config_json
    composition = text_snapshot(config, text.source_copy_json, text.content_language)
    composition.update(parent_composite_id=parent.id, text_layer_version_id=text.id, layout_version_id=layout.id)
    plan = session.get(PlanSnapshot, parent.source_plan_id)
    provider = plan.model_snapshot_json["image"]
    if provider.get("transport_kind") != "stub" or provider.get("provider_kind") != "mock":
        raise ExecutionConflict("mask_provider_capability_unavailable")
    snapshot = {"schema_version": 1, "provider": provider, "evidence": plan.evidence_snapshot_json,
                "content_language": text.content_language, "composition": composition,
                "output_spec": layout.output_spec_json, "source_plan_id": plan.id,
                "slot_index": operation.input_snapshot_json["slot_index"],
                "edit_prompt": payload["prompt"].strip(),
                "base_prompt": payload["prompt"].strip() + "\nEdit only the transparent area; no promotional text.",
                "source_base": {"id": base.id, "storage_path": base.storage_path, "sha256": base.sha256}}
    session.rollback()
    content = read_base({"base": snapshot["source_base"]})
    preflight_composition(composition, read_font(composition))
    uploaded = None
    if payload.get("alpha_png_base64"):
        try:
            uploaded = base64.b64decode(payload["alpha_png_base64"], validate=True)
        except (ValueError, binascii.Error) as exc:
            raise BusinessValidationError("mask_png_invalid") from exc
    # Explicit stub capability, bounded by the product limit; real adapters remain disabled.
    normalized, mask, report = prepare_inputs(content, payload, mask_png=uploaded, limit=MAX_BYTES)
    storage = LocalStorage()
    files = {}
    for name, raw in (("base", normalized), ("alpha", mask)):
        digest = hashlib.sha256(raw).hexdigest()
        path, _ = storage.save_execution_bytes(f"artifacts/mask-inputs/{digest}/{name}.png", raw)
        files[name] = {"storage_path": path, "sha256": digest, "byte_size": len(raw), "mime_type": "image/png"}
    snapshot["mask_edit"] = {**files, "report": report, "parent_composite_id": composition["parent_composite_id"],
                             "source_base_artifact_id": snapshot["source_base"]["id"],
                             "input_order": ["base", "product_original"], "mask_target": "base"}
    return snapshot


def save_prepared(session: Session, task_id: str, item_id: str, payload: dict, snapshot: dict) -> MaskAsset:
    task = lock_task(session, task_id)
    require_version(task.row_version, payload["expected_row_version"])
    require_live(task.business_state)
    source(session, task_id, item_id, payload)
    row = MaskAsset(id=new_id(), task_id=task_id, item_id=item_id, base_artifact_id=payload["base_artifact_id"],
                    parent_composite_id=payload["parent_composite_id"], input_sha256=canonical_hash(snapshot),
                    snapshot_json=snapshot)
    session.add(row)
    task.row_version += 1
    task.status_version += 1
    session.flush()
    return row


def owned_mask(session: Session, task_id: str, item_id: str, mask_id: str) -> MaskAsset:
    row = session.get(MaskAsset, mask_id)
    if not row or (row.task_id, row.item_id) != (task_id, item_id):
        raise NotFoundError("mask_not_found")
    return row


def verify_prepared(session: Session, task_id: str, item_id: str, mask_id: str) -> str:
    row = owned_mask(session, task_id, item_id, mask_id)
    snapshot, digest = row.snapshot_json, row.input_sha256
    session.rollback()
    read_input(snapshot, "base")
    read_input(snapshot, "alpha")
    read_base({"base": snapshot["source_base"]})
    preflight_composition(snapshot["composition"], read_font(snapshot["composition"]))
    return digest


def confirm(session: Session, task_id: str, item_id: str, mask_id: str, payload: dict, actor: str,
            checked_hash: str) -> ExecutionOperation:
    task = lock_task(session, task_id)
    require_version(task.row_version, payload["expected_row_version"])
    require_live(task.business_state)
    mask = owned_mask(session, task_id, item_id, mask_id)
    if payload["input_sha256"] != mask.input_sha256 or checked_hash != mask.input_sha256:
        raise ExecutionConflict("mask_confirmation_stale")
    _, _, _, previous, attempt = source(session, task_id, item_id, {
        "base_artifact_id": mask.base_artifact_id, "parent_composite_id": mask.parent_composite_id,
    })
    duplicate = session.scalar(select(ExecutionOperation.id).where(
        ExecutionOperation.prototype_task_id == task_id,
        ExecutionOperation.input_snapshot_json["mask_asset_id"].as_string() == mask.id,
    ))
    if duplicate:
        raise ExecutionConflict("mask_already_confirmed")
    operation, _ = accept_operation(
        session, kind="image", purpose="revision", snapshot={**mask.snapshot_json, "mask_asset_id": mask.id},
        authorization=authorization(actor, task_id), prototype_task_id=task_id, item_id=item_id,
        plan_id=mask.snapshot_json["source_plan_id"], experiment_run_id=task.experiment_run_id,
        retry_of=attempt, parent_operation_id=previous.id,
    )
    task.row_version += 1
    from productflow_backend.application.execution.result_store import project_task

    project_task(session, operation)
    return operation


def response(row: MaskAsset) -> dict:
    url = f"/api/prototype-tasks/{row.task_id}/items/{row.item_id}/masks/{row.id}"
    return {"id": row.id, "item_id": row.item_id, "base_artifact_id": row.base_artifact_id,
            "parent_composite_id": row.parent_composite_id, "input_sha256": row.input_sha256,
            "report": row.snapshot_json["mask_edit"]["report"], "base_url": url + "/base",
            "alpha_url": url + "/alpha", "prompt": row.snapshot_json.get("edit_prompt",
                row.snapshot_json["base_prompt"].removesuffix(
                    "\nEdit only the transparent area; no promotional text."))}


def base_preview(session: Session, task_id: str, item_id: str, base_id: str) -> bytes:
    base, _ = check_base(session, task_id, item_id, base_id)
    snapshot = {"base": {"sha256": base.sha256, "storage_path": base.storage_path}}
    session.rollback()
    image, _ = normalize_base(read_base(snapshot))
    return png_bytes(image)
