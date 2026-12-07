from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.image_sets.generation_queries import (
    composite_response,
    get_composite,
    selection_response,
)
from productflow_backend.application.image_sets.results import get_position, set_feedback, set_selection
from productflow_backend.infrastructure.db.composition_models import CompositeVersion
from productflow_backend.infrastructure.db.execution_repository import idempotent
from productflow_backend.infrastructure.db.image_set_result_models import ImageSetFeedbackEvent, ImageSetSelectionEvent
from productflow_backend.presentation.deps import get_session, require_verified_admin
from productflow_backend.presentation.routes.image_set_requests import require_matching_environment
from productflow_backend.presentation.schemas.image_set_results import (
    FeedbackEventResponse,
    FeedbackRequest,
    FeedbackResponse,
    SelectionEventResponse,
    SelectionRequest,
    SelectionResponse,
)

router = APIRouter(prefix="/api/image-sets", tags=["image-sets"],
                   dependencies=[Depends(require_verified_admin), Depends(require_matching_environment)])


@router.put("/{image_set_id}/composites/{composite_id}/feedback", response_model=FeedbackResponse)
def update_feedback(
    image_set_id: UUID, composite_id: UUID, payload: FeedbackRequest, idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin), session: Session = Depends(get_session),
) -> JSONResponse:
    root_id, version_id = str(image_set_id), str(composite_id)

    def action() -> tuple[int, dict]:
        set_feedback(session, root_id, version_id, payload.expected_feedback_version,
                     payload.feedback, actor, payload.reason)
        version = get_composite(session, root_id, version_id)
        position = get_position(session, root_id, version.image_set_generation_id, version.image_set_generation_item_id)
        return 200, FeedbackResponse.model_validate({
            "composite": composite_response(session, version), "selection": selection_response(session, position),
        }).model_dump(mode="json")

    code, result = idempotent(session, actor=actor, route=f"image_sets:{root_id}:composites:{version_id}:feedback",
                              key=str(idempotency_key), payload=payload.model_dump(mode="json"), action=action)
    return JSONResponse(result, status_code=code)


@router.get("/{image_set_id}/composites/{composite_id}/feedback-history", response_model=list[FeedbackEventResponse])
def feedback_history(
    image_set_id: UUID, composite_id: UUID, offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100), session: Session = Depends(get_session),
) -> list[FeedbackEventResponse]:
    version = get_composite(session, str(image_set_id), str(composite_id))
    return [FeedbackEventResponse.model_validate(row, from_attributes=True) for row in session.scalars(
        select(ImageSetFeedbackEvent).where(ImageSetFeedbackEvent.composite_id == version.id)
        .order_by(ImageSetFeedbackEvent.revision.desc()).offset(offset).limit(limit)
    )]


@router.put("/{image_set_id}/generations/{generation_id}/items/{position_id}/selection",
            response_model=SelectionResponse)
def update_selection(
    image_set_id: UUID, generation_id: UUID, position_id: UUID, payload: SelectionRequest,
    idempotency_key: UUID = Header(), actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> JSONResponse:
    root_id, round_id, item_id = str(image_set_id), str(generation_id), str(position_id)

    def action() -> tuple[int, dict]:
        set_selection(session, root_id, round_id, item_id, payload.expected_selection_version,
                      str(payload.composite_id) if payload.composite_id else None, actor, payload.reason)
        position = get_position(session, root_id, round_id, item_id)
        return 200, SelectionResponse.model_validate(selection_response(session, position)).model_dump(mode="json")

    code, result = idempotent(session, actor=actor,
                              route=f"image_sets:{root_id}:generations:{round_id}:items:{item_id}:selection",
                              key=str(idempotency_key), payload=payload.model_dump(mode="json"), action=action)
    return JSONResponse(result, status_code=code)


@router.get("/{image_set_id}/generations/{generation_id}/items/{position_id}/selection-history",
            response_model=list[SelectionEventResponse])
def selection_history(
    image_set_id: UUID, generation_id: UUID, position_id: UUID, offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100), session: Session = Depends(get_session),
) -> list[SelectionEventResponse]:
    position = get_position(session, str(image_set_id), str(generation_id), str(position_id))
    events = list(session.scalars(
        select(ImageSetSelectionEvent).where(ImageSetSelectionEvent.generation_item_id == position.id)
        .order_by(ImageSetSelectionEvent.revision.desc()).offset(offset).limit(limit)
    ))
    versions = dict(session.execute(select(CompositeVersion.id, CompositeVersion.version_no).where(
        CompositeVersion.id.in_([event.composite_id for event in events if event.composite_id]),
    )).all())
    return [SelectionEventResponse.model_validate(row, from_attributes=True).model_copy(
        update={"version_no": versions.get(row.composite_id)},
    ) for row in events]
