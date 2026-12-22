from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, defer
from starlette.background import BackgroundTask

from productflow_backend.application.image_sets.downloads import record_completed_download
from productflow_backend.application.image_sets.drafts import get_image_set
from productflow_backend.application.image_sets.generation import accept_generation, prepare_generation
from productflow_backend.application.image_sets.generation_actions import cancel_generation, generation_operation_action
from productflow_backend.application.image_sets.generation_queries import (
    composite_bytes,
    composite_response,
    generation_response,
    generation_summary,
    get_composite,
)
from productflow_backend.application.image_sets.generation_slots import confirm_slot, prepare_slot, save_slot
from productflow_backend.infrastructure.db.base import new_id
from productflow_backend.infrastructure.db.composition_models import CompositeVersion
from productflow_backend.infrastructure.db.execution_repository import idempotent
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGeneration
from productflow_backend.presentation.deps import get_session, require_verified_admin
from productflow_backend.presentation.routes.image_set_exports import router as exports_router
from productflow_backend.presentation.routes.image_set_requests import require_matching_environment
from productflow_backend.presentation.schemas.image_set_generation import (
    CompositeResponse,
    GenerationActionRequest,
    GenerationCancelRequest,
    GenerationRequest,
    GenerationResponse,
    GenerationSlotConfirm,
    GenerationSlotEdit,
    GenerationStatusResponse,
    GenerationSummary,
)

router = APIRouter(
    prefix="/api/image-sets",
    tags=["image-sets"],
    dependencies=[Depends(require_verified_admin), Depends(require_matching_environment)],
)
router.include_router(exports_router)


@router.patch("/{image_set_id}/generations/{generation_id}/items/{item_id}", response_model=GenerationResponse)
def save_slot_plan(
    image_set_id: UUID,
    generation_id: UUID,
    item_id: UUID,
    payload: GenerationSlotEdit,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> JSONResponse:
    root_id, round_id, position_id = str(image_set_id), str(generation_id), str(item_id)

    def action() -> tuple[int, dict]:
        save_slot(
            session, root_id, round_id, position_id, payload.expected_item_version, payload.copy_text, payload.prompt
        )
        return 200, GenerationResponse.model_validate(generation_response(session, root_id, round_id)).model_dump(
            mode="json"
        )

    code, response = idempotent(
        session,
        actor=actor,
        route=f"image_sets:{root_id}:slots:{round_id}:{position_id}:save",
        key=str(idempotency_key),
        payload=payload.model_dump(mode="json", by_alias=True),
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.post(
    "/{image_set_id}/generations/{generation_id}/items/{item_id}/confirm",
    response_model=GenerationResponse,
    status_code=202,
)
def confirm_slot_plan(
    image_set_id: UUID,
    generation_id: UUID,
    item_id: UUID,
    payload: GenerationSlotConfirm,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> JSONResponse:
    root_id, round_id, position_id = str(image_set_id), str(generation_id), str(item_id)
    prepared: dict = {}

    def prepare() -> None:
        prepared.update(prepare_slot(session, root_id, round_id, position_id, payload.expected_item_version))

    def action() -> tuple[int, dict]:
        confirm_slot(
            session,
            root_id,
            round_id,
            position_id,
            payload.expected_item_version,
            prepared,
            actor,
            payload.acknowledge_possible_duplicate_charge,
        )
        return 202, GenerationResponse.model_validate(generation_response(session, root_id, round_id)).model_dump(
            mode="json"
        )

    code, response = idempotent(
        session,
        actor=actor,
        route=f"image_sets:{root_id}:slots:{round_id}:{position_id}:confirm",
        key=str(idempotency_key),
        payload=payload.model_dump(mode="json"),
        prepare=prepare,
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.post("/{image_set_id}/generations", response_model=GenerationResponse, status_code=202)
def confirm_generation(
    image_set_id: UUID,
    payload: GenerationRequest,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> JSONResponse:
    root_id, prepared = str(image_set_id), {}

    def prepare() -> None:
        prepared.update(
            prepare_generation(
                session,
                root_id,
                payload.expected_row_version,
                str(payload.plan_version_id),
                payload.language,
                payload.position_key,
            )
        )

    def action() -> tuple[int, dict]:
        generation = accept_generation(
            session,
            root_id,
            payload.expected_row_version,
            prepared,
            actor,
            payload.acknowledge_possible_duplicate_charge,
        )
        return 202, GenerationResponse.model_validate(
            generation_response(session, root_id, generation.id),
        ).model_dump(mode="json")

    code, response = idempotent(
        session,
        actor=actor,
        route=f"image_sets:{root_id}:generations",
        key=str(idempotency_key),
        payload=payload.model_dump(mode="json", exclude={"position_key"} if payload.position_key is None else set()),
        prepare=prepare,
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.get("/{image_set_id}/generations", response_model=list[GenerationSummary])
def list_generations(
    image_set_id: UUID,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(get_session),
) -> list[dict]:
    get_image_set(session, str(image_set_id))
    return [
        generation_summary(row)
        for row in session.scalars(
            select(ImageSetGeneration)
            .where(
                ImageSetGeneration.image_set_id == str(image_set_id),
            )
            .order_by(ImageSetGeneration.created_at.desc(), ImageSetGeneration.id.desc())
            .offset(offset)
            .limit(limit)
            .options(defer(ImageSetGeneration.snapshot_json))
        )
    ]


@router.get("/{image_set_id}/generations/active", response_model=GenerationStatusResponse | None)
def active_generation(image_set_id: UUID, session: Session = Depends(get_session)) -> dict | None:
    root_id = str(image_set_id)
    get_image_set(session, root_id)
    active_id = session.scalar(
        select(ImageSetGeneration.id).where(
            ImageSetGeneration.image_set_id == root_id,
            ImageSetGeneration.state == "active",
        )
    )
    return generation_response(session, root_id, active_id, status_only=True) if active_id else None


@router.get("/{image_set_id}/generations/{generation_id}", response_model=GenerationResponse)
def get_generation(
    image_set_id: UUID,
    generation_id: UUID,
    session: Session = Depends(get_session),
) -> dict:
    return generation_response(session, str(image_set_id), str(generation_id))


@router.get("/{image_set_id}/generations/{generation_id}/status", response_model=GenerationStatusResponse)
def get_generation_status(
    image_set_id: UUID,
    generation_id: UUID,
    session: Session = Depends(get_session),
) -> dict:
    return generation_response(session, str(image_set_id), str(generation_id), status_only=True)


@router.post("/{image_set_id}/generations/{generation_id}/cancel", response_model=GenerationResponse)
def cancel_round(
    image_set_id: UUID,
    generation_id: UUID,
    payload: GenerationCancelRequest,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> JSONResponse:
    root_id, round_id = str(image_set_id), str(generation_id)

    def action() -> tuple[int, dict]:
        cancel_generation(session, root_id, round_id, payload.expected_generation_version, actor)
        return 200, GenerationResponse.model_validate(generation_response(session, root_id, round_id)).model_dump(
            mode="json"
        )

    code, response = idempotent(
        session,
        actor=actor,
        route=f"image_sets:{root_id}:generations:{round_id}:cancel",
        key=str(idempotency_key),
        payload=payload.model_dump(),
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.post(
    "/{image_set_id}/generations/{generation_id}/operations/{operation_id}/{action_name}",
    response_model=GenerationResponse,
)
def act_on_image(
    image_set_id: UUID,
    generation_id: UUID,
    operation_id: UUID,
    action_name: Literal["cancel", "retry", "close-wait", "resume-local", "end-local"],
    payload: GenerationActionRequest,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> JSONResponse:
    root_id, round_id, op_id = str(image_set_id), str(generation_id), str(operation_id)

    def action() -> tuple[int, dict]:
        generation_operation_action(session, root_id, round_id, op_id, action_name, payload.model_dump(), actor)
        return 200, GenerationResponse.model_validate(generation_response(session, root_id, round_id)).model_dump(
            mode="json"
        )

    code, response = idempotent(
        session,
        actor=actor,
        route=f"image_sets:{root_id}:generations:{round_id}:{op_id}:{action_name}",
        key=str(idempotency_key),
        payload=payload.model_dump(),
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.get("/{image_set_id}/items/{item_id}/composites", response_model=list[CompositeResponse])
def list_composites(
    image_set_id: UUID,
    item_id: UUID,
    context_id: UUID | None = Query(default=None),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(get_session),
) -> list[dict]:
    get_image_set(session, str(image_set_id))
    return [
        composite_response(session, row)
        for row in session.scalars(
            select(CompositeVersion).join(
                ImageSetGeneration, ImageSetGeneration.id == CompositeVersion.image_set_generation_id)
            .where(
                CompositeVersion.image_set_id == str(image_set_id),
                CompositeVersion.image_set_item_id == str(item_id),
                *([ImageSetGeneration.context_id == str(context_id)] if context_id else []),
            )
            .order_by(CompositeVersion.version_no.desc())
            .offset(offset)
            .limit(limit)
        )
    ]


@router.get("/{image_set_id}/composites/{composite_id}", response_model=CompositeResponse)
def get_composite_version(image_set_id: UUID, composite_id: UUID, session: Session = Depends(get_session)) -> dict:
    return composite_response(session, get_composite(session, str(image_set_id), str(composite_id)))


@router.get("/{image_set_id}/composites/{composite_id}/content")
def preview_composite(image_set_id: UUID, composite_id: UUID, session: Session = Depends(get_session)) -> Response:
    content, digest = composite_bytes(session, str(image_set_id), str(composite_id))
    return Response(content, media_type="image/png", headers={"X-Image-Sha256": digest, "Cache-Control": "private"})


@router.get("/{image_set_id}/composites/{composite_id}/download")
def download_composite(
    image_set_id: UUID,
    composite_id: UUID,
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> Response:
    content, digest = composite_bytes(session, str(image_set_id), str(composite_id))
    # Response awaits the complete body send before this callback. Failed/interrupted sends never run it.
    return Response(
        content,
        media_type="image/png",
        headers={
            "Content-Disposition": f'attachment; filename="image-set-{composite_id}.png"',
            "X-Image-Sha256": digest,
        },
        background=BackgroundTask(
            record_completed_download, str(image_set_id), str(composite_id), digest, len(content), actor, new_id()
        ),
    )
