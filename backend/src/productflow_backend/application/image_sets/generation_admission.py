"""Unknown dispatches require acknowledgement, unlike ordinary work in another slot."""

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from productflow_backend.domain.model_execution import ExecutionConflict
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionOperation,
    ExecutionStage,
    ModelCall,
)


def uncertain_call_ids():
    return select(ExecutionAttempt.operation_id).join(ExecutionStage).join(ModelCall).where(
        ModelCall.transport_kind == "real",
        or_(ModelCall.outcome == "unknown", and_(
            ModelCall.outcome == "pending", ExecutionOperation.state.not_in(["queued", "running"]),
        )),
    ).correlate(ExecutionOperation)


def uncertain_request_ids(session: Session, root_id: str) -> list[str]:
    return list(session.scalars(select(ExecutionOperation.id).where(
        ExecutionOperation.image_set_id == root_id,
        ExecutionOperation.image_set_workflow_task.is_(None),
        or_(ExecutionOperation.state == "unknown", ExecutionOperation.id.in_(uncertain_call_ids())),
    )))


def acknowledged_unknowns(session: Session, root_id: str, acknowledge: bool) -> list[str]:
    ids = uncertain_request_ids(session, root_id)
    if ids and not acknowledge:
        raise ExecutionConflict("此前请求的结果或计费未知，请明确确认可能重复计费后再生成")
    return ids
