from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.composition.resources import read_base, read_font, template_config, text_snapshot
from productflow_backend.application.contracts import CopyPayloadV2
from productflow_backend.application.execution.submission import accept_operation
from productflow_backend.application.prototype import authorization
from productflow_backend.domain.composition import CompositionError
from productflow_backend.domain.errors import NotFoundError
from productflow_backend.domain.model_execution import ExecutionConflict, canonical_hash, require_version
from productflow_backend.domain.prototype import require_live
from productflow_backend.infrastructure.db.base import new_id, utcnow
from productflow_backend.infrastructure.db.composition_models import (
    CompositeVersion,
    CompositionDraft,
    LayoutVersion,
    TextLayerVersion,
)
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionOperation,
)
from productflow_backend.infrastructure.db.execution_repository import has_blocking_item_operation, lock_task, locked
from productflow_backend.infrastructure.db.prototype_models import (
    PlanSnapshot,
    ProductionBatch,
    ProductionItem,
    SlotPlan,
)
from productflow_backend.infrastructure.poster.compositor import preflight_composition


def item_for_task(session: Session, task_id: str, item_id: str) -> ProductionItem:
    item = session.get(ProductionItem, item_id)
    if not item or session.get(ProductionBatch, item.batch_id).task_id != task_id:
        raise NotFoundError("composition_item_not_found")
    return item


def check_base(
    session: Session, task_id: str, item_id: str, artifact_id: str
) -> tuple[ExecutionArtifact, ExecutionOperation]:
    item_for_task(session, task_id, item_id)
    base = session.get(ExecutionArtifact, artifact_id)
    if not base or base.asset_kind != "base_image" or base.availability != "available" or base.is_late:
        raise ExecutionConflict("composition_base_unavailable")
    attempt = session.get(ExecutionAttempt, base.attempt_id)
    operation = session.get(ExecutionOperation, attempt.operation_id)
    if operation.prototype_task_id != task_id or operation.item_id != item_id or not operation.plan_id:
        raise ExecutionConflict("composition_base_owner_mismatch")
    plan = session.get(PlanSnapshot, operation.plan_id)
    if plan.status != "accepted":
        raise ExecutionConflict("current_accepted_plan_required")
    return base, operation


def draft_for_item(session: Session, task_id: str, item_id: str, draft_id: str) -> CompositionDraft:
    draft = session.get(CompositionDraft, draft_id)
    if not draft or (draft.task_id, draft.item_id) != (task_id, item_id):
        raise NotFoundError("composition_draft_not_found")
    return draft


def validate_parent(session: Session, parent_id: str | None, item_id: str, base_id: str) -> None:
    if parent_id:
        parent = session.get(CompositeVersion, parent_id)
        if not parent or parent.item_id != item_id or parent.base_artifact_id != base_id:
            raise ExecutionConflict("composition_parent_mismatch")


def create_draft(session: Session, task_id: str, item_id: str, payload: dict) -> CompositionDraft:
    task = lock_task(session, task_id)
    require_version(task.row_version, payload["expected_row_version"])
    require_live(task.business_state)
    _, operation = check_base(session, task_id, item_id, payload["base_artifact_id"])
    locked(session, ProductionItem, item_id)
    validate_parent(session, payload.get("parent_composite_id"), item_id, payload["base_artifact_id"])
    if payload["content_language"] != operation.input_snapshot_json["content_language"]:
        raise ExecutionConflict("composition_language_conflict")
    template_config(
        session, payload["template_version_id"], operation.input_snapshot_json["output_spec"], payload["parameters"]
    )
    draft = CompositionDraft(
        id=new_id(),
        task_id=task_id,
        item_id=item_id,
        base_artifact_id=payload["base_artifact_id"],
        parent_composite_id=payload.get("parent_composite_id"),
        content_language=payload["content_language"],
        copy_json=CopyPayloadV2.model_validate(payload["copy_payload"]).model_dump(mode="json"),
        template_version_id=payload["template_version_id"],
        params_json=payload["parameters"],
        row_version=1,
    )
    session.add(draft)
    task.row_version += 1
    task.status_version += 1
    session.flush()
    return draft


def update_draft(session: Session, task_id: str, item_id: str, draft_id: str, payload: dict) -> CompositionDraft:
    task = lock_task(session, task_id)
    require_live(task.business_state)
    draft = draft_for_item(session, task_id, item_id, draft_id)
    require_version(draft.row_version, payload["expected_row_version"])
    if draft.accepted_operation_id:
        raise ExecutionConflict("composition_draft_already_accepted")
    draft.copy_json = CopyPayloadV2.model_validate(payload["copy_payload"]).model_dump(mode="json")
    draft.params_json = payload["parameters"]
    draft.row_version += 1
    draft.preflight_input_sha256, draft.preflight_result_json = None, None
    task.row_version += 1
    task.status_version += 1
    return draft


def draft_snapshot(session: Session, draft: CompositionDraft) -> dict:
    base, operation = check_base(session, draft.task_id, draft.item_id, draft.base_artifact_id)
    config = template_config(
        session, draft.template_version_id, operation.input_snapshot_json["output_spec"], draft.params_json
    )
    return {
        **text_snapshot(config, draft.copy_json, draft.content_language),
        "base": {
            "id": base.id,
            "sha256": base.sha256,
            "storage_path": base.storage_path,
            "attempt_id": base.attempt_id,
        },
        "source_plan_id": operation.plan_id,
        "parent_composite_id": draft.parent_composite_id,
    }


def prepare_draft(session: Session, task_id: str, item_id: str, draft_id: str, expected_version: int) -> dict:
    draft = draft_for_item(session, task_id, item_id, draft_id)
    require_version(draft.row_version, expected_version)
    snapshot = draft_snapshot(session, draft)
    session.rollback()  # Never hold the read/accepting transaction during font/file I/O.
    result = {"input_sha256": canonical_hash(snapshot), "snapshot": snapshot, "ready": True, "diagnostics": []}
    try:
        read_base(snapshot)
        result["layout_report"] = preflight_composition(snapshot, read_font(snapshot))
    except CompositionError as exc:
        result.update(ready=False, diagnostics=[exc.diagnostic.as_dict()])
    return result


def store_preflight(
    session: Session, task_id: str, item_id: str, draft_id: str, version: int, prepared: dict
) -> CompositionDraft:
    task = lock_task(session, task_id)
    require_live(task.business_state)
    draft = draft_for_item(session, task_id, item_id, draft_id)
    require_version(draft.row_version, version)
    if draft.accepted_operation_id or canonical_hash(draft_snapshot(session, draft)) != prepared["input_sha256"]:
        raise ExecutionConflict("composition_preflight_stale")
    draft.preflight_input_sha256 = prepared["input_sha256"]
    draft.preflight_result_json = {k: v for k, v in prepared.items() if k != "snapshot"}
    return draft


def create_layers(
    session: Session, task_id: str, item_id: str, plan_id: str, snapshot: dict, actor: str
) -> tuple[str, str]:
    slot = session.scalar(select(SlotPlan).where(SlotPlan.plan_id == plan_id, SlotPlan.item_id == item_id))
    if slot is None:
        raise ExecutionConflict("composition_slot_plan_missing")
    parent = (
        session.get(CompositeVersion, snapshot["parent_composite_id"]) if snapshot.get("parent_composite_id") else None
    )
    content_hash = canonical_hash(
        {"copy": snapshot["copy_payload"], "blocks": snapshot["blocks"], "language": snapshot["content_language"]}
    )
    old_text = session.get(TextLayerVersion, parent.text_layer_version_id) if parent else None
    text = (
        old_text
        if old_text and old_text.content_sha256 == content_hash
        else TextLayerVersion(
            id=new_id(),
            task_id=task_id,
            item_id=item_id,
            slot_plan_id=slot.id,
            parent_id=old_text.id if old_text else None,
            content_language=snapshot["content_language"],
            source_copy_json=snapshot["copy_payload"],
            printable_blocks_json=snapshot["blocks"],
            content_sha256=content_hash,
            confirmed_at=utcnow(),
            confirmed_by_label=actor,
        )
    )
    session.add(text)
    layout = LayoutVersion(
        id=new_id(),
        task_id=task_id,
        item_id=item_id,
        parent_id=parent.layout_version_id if parent else None,
        template_version_id=snapshot["template"]["id"],
        output_spec_json=snapshot["output_spec"],
        resolved_params_json=snapshot["parameters"],
        renderer_config_json=snapshot["renderer"],
        sha256=canonical_hash({k: snapshot[k] for k in ("template", "font", "parameters", "output_spec", "renderer")}),
    )
    session.add(layout)
    session.flush()
    return text.id, layout.id


def confirm_draft(
    session: Session, task_id: str, item_id: str, draft_id: str, payload: dict, actor: str, prepared: dict
):
    task = lock_task(session, task_id)
    require_version(task.row_version, payload["expected_row_version"])
    require_live(task.business_state)
    locked(session, ProductionItem, item_id)
    draft = draft_for_item(session, task_id, item_id, draft_id)
    require_version(draft.row_version, payload["expected_draft_row_version"])
    snapshot = draft_snapshot(session, draft)
    if (
        draft.accepted_operation_id
        or not prepared["ready"]
        or not draft.preflight_result_json
        or not draft.preflight_result_json["ready"]
        or payload["content_language"] != draft.content_language
        or not (
            payload["input_sha256"]
            == prepared["input_sha256"]
            == draft.preflight_input_sha256
            == canonical_hash(snapshot)
        )
    ):
        raise ExecutionConflict("composition_confirmation_stale")
    base, source_operation = check_base(session, task_id, item_id, draft.base_artifact_id)
    source_attempt = session.get(ExecutionAttempt, base.attempt_id)
    if source_attempt.terminal_at is None or not (
        source_operation.state == "succeeded"
        or (source_operation.state == "failed" and source_attempt.outcome_reason == "local_recovery_ended_by_user")
    ):
        raise ExecutionConflict("composition_source_not_terminal")
    if has_blocking_item_operation(session, source_operation):
        raise ExecutionConflict("slot_already_active")
    text_id, layout_id = create_layers(session, task_id, item_id, snapshot["source_plan_id"], snapshot, actor)
    snapshot.update(text_layer_version_id=text_id, layout_version_id=layout_id)
    operation, _ = accept_operation(
        session,
        kind="local_composition",
        purpose="revision",
        snapshot={"composition": snapshot},
        authorization=authorization(actor, task_id),
        prototype_task_id=task_id,
        item_id=item_id,
        plan_id=snapshot["source_plan_id"],
        experiment_run_id=task.experiment_run_id,
        retry_of=source_attempt,
        parent_operation_id=source_operation.id,
        stage_kinds=[("compose", "local_compose")],
    )
    draft.accepted_operation_id = operation.id
    draft.row_version += 1
    task.row_version += 1
    from productflow_backend.application.execution.result_store import project_task

    project_task(session, operation)
    return operation
