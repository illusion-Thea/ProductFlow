"""Select and confirm a single reference-guided plan without queueing model work."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from productflow_backend.application.image_sets import reference_analysis
from productflow_backend.infrastructure.db.execution_repository import idempotent
from productflow_backend.presentation.deps import get_session, require_verified_admin
from productflow_backend.presentation.image_set_workflow_serialization import draft_response
from productflow_backend.presentation.routes.image_set_workflows import require_workflow_environment
from productflow_backend.presentation.schemas.image_set_workflows import SlotDraftResponse, SlotPlanConfirmation

router = APIRouter(
    prefix="/api/image-sets",
    tags=["image-sets"],
    dependencies=[Depends(require_verified_admin), Depends(require_workflow_environment)],
)


@router.post(
    "/{image_set_id}/workflow-contexts/{context_id}/items/{item_id}/{action_name}", response_model=SlotDraftResponse
)
def change_plan(
    image_set_id: UUID,
    context_id: UUID,
    item_id: UUID,
    action_name: Literal["prompt-selection", "plan-confirmations"],
    payload: SlotPlanConfirmation,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
):
    inputs = payload.model_dump(mode="json")

    def action():
        function = (
            reference_analysis.select_candidate
            if action_name == "prompt-selection"
            else reference_analysis.confirm_plan
        )
        row = function(session, str(image_set_id), str(context_id), str(item_id), inputs)
        return 200, draft_response(row).model_dump(mode="json")

    code, response = idempotent(
        session,
        actor=actor,
        route=f"image_sets:{image_set_id}:workflow:{context_id}:{item_id}:{action_name}",
        key=str(idempotency_key),
        payload=inputs,
        action=action,
    )
    return JSONResponse(response, status_code=code)
