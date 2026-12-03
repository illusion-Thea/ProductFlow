from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from productflow_backend.application.image_sets.downloads import record_completed_transfer
from productflow_backend.application.image_sets.exports import (
    accept_exports,
    filename,
    inspect_exports,
    prepare_exports,
    variant_bytes,
    zip_exports,
)
from productflow_backend.infrastructure.db.base import new_id
from productflow_backend.infrastructure.db.execution_repository import idempotent
from productflow_backend.presentation.deps import get_session, require_verified_admin
from productflow_backend.presentation.schemas.image_set_exports import ExportRequest, ExportsResponse

# Included by image_set_generation.router, which supplies authorization/environment dependencies.
router = APIRouter()
PREFIX = "/{image_set_id}/composites/{composite_id}/exports"


@router.get(PREFIX, response_model=ExportsResponse)
def get_exports(image_set_id: UUID, composite_id: UUID, session: Session = Depends(get_session)) -> dict:
    return inspect_exports(session, str(image_set_id), str(composite_id))


@router.post(PREFIX, response_model=ExportsResponse)
def create_exports(
    image_set_id: UUID,
    composite_id: UUID,
    payload: ExportRequest,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> JSONResponse:
    root_id, source_id, prepared = str(image_set_id), str(composite_id), {}

    def prepare() -> None:
        prepared.update(prepare_exports(session, root_id, source_id, payload.spec_ids))

    def action() -> tuple[int, dict]:
        return 200, ExportsResponse.model_validate(accept_exports(session, prepared)).model_dump(mode="json")

    code, result = idempotent(
        session,
        actor=actor,
        route=f"image_sets:{root_id}:composites:{source_id}:exports",
        key=str(idempotency_key),
        payload=payload.model_dump(),
        prepare=prepare,
        action=action,
    )
    return JSONResponse(result, status_code=code)


@router.get(PREFIX + "/download.zip")
def download_exports_zip(
    image_set_id: UUID,
    composite_id: UUID,
    variant_id: list[UUID] = Query(min_length=2, max_length=2),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> Response:
    root_id, source_id = str(image_set_id), str(composite_id)
    files = variant_bytes(session, root_id, source_id, [str(value) for value in variant_id])
    content = zip_exports(files)
    return Response(
        content,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="image-set-{source_id}-800-1200.zip"',
            "Cache-Control": "private, no-store",
        },
        background=BackgroundTask(
            record_completed_transfer,
            root_id,
            source_id,
            [(row["id"], row["sha256"], len(raw)) for row, raw in files],
            actor,
            new_id(),
        ),
    )


@router.get(PREFIX + "/{variant_id}/content")
def preview_export(
    image_set_id: UUID,
    composite_id: UUID,
    variant_id: UUID,
    session: Session = Depends(get_session),
) -> Response:
    row, content = variant_bytes(session, str(image_set_id), str(composite_id), [str(variant_id)])[0]
    return Response(
        content, media_type="image/png", headers={"X-Image-Sha256": row["sha256"], "Cache-Control": "private"}
    )


@router.get(PREFIX + "/{variant_id}/download")
def download_export(
    image_set_id: UUID,
    composite_id: UUID,
    variant_id: UUID,
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> Response:
    root_id, source_id = str(image_set_id), str(composite_id)
    row, content = variant_bytes(session, root_id, source_id, [str(variant_id)])[0]
    return Response(
        content,
        media_type="image/png",
        headers={
            "Content-Disposition": f'attachment; filename="{filename(source_id, row["spec_id"])}"',
            "X-Image-Sha256": row["sha256"],
            "Cache-Control": "private, no-store",
        },
        background=BackgroundTask(
            record_completed_transfer, root_id, source_id, [(row["id"], row["sha256"], len(content))], actor, new_id()
        ),
    )
