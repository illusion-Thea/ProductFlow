from sqlalchemy import select

from productflow_backend.infrastructure.db.composition_models import CompositeVersion
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation
from productflow_backend.infrastructure.db.prototype_models import ProductionBatch, ProductionItem


def project_composition_task(session, task) -> None:
    """Project current technical work; this does not adopt outputs or settle R0."""
    session.flush()
    rows = list(
        session.scalars(
            select(ExecutionOperation)
            .where(
                ExecutionOperation.prototype_task_id == task.id,
                ExecutionOperation.kind.in_(["image", "local_composition"]),
            )
            .order_by(ExecutionOperation.created_at, ExecutionOperation.id)
        )
    )
    active = [row for row in rows if row.state in {"queued", "running"}]
    if active:
        task.business_state = "generating" if any(row.purpose == "initial" for row in active) else "revising"
        task.issue_code = None
        return
    # A successful revision resolves an earlier local failure for the same slot.
    latest = {row.item_id or row.id: row for row in rows}
    unresolved = any(row.state != "succeeded" for row in latest.values())
    count = len(set(session.scalars(select(CompositeVersion.item_id).where(CompositeVersion.task_id == task.id))))
    started = session.scalar(
        select(ProductionItem.id)
        .join(ProductionBatch)
        .where(
            ProductionBatch.task_id == task.id,
            ProductionItem.first_attempt_id.is_not(None),
        )
    )
    if count == 10 and started and not unresolved:
        task.business_state, task.issue_code = "awaiting_output_confirmation", None
    else:
        task.business_state = "needs_attention"
        task.issue_code = "execution_needs_attention" if unresolved else "composition_incomplete"
