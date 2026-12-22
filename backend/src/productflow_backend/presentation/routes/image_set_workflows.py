"""Persistence-only reference workflow. Model execution is introduced separately."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from productflow_backend.application.image_sets import drafts, reference_assets, slot_workflows, workflow_contexts
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.execution_models import RequestIdempotency
from productflow_backend.infrastructure.db.execution_repository import idempotent
from productflow_backend.infrastructure.storage import LocalStorage
from productflow_backend.presentation.deps import get_session, require_verified_admin
from productflow_backend.presentation.image_set_workflow_serialization import (
    context_response,
    draft_response,
    reference_response,
)
from productflow_backend.presentation.routes.image_set_requests import require_matching_environment
from productflow_backend.presentation.schemas.image_set_workflows import (
    ReferenceAssetResponse,
    SlotDraftPatch,
    SlotDraftResponse,
    WorkflowCapabilities,
    WorkflowContextCreate,
    WorkflowContextReceipt,
    WorkflowContextResponse,
)
from productflow_backend.presentation.upload_validation import read_validated_image_upload

router = APIRouter(
    prefix="/api/image-sets",
    tags=["image-sets"],
    dependencies=[Depends(require_verified_admin), Depends(require_matching_environment)],
)


def require_workflow_environment(x_image_set_environment: str = Header()) -> None:
    require_matching_environment(x_image_set_environment)


@router.get("/workflow-capabilities", response_model=WorkflowCapabilities)
def capabilities(session: Session = Depends(get_session)) -> WorkflowCapabilities:
    limits = reference_assets.upload_limits(session)
    return WorkflowCapabilities(
        reference_guided_enabled=get_settings().image_set_reference_workflow_enabled,
        reference_upload_max_bytes=limits["max_bytes"],
        reference_upload_max_pixels=limits["max_pixels"],
        reference_processed_max_bytes=limits["processed_max_bytes"],
    )


@router.post(
    "/{image_set_id}/workflow-contexts",
    response_model=WorkflowContextReceipt,
    status_code=201,
    dependencies=[Depends(require_workflow_environment)],
)
def create_context(
    image_set_id: UUID,
    payload: WorkflowContextCreate,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> JSONResponse:
    def action() -> tuple[int, dict]:
        row = workflow_contexts.create_context(session, str(image_set_id), payload.expected_row_version)
        return 201, {**context_response(row).model_dump(mode="json"),
                     "accepted_root_version": payload.expected_row_version}

    code, response = idempotent(
        session,
        actor=actor,
        route=f"image_sets:{image_set_id}:workflow-contexts",
        key=str(idempotency_key),
        payload=payload.model_dump(),
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.get("/{image_set_id}/workflow-contexts", response_model=list[WorkflowContextResponse])
def list_contexts(
    image_set_id: UUID,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
    session: Session = Depends(get_session),
) -> list[WorkflowContextResponse]:
    return [context_response(row) for row in workflow_contexts.list_contexts(session, str(image_set_id), offset, limit)]


@router.get("/{image_set_id}/workflow-contexts/{context_id}", response_model=WorkflowContextResponse)
def get_context(
    image_set_id: UUID, context_id: UUID, session: Session = Depends(get_session)
) -> WorkflowContextResponse:
    return context_response(workflow_contexts.get_context(session, str(image_set_id), str(context_id)))


@router.get("/{image_set_id}/workflow-contexts/{context_id}/items/{item_id}/draft", response_model=SlotDraftResponse)
def get_slot_draft(
    image_set_id: UUID, context_id: UUID, item_id: UUID, session: Session = Depends(get_session)
) -> SlotDraftResponse:
    return draft_response(slot_workflows.get_draft(session, str(image_set_id), str(context_id), str(item_id)))


@router.patch(
    "/{image_set_id}/workflow-contexts/{context_id}/items/{item_id}/draft",
    response_model=SlotDraftResponse,
    dependencies=[Depends(require_workflow_environment)],
)
def save_slot_draft(
    image_set_id: UUID,
    context_id: UUID,
    item_id: UUID,
    payload: SlotDraftPatch,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> JSONResponse:
    inputs = payload.model_dump(mode="json", exclude_unset=True)
    changes = {key: value for key, value in inputs.items() if key not in {"expected_row_version", "expected_draft_id"}}

    def action() -> tuple[int, dict]:
        row = slot_workflows.save_draft(
            session,
            str(image_set_id),
            str(context_id),
            str(item_id),
            str(payload.expected_draft_id),
            payload.expected_row_version,
            changes,
        )
        return 200, draft_response(row).model_dump(mode="json")

    code, response = idempotent(
        session,
        actor=actor,
        route=f"image_sets:{image_set_id}:workflow:{context_id}:{item_id}:save",
        key=str(idempotency_key),
        payload=inputs,
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.post(
    "/{image_set_id}/reference-assets",
    response_model=ReferenceAssetResponse,
    status_code=201,
    dependencies=[Depends(require_workflow_environment)],
)
async def upload_reference(
    image_set_id: UUID,
    image: UploadFile = File(),
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
):
    # Hash before current model/feature checks, so an accepted upload can replay after disablement.
    content = await image.read(25 * 1024 * 1024 + 1)
    if not content or len(content) > 25 * 1024 * 1024:
        raise HTTPException(400, "目标图不能为空且不能超过 25 MiB")
    filename = (image.filename or "reference.png").replace("\\", "/").rsplit("/", 1)[-1]
    if not filename or len(filename) > 255:
        raise HTTPException(400, "目标图文件名需为 1–255 个字符")
    mime = (image.content_type or "application/octet-stream").split(";", 1)[0].strip().lower()
    upload = reference_assets.ReferenceUpload(filename, mime, content)
    root_id, key = str(image_set_id), str(idempotency_key)
    route = f"image_sets:{root_id}:reference-assets"
    existing = session.scalar(
        select(RequestIdempotency).where(
            RequestIdempotency.actor_scope == actor,
            RequestIdempotency.route_scope == route,
            RequestIdempotency.idempotency_key == key,
        )
    )
    completed = existing is not None and existing.response_json is not None
    session.rollback()
    if not completed:
        workflow_contexts.require_workflow_enabled()
        workflow_contexts.require_unarchived(drafts.get_image_set(session, root_id))
        limits = reference_assets.upload_limits(session)
        session.rollback()
        await image.seek(0)
        await read_validated_image_upload(
            image, fallback_filename="reference.png", max_bytes=limits["max_bytes"], max_pixels=limits["max_pixels"]
        )
    prepared = []

    def prepare() -> None:
        workflow_contexts.require_workflow_enabled()
        workflow_contexts.require_unarchived(drafts.get_image_set(session, root_id))
        current_limits = reference_assets.upload_limits(session)
        session.rollback()
        prepared.append(reference_assets.prepare_reference(root_id, key, upload, current_limits))

    def action() -> tuple[int, dict]:
        row = reference_assets.accept_reference(session, root_id, prepared[0], len(content))
        return 201, reference_response(row).model_dump(mode="json")

    code, response = await run_in_threadpool(
        idempotent,
        session,
        actor=actor,
        route=route,
        key=key,
        payload={"image": upload.identity()},
        prepare=prepare,
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.get("/{image_set_id}/reference-assets/{reference_id}", response_model=ReferenceAssetResponse)
def get_reference(image_set_id: UUID, reference_id: UUID, session: Session = Depends(get_session)):
    return reference_response(reference_assets.get_reference(session, str(image_set_id), str(reference_id)))


@router.get("/{image_set_id}/reference-assets/{reference_id}/content")
def preview_reference(image_set_id: UUID, reference_id: UUID, session: Session = Depends(get_session)):
    row = reference_assets.get_reference(session, str(image_set_id), str(reference_id))
    path = LocalStorage().resolve(row.storage_path)
    if not path.is_file():
        raise HTTPException(404, "目标图文件暂不可用")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, no-store"})
