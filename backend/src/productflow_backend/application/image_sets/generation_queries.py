from __future__ import annotations

import hashlib

from sqlalchemy import case, select
from sqlalchemy.orm import Session, defer

from productflow_backend.application.image_sets.generation import get_generation
from productflow_backend.application.image_sets.generation_admission import acknowledged_unknowns
from productflow_backend.application.image_sets.rendering import COPY_LANGUAGES
from productflow_backend.application.image_sets.revision_sources import editable_prompt, image_operation
from productflow_backend.application.image_sets.status import ERROR_MESSAGES
from productflow_backend.domain.composition import CompositionError
from productflow_backend.domain.errors import NotFoundError
from productflow_backend.infrastructure.db.composition_models import CompositeVersion, LayoutVersion, TextLayerVersion
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionEvent,
    ExecutionOperation,
    ExecutionStage,
    ModelCall,
)
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGenerationItem, ImageSetItem
from productflow_backend.infrastructure.db.image_set_result_models import ImageSetFeedbackState, ImageSetSelectionState
from productflow_backend.infrastructure.storage import LocalStorage


def generation_summary(row) -> dict:
    return {key: getattr(row, key) for key in (
        "id", "image_set_id", "plan_version_id", "language", "created_at", "state", "row_version", "status_version",
        "kind", "source_composite_id", "confirmation_mode", "workflow_mode", "context_id",
    )} | {"cancel_requested": row.cancel_requested_at is not None}


def operation_response(session: Session, operation: ExecutionOperation) -> dict:
    attempt = session.scalar(select(ExecutionAttempt).where(ExecutionAttempt.operation_id == operation.id))
    stages = list(session.scalars(select(ExecutionStage).where(ExecutionStage.attempt_id == attempt.id)))
    call = session.scalar(select(ModelCall).join(ExecutionStage).where(ExecutionStage.attempt_id == attempt.id)
                          .options(defer(ModelCall.model_snapshot_json)))
    current = next((stage for stage in stages
                    if stage.state in {"queued", "claimed", "running", "dispatch_intent"}), None)
    error = ERROR_MESSAGES.get(attempt.outcome_reason)
    error = {
        "image_provider_auth_failed": "图片供应商拒绝了凭据或权限，请在设置中核对配置。",
        "image_provider_rate_limited": "图片供应商限流或额度不足，请检查额度后明确重试。",
        "image_provider_rejected": "图片供应商拒绝了本次输入，请检查模型能力、尺寸与输入限制。",
        "image_provider_outcome_unknown": "图片请求结果未知，可能已经计费；不会自动重试。",
        "provider_response_processing_failed": (
            "供应商已返回响应，但图片解析、下载或校验失败，可能已计费；不会自动重试。请凭请求编号核对结果。"
        ),
    }.get(attempt.outcome_reason, error)
    if operation.state in {"failed", "dispatch_blocked", "awaiting_local_decision"} and not error:
        error = ("本地排版或保存需要处理，可恢复原任务，不会再次调用模型。"
                 if operation.state == "awaiting_local_decision" else "此图执行未完成，请核对输入和服务状态后处理。")
    if operation.state == "unknown":
        error = "模型请求结果未知，可能已经计费。请先结束等待，再明确决定是否重试。"
    diagnostic = session.scalar(select(ExecutionEvent.payload_json).where(
        ExecutionEvent.operation_id == operation.id, ExecutionEvent.event_type == "composition_diagnostic",
    ).order_by(ExecutionEvent.created_at.desc()).limit(1))
    if diagnostic and operation.state == "awaiting_local_decision":
        error = "文字排版未完成，请检查字体、文字范围或布局，再继续本地恢复。"
    provider = session.scalar(select(ExecutionOperation.input_snapshot_json["provider"]).where(
        ExecutionOperation.id == operation.id,
    )) or {}
    return {
        "id": operation.id, "row_version": operation.row_version, "state": operation.state, "kind": operation.kind,
        "phase": current.kind if current else operation.state, "wait_closed": operation.wait_closed_at is not None,
        "error": error, "is_mock": provider.get("transport_kind", "stub") == "stub", "model": provider.get("model"),
        "request_id": call.provider_request_id if call else None, "cost_state": call.cost_state if call else None,
        "cost_actual": str(call.cost_actual) if call and call.cost_actual is not None else None,
        "usage": call.usage_json if call else None,
    }


def get_composite(session: Session, root_id: str, composite_id: str) -> CompositeVersion:
    row = session.get(CompositeVersion, composite_id)
    if row is None or row.image_set_id != root_id:
        raise NotFoundError("套图成品版本不存在")
    return row


def composite_response(session: Session, row: CompositeVersion) -> dict:
    artifact = session.get(ExecutionArtifact, row.artifact_id)
    native = row.render_mode == "native"
    text = session.get(TextLayerVersion, row.text_layer_version_id) if not native else None
    layout = session.get(LayoutVersion, row.layout_version_id) if not native else None
    feedback = session.get(ImageSetFeedbackState, row.id)
    base, image_request = image_operation(session, row)
    snapshot = image_request.input_snapshot_json
    prefix = f"/api/image-sets/{row.image_set_id}/composites/{row.id}"
    return {
        "id": row.id, "item_id": row.image_set_item_id, "generation_id": row.image_set_generation_id,
        "generation_item_id": row.image_set_generation_item_id, "version_no": row.version_no,
        "created_at": row.created_at, "render_mode": row.render_mode, "parent_composite_id": row.parent_composite_id,
        "context_id": get_generation(session, row.image_set_id, row.image_set_generation_id).context_id,
        "copy": snapshot["copy"] if native else text.source_copy_json["content"]["text"],
        "layout": None if native else layout.resolved_params_json,
        "language": snapshot["language"] if native else next(
            language for language, value in COPY_LANGUAGES.items() if value == text.content_language),
        "width": artifact.width, "height": artifact.height, "byte_size": artifact.byte_size,
        "sha256": row.output_sha256, "is_late": artifact.is_late,
        "preview_url": prefix + "/content", "download_url": prefix + "/download",
        "feedback": feedback.feedback if feedback else "undecided",
        "feedback_version": feedback.row_version if feedback else 0,
        "feedback_actor": feedback.actor_label if feedback else None,
        "feedback_updated_at": feedback.updated_at if feedback else None,
        "prompt": editable_prompt(snapshot), "base_artifact_id": None if native else base.id,
    }


def selection_response(session: Session, position: ImageSetGenerationItem) -> dict:
    state = session.get(ImageSetSelectionState, position.id)
    return {
        "image_set_id": position.image_set_id, "generation_id": position.generation_id,
        "generation_item_id": position.id, "composite_id": state.composite_id if state else None,
        "row_version": state.row_version if state else 0,
        "actor_label": state.actor_label if state else None, "updated_at": state.updated_at if state else None,
    }


def generation_response(session: Session, root_id: str, generation_id: str, *, status_only: bool = False) -> dict:
    generation = get_generation(session, root_id, generation_id)
    query = select(ImageSetGenerationItem, ImageSetItem, ExecutionOperation).join(
        ImageSetItem, ImageSetItem.id == ImageSetGenerationItem.item_id,
    ).outerjoin(ExecutionOperation, ExecutionOperation.id == ImageSetGenerationItem.latest_operation_id).where(
        ImageSetGenerationItem.generation_id == generation.id,
    ).order_by(case({"selling": 0, "scene": 1, "white": 2, "detail": 3}, value=ImageSetItem.kind), ImageSetItem.number)
    query = query.options(defer(ExecutionOperation.input_snapshot_json))
    if status_only:
        query = query.options(defer(ImageSetGenerationItem.snapshot_json))
    result = []
    for position, item, operation in session.execute(query):
        selection = session.get(ImageSetSelectionState, position.id)
        current_id = selection.composite_id if selection else None
        composite = session.scalar(select(CompositeVersion).where(
            CompositeVersion.image_set_generation_item_id == position.id,
        ).order_by(CompositeVersion.version_no.desc()).limit(1))
        value = {"id": position.id, "row_version": position.row_version,
                 "operation": operation_response(session, operation) if operation else None,
                 "selection_version": selection.row_version if selection else 0}
        if status_only:
            value["latest_composite_id"] = composite.id if composite else None
            value["current_composite_id"] = current_id
            latest_feedback = session.get(ImageSetFeedbackState, composite.id) if composite else None
            current_feedback = session.get(ImageSetFeedbackState, current_id) if current_id else None
            value["latest_feedback_version"] = latest_feedback.row_version if latest_feedback else 0
            value["current_feedback_version"] = current_feedback.row_version if current_feedback else 0
        else:
            snapshot = position.snapshot_json
            native = snapshot.get("render_mode") == "native"
            value.update(item_id=item.id, kind=item.kind, number=item.number, width=snapshot["width"],
                         height=snapshot["height"], purpose=snapshot["purpose"],
                         render_mode="native" if native else "local_overlay",
                         copy=snapshot["copy"] if native else snapshot["composition"]["copy"],
                         prompt=editable_prompt(snapshot),
                         layout=None if native else snapshot["composition"]["parameters"],
                         composite=composite_response(session, composite) if composite else None,
                         current_composite=composite_response(session, session.get(CompositeVersion, current_id))
                         if current_id else None)
        result.append(value)
    return {**generation_summary(generation), "items": result,
            "has_uncertain_request": bool(acknowledged_unknowns(session, root_id, True))}


def composite_bytes(session: Session, root_id: str, composite_id: str) -> tuple[bytes, str]:
    row = get_composite(session, root_id, composite_id)
    artifact = session.get(ExecutionArtifact, row.artifact_id)
    path, digest, size = artifact.storage_path, artifact.sha256, artifact.byte_size
    if artifact.availability != "available" or row.output_sha256 != digest:
        raise CompositionError("base_unavailable")
    session.rollback()
    try:
        content = LocalStorage().resolve(path).read_bytes()
    except OSError as exc:
        raise CompositionError("base_unavailable") from exc
    if len(content) != size or hashlib.sha256(content).hexdigest() != digest:
        raise CompositionError("base_unavailable")
    return content, digest
