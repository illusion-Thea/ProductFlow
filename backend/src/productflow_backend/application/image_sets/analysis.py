from __future__ import annotations

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from productflow_backend.application.execution.submission import accept_operation
from productflow_backend.application.image_sets.drafts import (
    active_assets,
    get_image_set,
    lock_image_set,
    require_editable,
)
from productflow_backend.config import get_runtime_settings, get_settings
from productflow_backend.domain.image_set_creative import creative_context
from productflow_backend.domain.image_sets import INFO_FIELDS, ImageSetDraft, ProductAnalysis, text_task_kind
from productflow_backend.domain.model_execution import ExecutionConflict, canonical_hash
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionEvent,
    ExecutionOperation,
    ExecutionStage,
    ModelCall,
)
from productflow_backend.infrastructure.db.execution_repository import append_event
from productflow_backend.infrastructure.db.image_set_models import ImageSet, ImageSetAnalysis
from productflow_backend.infrastructure.provider_config import snapshot_text_analysis_provider
from productflow_backend.infrastructure.text.image_set_analysis import ANALYSIS_INSTRUCTIONS, read_analysis_images


class AnalysisResponseFailure(ValueError):
    """A received provider refusal/incomplete output, with only a safe reason code."""


def require_execution_enabled() -> None:
    settings = get_settings()
    if (
        not settings.image_set_execution_enabled
        or settings.execution_environment_id == "disabled"
        or settings.execution_queue_name.endswith("disabled")
        or settings.execution_redis_namespace.endswith("disabled")
    ):
        raise ExecutionConflict("套图分析服务尚未启用，请配置独立执行环境并启动 worker、投递器和扫描器")


def real_request_count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(ModelCall).where(ModelCall.transport_kind == "real")) or 0


def validate_real_budget(session: Session, provider: dict) -> None:
    if provider["transport_kind"] == "real":
        settings = get_settings()
        if settings.prototype_execution_enabled or settings.execution_stub_only:
            raise ExecutionConflict("当前执行环境仅允许模拟请求，请先启用真实套图分析")
        if real_request_count(session) >= settings.image_set_real_request_limit:
            raise ExecutionConflict("套图真实请求额度未配置或已用尽，请联系管理员")


def asset_snapshot(asset) -> dict:
    return {
        "id": asset.id,
        "normalized_path": asset.normalized_path,
        "normalized_sha256": asset.normalized_sha256,
        "original_sha256": asset.original_sha256,
        "width": asset.width,
        "height": asset.height,
        "position": asset.position,
    }


def info_provenance(session: Session, root: ImageSet) -> dict:
    previous = session.get(ImageSetAnalysis, root.latest_analysis_id) if root.latest_analysis_id else None
    provenance = {}
    for key in INFO_FIELDS:
        original = previous.result_json[key] if previous else None
        provenance[key] = {
            "origin": (
                "previous_analysis" if original and original["text"] == root.draft_json["info"][key]
                else "user_edited" if original else "user_input"
            ),
            "analysis_id": previous.id if previous else None,
            "previous_sources": original["sources"] if original else [],
            "previous_unknowns": original["unknowns"] if original else [],
        }
    return provenance


def prepare_analysis(session: Session, root_id: str, expected_version: int) -> dict:
    require_execution_enabled()
    root = get_image_set(session, root_id)
    require_editable(root, expected_version)
    provider = snapshot_text_analysis_provider(session)
    validate_real_budget(session, provider)
    snapshot = {
        "schema_version": 1,
        "analysis_prompt_version": 4,
        "analysis_instructions": ANALYSIS_INSTRUCTIONS,
        "response_schema": ProductAnalysis.model_json_schema(),
        "source_kind": "image_set",
        "text_task": "analysis",
        "image_set_id": root.id,
        "source_draft_revision": root.draft_revision,
        "info": root.draft_json["info"],
        "info_provenance": info_provenance(session, root),
        "platform": root.draft_json["platform"],
        "language": root.draft_json["language"],
        "creative_context": creative_context(ImageSetDraft.model_validate(root.draft_json)),
        "provider": provider,
        "assets": [asset_snapshot(asset) for asset in active_assets(session, root.id)],
        "info_max_length": get_runtime_settings().image_set_info_max_length,
    }
    session.rollback()
    read_analysis_images(snapshot)
    return snapshot


def has_uncertain_request(session: Session, root_id: str) -> bool:
    return (
        session.scalar(
            select(ModelCall.id)
            .join(ExecutionStage)
            .join(ExecutionAttempt)
            .join(ExecutionOperation, ExecutionOperation.id == ExecutionAttempt.operation_id)
            .where(
                ExecutionOperation.image_set_id == root_id,
                ModelCall.outcome.in_(["pending", "unknown"]),
                ModelCall.transport_kind == "real",
            )
            .limit(1)
        )
        is not None
    )


def accept_analysis(
    session: Session,
    root_id: str,
    expected_version: int,
    snapshot: dict,
    actor: str,
    acknowledge_possible_duplicate_charge: bool = False,
) -> ExecutionOperation:
    require_execution_enabled()
    root = lock_image_set(session, root_id)
    require_editable(root, expected_version)
    if (
        root.draft_revision != snapshot["source_draft_revision"]
        or [asset_snapshot(asset) for asset in active_assets(session, root.id)] != snapshot["assets"]
        or snapshot_text_analysis_provider(session) != snapshot["provider"]
    ):
        raise ExecutionConflict("套图或模型配置已变化，请刷新后重新分析")
    if has_uncertain_request(session, root.id) and not acknowledge_possible_duplicate_charge:
        raise ExecutionConflict("上次请求可能已计费，重新分析需要确认可能重复计费")
    validate_real_budget(session, snapshot["provider"])
    operation, _ = accept_operation(
        session,
        kind="text",
        purpose="text",
        source_kind="image_set",
        image_set_id=root.id,
        snapshot=snapshot,
        authorization={
            "actor_kind": "shared_admin",
            "actor_label": actor,
            "access": "shared_verified_login",
            "acknowledge_possible_duplicate_charge": acknowledge_possible_duplicate_charge,
        },
    )
    root.active_analysis_operation_id = operation.id
    root.row_version += 1
    root.updated_at = utcnow()
    session.flush()
    return operation


def is_cancelled(session: Session, operation: ExecutionOperation) -> bool:
    return (
        session.scalar(
            select(ExecutionEvent.id).where(
                ExecutionEvent.dedupe_key == f"image-set-cancel:{operation.id}",
            )
        )
        is not None
    )


def project_analysis(session: Session, operation: ExecutionOperation) -> None:
    root = session.get(ImageSet, operation.image_set_id)
    for pointer in ("active_analysis_operation_id", "active_planning_operation_id"):
        if getattr(root, pointer) == operation.id and operation.state in {"succeeded", "failed", "cancelled"}:
            setattr(root, pointer, None)
            root.row_version += 1
            root.updated_at = utcnow()


def response_document(payload: bytes) -> dict:
    raw = json.loads(payload)
    if raw.get("http_status"):
        reason = {401: "analysis_provider_auth_failed", 403: "analysis_provider_auth_failed",
                  429: "analysis_provider_rate_limited"}.get(raw["http_status"], "analysis_provider_rejected")
        raise AnalysisResponseFailure(reason)
    if raw.get("status") != "completed":
        raise AnalysisResponseFailure("analysis_response_incomplete")
    parts = [
        part["text"]
        for entry in raw["output"]
        if entry.get("type") == "message"
        for part in entry["content"]
        if part.get("type") == "output_text"
    ]
    if len(parts) != 1:
        raise ValueError("analysis_requires_one_structured_result")
    return json.loads(parts[0])


def materialize_analysis(
    session: Session,
    operation: ExecutionOperation,
    artifact: ExecutionArtifact,
    payload: bytes,
    *,
    late: bool,
) -> None:
    existing = session.scalar(select(ImageSetAnalysis).where(ImageSetAnalysis.operation_id == operation.id))
    if existing:
        return
    result = ProductAnalysis.model_validate(response_document(payload))
    snapshot = operation.input_snapshot_json
    result.validate_sources(
        {asset["id"] for asset in snapshot["assets"]},
        input_info=snapshot["info"],
        provenance=snapshot.get("info_provenance", {}),
        downgrade_unbacked_user_input=snapshot.get("analysis_prompt_version", 1) >= 4,
    )
    info = result.product_info()
    if sum(len(value) for value in info.model_dump().values()) > snapshot["info_max_length"]:
        raise ValueError("analysis_exceeds_accepted_info_limit")
    analysis = ImageSetAnalysis(
        image_set_id=operation.image_set_id,
        operation_id=operation.id,
        artifact_id=artifact.id,
        input_revision=operation.source_draft_revision,
        input_hash=operation.input_hash,
        result_json=result.model_dump(),
    )
    session.add(analysis)
    session.flush()
    root = session.get(ImageSet, operation.image_set_id)
    if (
        not late
        and not is_cancelled(session, operation)
        and root.active_analysis_operation_id == operation.id
        and root.draft_revision == operation.source_draft_revision
    ):
        draft = ImageSetDraft.model_validate(root.draft_json)
        draft.info = info
        root.draft_json = draft.model_dump()
        root.draft_revision += 1
        root.latest_analysis_id = analysis.id
        append_event(
            session,
            "image_set_analysis_applied",
            f"image-set-applied:{operation.id}",
            operation_id=operation.id,
            payload={"analysis_id": analysis.id, "input_hash": canonical_hash(snapshot)},
        )


def settle_analysis(
    session: Session,
    operation: ExecutionOperation,
    attempt: ExecutionAttempt,
    stage: ExecutionStage,
    artifact: ExecutionArtifact,
    payload: bytes,
    *,
    late: bool,
) -> None:
    try:
        with session.begin_nested():
            if text_task_kind(operation.input_snapshot_json) == "planning":
                from productflow_backend.application.image_sets.planning import materialize_planning

                materialize_planning(session, operation, artifact, payload, late=late)
            else:
                materialize_analysis(session, operation, artifact, payload, late=late)
    except (ValueError, KeyError, TypeError) as error:
        invalid = ("invalid_image_set_plan" if operation.input_snapshot_json.get("text_task") == "planning"
                   else "invalid_image_set_analysis")
        reason = str(error) if isinstance(error, AnalysisResponseFailure) else invalid
        stage.state = "failed"
        attempt.outcome_reason = reason
        if isinstance(error, AnalysisResponseFailure):
            call = session.scalar(select(ModelCall).join(ExecutionStage).where(
                ExecutionStage.attempt_id == attempt.id,
            ))
            if call:
                call.outcome = "failed"
        if not late:
            operation.state = "failed"
            attempt.initial_outcome = attempt.initial_outcome or "failed"
            attempt.resolved_outcome, attempt.terminal_at = "failed", utcnow()
        append_event(
            session, reason, f"invalid-analysis:{operation.id}", operation_id=operation.id
        )
    else:
        if not late:
            operation.state = "succeeded"
            attempt.initial_outcome = attempt.initial_outcome or "succeeded"
            attempt.resolved_outcome, attempt.terminal_at = "succeeded", utcnow()
        else:
            append_event(session, "late_image_set_analysis", f"late-analysis:{operation.id}", operation_id=operation.id)
    project_analysis(session, operation)
