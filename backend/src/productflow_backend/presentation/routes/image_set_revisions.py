from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.composition.resources import read_base
from productflow_backend.application.image_sets import image_revisions, prompt_rewrites
from productflow_backend.application.image_sets.generation_queries import get_composite
from productflow_backend.application.image_sets.revision_sources import image_operation
from productflow_backend.domain.model_execution import ExecutionConflict
from productflow_backend.infrastructure.db.execution_repository import idempotent
from productflow_backend.infrastructure.db.image_set_workflow_models import ImageSetSlotPromptVersion
from productflow_backend.presentation.deps import get_session, require_verified_admin
from productflow_backend.presentation.image_set_workflow_serialization import prompt_response
from productflow_backend.presentation.routes.image_set_requests import require_matching_environment
from productflow_backend.presentation.schemas.image_set_generation import CompositionDraftVersion
from productflow_backend.presentation.schemas.image_set_revisions import (
    RevisionDraftConfirm,
    RevisionDraftEdit,
    RevisionDraftResponse,
    RevisionPromptSelection,
)
from productflow_backend.presentation.schemas.image_set_workflows import SlotPromptVersionResponse

router = APIRouter(prefix="/api/image-sets", tags=["image-sets"],
                   dependencies=[Depends(require_verified_admin), Depends(require_matching_environment)])


def draft_json(session: Session, row) -> dict:
    return RevisionDraftResponse.model_validate(image_revisions.draft_response(session, row)).model_dump(
        mode="json", by_alias=True,
    )


@router.get("/{image_set_id}/composites/{composite_id}/base")
def preview_base(image_set_id: UUID, composite_id: UUID, session: Session = Depends(get_session)) -> Response:
    parent = get_composite(session, str(image_set_id), str(composite_id))
    base, _ = image_operation(session, parent)
    if base.availability != "available":
        raise ExecutionConflict("所选版本的底图不可用")
    snapshot = {"base": {"storage_path": base.storage_path, "sha256": base.sha256}}
    mime, size = base.mime_type, base.byte_size
    session.rollback()
    content = read_base(snapshot)
    if len(content) != size:
        raise ExecutionConflict("所选版本的底图大小校验失败")
    return Response(content, media_type=mime, headers={"Cache-Control": "private, no-store"})


@router.post("/{image_set_id}/composites/{composite_id}/image-revisions", status_code=201)
def create_draft(image_set_id: UUID, composite_id: UUID, idempotency_key: UUID = Header(),
                 actor: str = Depends(require_verified_admin), session: Session = Depends(get_session)) -> JSONResponse:
    def action():
        return 201, draft_json(session, image_revisions.create_draft(session, str(image_set_id), str(composite_id)))

    code, response = idempotent(session, actor=actor,
        route=f"image_sets:{image_set_id}:composites:{composite_id}:image-revisions",
        key=str(idempotency_key), payload={}, action=action)
    return JSONResponse(response, status_code=code)


@router.get("/{image_set_id}/image-revisions/{draft_id}", response_model=RevisionDraftResponse)
def read_draft(image_set_id: UUID, draft_id: UUID, session: Session = Depends(get_session)) -> dict:
    return image_revisions.draft_response(session, image_revisions.get_draft(session, str(image_set_id), str(draft_id)))


@router.patch("/{image_set_id}/image-revisions/{draft_id}", response_model=RevisionDraftResponse)
def save_draft(image_set_id: UUID, draft_id: UUID, payload: RevisionDraftEdit, idempotency_key: UUID = Header(),
               actor: str = Depends(require_verified_admin), session: Session = Depends(get_session)) -> JSONResponse:
    def action():
        draft = image_revisions.update_draft(session, str(image_set_id), str(draft_id),
            payload.expected_draft_version, payload.prompt, [str(value) for value in payload.selected_asset_ids],
            payload.copy_text, payload.natural_language_feedback)
        return 200, draft_json(session, draft)

    code, response = idempotent(session, actor=actor,
        route=f"image_sets:{image_set_id}:image-revisions:{draft_id}:update",
        key=str(idempotency_key), payload=payload.model_dump(mode="json"), action=action,
        # Earlier receipts predate this field. An explicit empty string still clears feedback.
        legacy_payload=payload.model_dump(mode="json", exclude={"natural_language_feedback"})
        if payload.natural_language_feedback is None else None)
    return JSONResponse(response, status_code=code)


@router.post("/{image_set_id}/image-revisions/{draft_id}/preflight", response_model=RevisionDraftResponse)
def preflight_draft(image_set_id: UUID, draft_id: UUID, payload: CompositionDraftVersion,
                    idempotency_key: UUID = Header(), actor: str = Depends(require_verified_admin),
                    session: Session = Depends(get_session)) -> JSONResponse:
    prepared = {}

    def prepare():
        prepared.update(image_revisions.prepare_draft(session, str(image_set_id), str(draft_id),
                                                      payload.expected_draft_version))

    def action():
        draft = image_revisions.store_preflight(session, str(image_set_id), str(draft_id),
                                                 payload.expected_draft_version, prepared)
        return 200, draft_json(session, draft)

    code, response = idempotent(session, actor=actor,
        route=f"image_sets:{image_set_id}:image-revisions:{draft_id}:preflight",
        key=str(idempotency_key), payload=payload.model_dump(), prepare=prepare, action=action)
    return JSONResponse(response, status_code=code)


@router.post("/{image_set_id}/image-revisions/{draft_id}/confirm", status_code=202)
def confirm_draft(image_set_id: UUID, draft_id: UUID, payload: RevisionDraftConfirm,
                  idempotency_key: UUID = Header(), actor: str = Depends(require_verified_admin),
                  session: Session = Depends(get_session)) -> JSONResponse:
    prepared = {}

    def prepare():
        prepared.update(image_revisions.prepare_draft(session, str(image_set_id), str(draft_id),
                                                      payload.expected_draft_version))

    def action():
        operation = image_revisions.confirm_draft(session, str(image_set_id), str(draft_id),
            payload.expected_draft_version, payload.input_sha256, actor, prepared,
            payload.acknowledge_possible_duplicate_charge)
        return 202, {"operation_id": operation.id, "generation_id": operation.image_set_generation_id,
                     "draft": draft_json(session, image_revisions.get_draft(session, str(image_set_id), str(draft_id)))}

    code, response = idempotent(session, actor=actor,
        route=f"image_sets:{image_set_id}:image-revisions:{draft_id}:confirm",
        key=str(idempotency_key), payload=payload.model_dump(), prepare=prepare, action=action)
    return JSONResponse(response, status_code=code)


@router.get("/{image_set_id}/image-revisions/{draft_id}/prompt-versions",
            response_model=list[SlotPromptVersionResponse])
def revision_prompts(image_set_id: UUID, draft_id: UUID, offset: int = Query(0, ge=0),
                     limit: int = Query(20, ge=1, le=50), session: Session = Depends(get_session)):
    image_revisions.get_draft(session, str(image_set_id), str(draft_id))
    rows = session.scalars(select(ImageSetSlotPromptVersion).where(
        ImageSetSlotPromptVersion.image_set_id == str(image_set_id),
        ImageSetSlotPromptVersion.revision_draft_id == str(draft_id),
    ).order_by(ImageSetSlotPromptVersion.created_at.desc(), ImageSetSlotPromptVersion.id.desc())
        .offset(offset).limit(limit))
    return [prompt_response(row, applicable=prompt_rewrites.applicable(session, row)) for row in rows]


@router.post("/{image_set_id}/image-revisions/{draft_id}/prompt-selection", response_model=RevisionDraftResponse)
def select_prompt(image_set_id: UUID, draft_id: UUID, payload: RevisionPromptSelection,
                  idempotency_key: UUID = Header(), actor: str = Depends(require_verified_admin),
                  session: Session = Depends(get_session)):
    def action():
        draft = prompt_rewrites.select_candidate(session, str(image_set_id), str(draft_id),
                                                payload.expected_draft_version, str(payload.prompt_version_id))
        return 200, draft_json(session, draft)

    code, response = idempotent(session, actor=actor,
        route=f"image_sets:{image_set_id}:image-revisions:{draft_id}:prompt-selection",
        key=str(idempotency_key), payload=payload.model_dump(mode="json"), action=action)
    return JSONResponse(response, status_code=code)
