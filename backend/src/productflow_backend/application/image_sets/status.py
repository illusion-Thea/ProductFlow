from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from productflow_backend.application.image_sets.analysis import has_uncertain_request, is_cancelled
from productflow_backend.application.image_sets.drafts import get_image_set
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionEvent,
    ExecutionOperation,
    ExecutionStage,
    ModelCall,
)

ERROR_MESSAGES = {
    "invalid_image_set_workflow_result": "已收到文本响应，但结构、语言或来源校验未通过；响应与计费信息已保留。",
    "invalid_image_set_plan": "已收到模型响应，但策划条目、尺寸、语言标记或来源校验未通过。原始响应和费用信息已保留。",
    "invalid_image_set_analysis": "已收到模型响应，但商品信息格式、长度或来源校验未通过。原始响应和计费信息已保留。",
    "analysis_provider_auth_failed": "分析供应商拒绝了凭据或权限，请联系管理员检查配置后重新分析。",
    "analysis_provider_rate_limited": "分析供应商限流或额度不足，请检查供应商额度后再显式重试。",
    "analysis_provider_rejected": "分析供应商拒绝了请求，请检查模型能力与输入限制后重新分析。",
    "analysis_response_incomplete": "供应商返回的分析未完成，原始响应与用量已保留，请检查模型配置后重新分析。",
    "transport_outcome_unknown": "请求结果暂不确定，可能已计费。不会自动重新调用模型。",
    "dispatch_deadline_unknown": "请求超过等待期限，结果和费用尚未确认。",
    "queue_deadline": "排队超过期限，请检查分析服务；取消后可以重新分析。",
    "image_set_preflight_failed": "分析输入或已保存的供应商配置不可用，请检查素材和配置后取消重试。",
    "image_set_dispatch_disabled_or_quota_exhausted": "分析执行未启用或真实请求额度已用尽，请联系管理员。",
    "local_recovery_timed_out": "模型响应已收到，本地保存超过恢复期限；继续恢复不会调用模型。",
    "raw_response_unavailable": "模型响应已收到，但原始文件保存失败，请检查存储后恢复。",
    "local_recovery_ended_by_user": "已结束本地恢复，原请求记录和费用信息已保留。",
}


def analysis_status(session: Session, root_id: str) -> dict:
    root = get_image_set(session, root_id)
    operation = session.scalar(
        select(ExecutionOperation)
        .where(ExecutionOperation.image_set_id == root.id, ExecutionOperation.kind == "text",
               ExecutionOperation.image_set_workflow_task.is_(None))
        .options(
            defer(ExecutionOperation.input_snapshot_json),
            defer(ExecutionOperation.authorization_snapshot_json),
        )
        .order_by(ExecutionOperation.accepted_at.desc(), ExecutionOperation.id.desc())
        .limit(1)
    )
    result = {
        "id": root.id,
        "row_version": root.row_version,
        "draft_revision": root.draft_revision,
        "active_analysis_operation_id": root.active_analysis_operation_id,
        "active_planning_operation_id": root.active_planning_operation_id,
        "latest_analysis_id": root.latest_analysis_id,
        "operation": None,
        "has_uncertain_request": has_uncertain_request(session, root.id),
    }
    if operation is None:
        return result
    attempt = session.scalar(select(ExecutionAttempt).where(ExecutionAttempt.operation_id == operation.id))
    call = session.scalar(
        select(ModelCall)
        .join(ExecutionStage)
        .where(ExecutionStage.attempt_id == attempt.id)
        .options(
            defer(ModelCall.model_snapshot_json),
        )
    )
    provider, task_kind = session.execute(
        select(ExecutionOperation.input_snapshot_json["provider"],
               ExecutionOperation.input_snapshot_json["text_task"].as_string()).where(
            ExecutionOperation.id == operation.id,
        )
    ).one()
    event_type = session.scalar(
        select(ExecutionEvent.event_type)
        .where(
            ExecutionEvent.operation_id == operation.id,
            ExecutionEvent.event_type.in_(ERROR_MESSAGES),
        )
        .order_by(ExecutionEvent.created_at.desc())
        .limit(1)
    )
    error_code = attempt.outcome_reason or event_type
    result["operation"] = {
        "id": operation.id,
        "text_task": task_kind or "analysis",
        "state": operation.state,
        "row_version": operation.row_version,
        "cancel_requested": is_cancelled(session, operation),
        "error": (ERROR_MESSAGES.get(error_code, "").replace("分析", "策划") or None
                  if task_kind == "planning" else ERROR_MESSAGES.get(error_code)),
        "wait_closed": operation.wait_closed_at is not None,
        "model": provider["model"],
        "is_mock": provider["transport_kind"] == "stub",
        "request_id": call.provider_request_id if call else None,
        "request_outcome": call.outcome if call else None,
        "cost_state": call.cost_state if call else None,
        "cost_actual": str(call.cost_actual) if call and call.cost_actual is not None else None,
        "usage": call.usage_json if call else None,
    }
    return result
