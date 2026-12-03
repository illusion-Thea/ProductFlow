from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from productflow_backend.application.image_sets import composition
from productflow_backend.infrastructure.db.execution_repository import idempotent
from productflow_backend.presentation.deps import get_session, require_verified_admin
from productflow_backend.presentation.routes.image_set_requests import require_matching_environment
from productflow_backend.presentation.schemas.image_set_generation import (
    CompositionDraftConfirm,
    CompositionDraftEdit,
    CompositionDraftResponse,
    CompositionDraftVersion,
)

router = APIRouter(prefix="/api/image-sets", tags=["image-sets"],
                   dependencies=[Depends(require_verified_admin), Depends(require_matching_environment)])


def draft_json(row) -> dict:
    return CompositionDraftResponse.model_validate(composition.draft_response(row)).model_dump(
        mode="json", by_alias=True,
    )


@router.post("/{image_set_id}/composites/{composite_id}/edit", response_model=CompositionDraftResponse, status_code=201)
def create_draft(
    image_set_id: UUID, composite_id: UUID, idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin), session: Session = Depends(get_session),
) -> JSONResponse:
    def action() -> tuple[int, dict]:
        return 201, draft_json(composition.create_draft(session, str(image_set_id), str(composite_id)))

    code, response = idempotent(session, actor=actor, route=f"image_sets:{image_set_id}:composites:{composite_id}:edit",
                                key=str(idempotency_key), payload={}, action=action)
    return JSONResponse(response, status_code=code)


@router.get("/{image_set_id}/compositions/{draft_id}", response_model=CompositionDraftResponse)
def read_draft(image_set_id: UUID, draft_id: UUID, session: Session = Depends(get_session)) -> dict:
    return composition.draft_response(composition.get_draft(session, str(image_set_id), str(draft_id)))


@router.patch("/{image_set_id}/compositions/{draft_id}", response_model=CompositionDraftResponse)
def save_draft(
    image_set_id: UUID, draft_id: UUID, payload: CompositionDraftEdit, idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin), session: Session = Depends(get_session),
) -> JSONResponse:
    def action() -> tuple[int, dict]:
        row = composition.update_draft(session, str(image_set_id), str(draft_id),
                                        payload.expected_draft_version, payload.copy_text, payload.layout)
        return 200, draft_json(row)

    code, response = idempotent(session, actor=actor, route=f"image_sets:{image_set_id}:compositions:{draft_id}:update",
                                key=str(idempotency_key), payload=payload.model_dump(mode="json", by_alias=True),
                                action=action)
    return JSONResponse(response, status_code=code)


@router.post("/{image_set_id}/compositions/{draft_id}/preflight", response_model=CompositionDraftResponse)
def preflight_draft(
    image_set_id: UUID, draft_id: UUID, payload: CompositionDraftVersion, idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin), session: Session = Depends(get_session),
) -> JSONResponse:
    prepared = {}

    def prepare() -> None:
        prepared.update(composition.prepare_draft(
            session, str(image_set_id), str(draft_id), payload.expected_draft_version,
        ))

    def action() -> tuple[int, dict]:
        return 200, draft_json(composition.store_preflight(session, str(image_set_id), str(draft_id),
                                                          payload.expected_draft_version, prepared))

    code, response = idempotent(session, actor=actor,
                                route=f"image_sets:{image_set_id}:compositions:{draft_id}:preflight",
                                key=str(idempotency_key), payload=payload.model_dump(), prepare=prepare, action=action)
    return JSONResponse(response, status_code=code)


@router.post("/{image_set_id}/compositions/{draft_id}/preview")
def preview_draft(
    image_set_id: UUID, draft_id: UUID, payload: CompositionDraftEdit, session: Session = Depends(get_session),
) -> Response:
    content = composition.preview_draft(session, str(image_set_id), str(draft_id), payload.expected_draft_version,
                                        payload.copy_text, payload.layout)
    return Response(content, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post("/{image_set_id}/compositions/{draft_id}/confirm", status_code=202)
def confirm_draft(
    image_set_id: UUID, draft_id: UUID, payload: CompositionDraftConfirm, idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin), session: Session = Depends(get_session),
) -> JSONResponse:
    prepared = {}

    def prepare() -> None:
        prepared.update(composition.prepare_draft(
            session, str(image_set_id), str(draft_id), payload.expected_draft_version,
        ))

    def action() -> tuple[int, dict]:
        operation = composition.confirm_draft(session, str(image_set_id), str(draft_id), payload.expected_draft_version,
                                              payload.input_sha256, payload.language, actor, prepared)
        return 202, {"operation_id": operation.id,
                     "draft": draft_json(composition.get_draft(session, str(image_set_id), str(draft_id)))}

    code, response = idempotent(session, actor=actor,
                                route=f"image_sets:{image_set_id}:compositions:{draft_id}:confirm",
                                key=str(idempotency_key), payload=payload.model_dump(), prepare=prepare, action=action)
    return JSONResponse(response, status_code=code)
