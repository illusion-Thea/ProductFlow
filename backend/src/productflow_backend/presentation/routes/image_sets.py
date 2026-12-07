from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from productflow_backend.application.image_sets import drafts
from productflow_backend.application.image_sets.actions import action_on_analysis
from productflow_backend.application.image_sets.analysis import accept_analysis, prepare_analysis
from productflow_backend.application.image_sets.status import analysis_status
from productflow_backend.config import get_runtime_settings
from productflow_backend.infrastructure.db.execution_repository import idempotent
from productflow_backend.infrastructure.db.image_set_models import ImageSet, ImageSetAnalysis, ImageSetAsset
from productflow_backend.infrastructure.storage import LocalStorage
from productflow_backend.presentation.deps import get_session, require_verified_admin
from productflow_backend.presentation.image_set_serialization import analysis_response, detail, summary
from productflow_backend.presentation.routes.image_set_requests import require_matching_environment
from productflow_backend.presentation.schemas.image_sets import (
    ImageSetActionRequest,
    ImageSetAnalysisResponse,
    ImageSetAnalysisSubmitRequest,
    ImageSetCreateRequest,
    ImageSetDetailResponse,
    ImageSetListResponse,
    ImageSetStatusResponse,
    ImageSetUpdateRequest,
    ImageSetVersionRequest,
)
from productflow_backend.presentation.upload_validation import read_validated_image_upload

router = APIRouter(prefix="/api/image-sets", tags=["image-sets"],
                   dependencies=[Depends(require_verified_admin), Depends(require_matching_environment)])


@router.get("", response_model=ImageSetListResponse)
def list_image_sets(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
    session: Session = Depends(get_session),
) -> ImageSetListResponse:
    condition = ImageSet.archived_at.is_(None)
    roots = session.scalars(
        select(ImageSet)
        .where(condition)
        .order_by(
            ImageSet.updated_at.desc(),
            ImageSet.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )
    return ImageSetListResponse(
        items=[summary(root) for root in roots],
        total=session.scalar(select(func.count()).select_from(ImageSet).where(condition)) or 0,
    )


@router.post("", response_model=ImageSetDetailResponse, status_code=201)
def create_image_set(
    payload: ImageSetCreateRequest,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> JSONResponse:
    def action() -> tuple[int, dict]:
        root = drafts.create_draft(session, payload.draft, payload.title)
        return 201, detail(session, root).model_dump(mode="json")

    code, response = idempotent(
        session,
        actor=actor,
        route="image_sets:create",
        key=str(idempotency_key),
        payload=payload.idempotency_payload(),
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.get("/{image_set_id}", response_model=ImageSetDetailResponse)
def get_image_set(image_set_id: UUID, session: Session = Depends(get_session)) -> ImageSetDetailResponse:
    return detail(session, drafts.get_image_set(session, str(image_set_id)))


@router.patch("/{image_set_id}", response_model=ImageSetDetailResponse)
def update_image_set(
    image_set_id: UUID,
    payload: ImageSetUpdateRequest,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> JSONResponse:
    def action() -> tuple[int, dict]:
        root = drafts.update_draft(
            session,
            str(image_set_id),
            payload.expected_row_version,
            payload.draft,
            payload.title,
        )
        return 200, detail(session, root).model_dump(mode="json")

    code, response = idempotent(
        session,
        actor=actor,
        route=f"image_sets:{image_set_id}:update",
        key=str(idempotency_key),
        payload=payload.idempotency_payload(),
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.post("/{image_set_id}/assets", response_model=ImageSetDetailResponse)
async def upload_assets(
    image_set_id: UUID,
    images: list[UploadFile] = File(),
    expected_row_version: int = Form(ge=1),
    replace_asset_id: UUID | None = Form(default=None),
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> JSONResponse:
    settings = get_runtime_settings()
    if not 1 <= len(images) <= settings.image_set_max_assets:
        raise HTTPException(400, f"每次上传 1–{settings.image_set_max_assets} 张素材")
    uploads = []
    for image in images:
        upload = await read_validated_image_upload(
            image, fallback_filename="image.png", enforce_byte_limit=False,
            max_pixels=settings.image_set_upload_max_pixels,
        )
        if len(upload.filename) > 255:
            raise HTTPException(400, "素材文件名最多 255 个字符")
        uploads.append(drafts.EvidenceUpload(upload.filename, upload.mime_type, upload.content))
    root_id, key = str(image_set_id), str(idempotency_key)
    replace_id = str(replace_asset_id) if replace_asset_id else None
    prepared: list[ImageSetAsset] = []

    def prepare() -> None:
        root = drafts.get_image_set(session, root_id)
        drafts.require_editable(root, expected_row_version)
        session.rollback()
        prepared.extend(drafts.prepare_assets(root_id, key, uploads))

    def action() -> tuple[int, dict]:
        root = drafts.add_assets(session, root_id, expected_row_version, prepared, replace_id)
        return 200, detail(session, root).model_dump(mode="json")

    code, response = await run_in_threadpool(
        idempotent,
        session,
        actor=actor,
        route=f"image_sets:{root_id}:assets",
        key=key,
        payload={
            "expected_row_version": expected_row_version,
            "replace_asset_id": replace_id,
            "images": [upload.identity() for upload in uploads],
        },
        prepare=prepare,
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.delete("/{image_set_id}/assets/{asset_id}", response_model=ImageSetDetailResponse)
def remove_asset(
    image_set_id: UUID,
    asset_id: UUID,
    payload: ImageSetVersionRequest,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> JSONResponse:
    def action() -> tuple[int, dict]:
        root = drafts.remove_asset(session, str(image_set_id), str(asset_id), payload.expected_row_version)
        return 200, detail(session, root).model_dump(mode="json")

    code, response = idempotent(
        session,
        actor=actor,
        route=f"image_sets:{image_set_id}:assets:{asset_id}:remove",
        key=str(idempotency_key),
        payload=payload.model_dump(),
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.get("/{image_set_id}/assets/{asset_id}/preview")
def preview_asset(image_set_id: UUID, asset_id: UUID, session: Session = Depends(get_session)) -> FileResponse:
    asset = drafts.get_asset(session, str(image_set_id), str(asset_id))
    path = LocalStorage().resolve(asset.normalized_path)
    if not path.is_file():
        raise HTTPException(404, "素材文件暂不可用")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, no-store"})


@router.get("/{image_set_id}/status", response_model=ImageSetStatusResponse)
def get_status(image_set_id: UUID, session: Session = Depends(get_session)) -> dict:
    return analysis_status(session, str(image_set_id))


@router.post("/{image_set_id}/analyses", status_code=202)
def submit_analysis(
    image_set_id: UUID,
    payload: ImageSetAnalysisSubmitRequest,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> JSONResponse:
    prepared = {}

    def prepare() -> None:
        supplement = ({"user_supplementary_input": payload.user_supplementary_input}
                      if "user_supplementary_input" in payload.model_fields_set else {})
        prepared.update(prepare_analysis(session, str(image_set_id), payload.expected_row_version, **supplement))

    def action() -> tuple[int, dict]:
        operation = accept_analysis(
            session,
            str(image_set_id),
            payload.expected_row_version,
            prepared,
            actor,
            payload.acknowledge_possible_duplicate_charge,
        )
        return 202, {"operation_id": operation.id, "status": analysis_status(session, str(image_set_id))}

    code, response = idempotent(
        session,
        actor=actor,
        route=f"image_sets:{image_set_id}:analyses",
        key=str(idempotency_key),
        payload=payload.idempotency_payload(),
        prepare=prepare,
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.post("/{image_set_id}/operations/{operation_id}/{action_name}")
def analysis_action(
    image_set_id: UUID,
    operation_id: UUID,
    action_name: Literal["cancel", "retry", "close-wait", "resume-local", "end-local"],
    payload: ImageSetActionRequest,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> JSONResponse:
    def action() -> tuple[int, dict]:
        operation = action_on_analysis(
            session, str(image_set_id), str(operation_id), action_name, payload.model_dump(), actor
        )
        session.flush()
        return 200, {"operation_id": operation.id, "status": analysis_status(session, str(image_set_id))}

    code, response = idempotent(
        session,
        actor=actor,
        route=f"image_sets:{image_set_id}:{operation_id}:{action_name}",
        key=str(idempotency_key),
        payload=payload.model_dump(),
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.get("/{image_set_id}/analyses", response_model=list[ImageSetAnalysisResponse])
def list_analyses(
    image_set_id: UUID,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
    session: Session = Depends(get_session),
) -> list[ImageSetAnalysisResponse]:
    drafts.get_image_set(session, str(image_set_id))
    rows = session.scalars(
        select(ImageSetAnalysis)
        .where(ImageSetAnalysis.image_set_id == str(image_set_id))
        .order_by(
            ImageSetAnalysis.created_at.desc(),
            ImageSetAnalysis.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )
    return [analysis_response(row) for row in rows]


@router.get("/{image_set_id}/analyses/{analysis_id}", response_model=ImageSetAnalysisResponse)
def get_analysis(image_set_id: UUID, analysis_id: UUID, session: Session = Depends(get_session)):
    row = session.get(ImageSetAnalysis, str(analysis_id))
    if row is None or row.image_set_id != str(image_set_id):
        raise HTTPException(404, "套图分析结果不存在")
    return analysis_response(row)
