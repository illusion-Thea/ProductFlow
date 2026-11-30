from __future__ import annotations

from sqlalchemy import select

from productflow_backend.application.composition.resources import read_font, text_snapshot
from productflow_backend.domain.model_execution import ExecutionConflict
from productflow_backend.infrastructure.db.prototype_models import PlanSnapshot, SlotPlan
from productflow_backend.infrastructure.poster.compositor import preflight_composition


def prepare_plan(session, task_id: str, plan_id: str) -> str | None:
    plan = session.get(PlanSnapshot, plan_id)
    if not plan or plan.task_id != task_id:
        raise ExecutionConflict("current_validated_plan_required")
    if "font" not in plan.template_ref_json:
        session.rollback()
        return None
    digest = plan.input_sha256
    snapshots = [
        text_snapshot(plan.template_ref_json, slot.copy_payload_json, slot.content_language)
        for slot in session.scalars(select(SlotPlan).where(SlotPlan.plan_id == plan.id))
    ]
    session.rollback()
    for snapshot in snapshots:
        preflight_composition(snapshot, read_font(snapshot))
    return digest
