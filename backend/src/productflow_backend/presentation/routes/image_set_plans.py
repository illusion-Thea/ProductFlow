from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.image_sets.drafts import get_image_set
from productflow_backend.application.image_sets.planning import accept_planning, prepare_planning
from productflow_backend.application.image_sets.plans import save_plan, select_plan
from productflow_backend.application.image_sets.status import analysis_status
from productflow_backend.domain.image_sets import ImageSetLanguage
from productflow_backend.infrastructure.db.execution_repository import idempotent
from productflow_backend.infrastructure.db.image_set_models import ImageSetPlanVersion
from productflow_backend.presentation.deps import get_session, require_verified_admin
from productflow_backend.presentation.image_set_serialization import current_plan_response, plan_version_response
from productflow_backend.presentation.routes.image_set_requests import require_matching_environment
from productflow_backend.presentation.schemas.image_sets import (
    ImageSetAnalysisRequest,
    ImageSetPlanResponse,
    ImageSetPlanSaveRequest,
    ImageSetPlanSelectionRequest,
    ImageSetPlanVersionResponse,
)

router = APIRouter(prefix="/api/image-sets", tags=["image-sets"],
                   dependencies=[Depends(require_verified_admin), Depends(require_matching_environment)])


@router.get("/{image_set_id}/plans", response_model=ImageSetPlanResponse)
def get_plan(
    image_set_id: UUID, language: ImageSetLanguage, session: Session = Depends(get_session),
) -> ImageSetPlanResponse:
    return current_plan_response(session, get_image_set(session, str(image_set_id)), language)


@router.post("/{image_set_id}/plans", response_model=ImageSetPlanResponse)
def save_plan_draft(
    image_set_id: UUID, payload: ImageSetPlanSaveRequest, idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin), session: Session = Depends(get_session),
) -> JSONResponse:
    def action() -> tuple[int, dict]:
        save_plan(session, str(image_set_id), payload.expected_row_version, payload.edits,
                  str(payload.expected_plan_id) if payload.expected_plan_id else None)
        return 200, current_plan_response(
            session, get_image_set(session, str(image_set_id)), payload.edits.language,
        ).model_dump(mode="json")

    code, response = idempotent(
        session, actor=actor, route=f"image_sets:{image_set_id}:plans", key=str(idempotency_key),
        payload=payload.model_dump(mode="json"), action=action,
    )
    return JSONResponse(response, status_code=code)


@router.get("/{image_set_id}/plans/history", response_model=list[ImageSetPlanVersionResponse])
def list_plan_versions(
    image_set_id: UUID, language: ImageSetLanguage, offset: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100), session: Session = Depends(get_session),
) -> list[ImageSetPlanVersionResponse]:
    get_image_set(session, str(image_set_id))
    versions = session.scalars(select(ImageSetPlanVersion).where(
        ImageSetPlanVersion.image_set_id == str(image_set_id), ImageSetPlanVersion.language == language,
    ).order_by(ImageSetPlanVersion.created_at.desc(), ImageSetPlanVersion.id.desc()).offset(offset).limit(limit))
    return [plan_version_response(version) for version in versions]


@router.post("/{image_set_id}/plan-selection", response_model=ImageSetPlanResponse)
def select_plan_version(
    image_set_id: UUID, payload: ImageSetPlanSelectionRequest, idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin), session: Session = Depends(get_session),
) -> JSONResponse:
    def action() -> tuple[int, dict]:
        version = select_plan(session, str(image_set_id), payload.expected_row_version,
                              str(payload.expected_plan_id) if payload.expected_plan_id else None,
                              str(payload.selected_version_id))
        return 200, current_plan_response(
            session, get_image_set(session, str(image_set_id)), version.language,
        ).model_dump(mode="json")

    code, response = idempotent(
        session, actor=actor, route=f"image_sets:{image_set_id}:plan-selection", key=str(idempotency_key),
        payload=payload.model_dump(mode="json"), action=action,
    )
    return JSONResponse(response, status_code=code)


@router.get("/{image_set_id}/plans/{version_id}", response_model=ImageSetPlanVersionResponse)
def get_plan_version(
    image_set_id: UUID, version_id: UUID, session: Session = Depends(get_session),
) -> ImageSetPlanVersionResponse:
    version = session.get(ImageSetPlanVersion, str(version_id))
    if version is None or version.image_set_id != str(image_set_id):
        raise HTTPException(404, "套图策划版本不存在")
    return plan_version_response(version)


@router.post("/{image_set_id}/planning", status_code=202)
def submit_planning(
    image_set_id: UUID, payload: ImageSetAnalysisRequest, idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin), session: Session = Depends(get_session),
) -> JSONResponse:
    prepared = {}

    def prepare() -> None:
        prepared.update(prepare_planning(session, str(image_set_id), payload.expected_row_version))

    def action() -> tuple[int, dict]:
        operation = accept_planning(
            session, str(image_set_id), payload.expected_row_version, prepared, actor,
            payload.acknowledge_possible_duplicate_charge,
        )
        return 202, {"operation_id": operation.id, "status": analysis_status(session, str(image_set_id))}

    code, response = idempotent(
        session, actor=actor, route=f"image_sets:{image_set_id}:planning", key=str(idempotency_key),
        payload=payload.model_dump(), prepare=prepare, action=action,
    )
    return JSONResponse(response, status_code=code)
