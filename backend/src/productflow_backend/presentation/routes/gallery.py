from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from productflow_backend.application.gallery import list_gallery_entries, save_generated_asset_to_gallery
from productflow_backend.presentation.deps import get_session, require_admin
from productflow_backend.presentation.schemas.gallery import (
    GalleryEntryListResponse,
    GalleryEntryResponse,
    SaveGalleryEntryRequest,
    serialize_gallery_entry,
)

router = APIRouter(prefix="/api/gallery", tags=["gallery"], dependencies=[Depends(require_admin)])


@router.get("", response_model=GalleryEntryListResponse)
def list_gallery_entries_endpoint(
    session: Session = Depends(get_session),
    start_date: date | None = Query(default=None, description="保存日期起始日（北京时间，含当日）"),
    end_date: date | None = Query(default=None, description="保存日期结束日（北京时间，含当日）"),
) -> GalleryEntryListResponse:
    items = list_gallery_entries(session, start_date=start_date, end_date=end_date)
    return GalleryEntryListResponse(items=[serialize_gallery_entry(item) for item in items])


@router.post("", response_model=GalleryEntryResponse, status_code=status.HTTP_201_CREATED)
def save_gallery_entry_endpoint(
    payload: SaveGalleryEntryRequest,
    response: Response,
    session: Session = Depends(get_session),
) -> GalleryEntryResponse:
    result = save_generated_asset_to_gallery(
        session,
        image_session_asset_id=payload.image_session_asset_id,
    )
    if not result.created:
        response.status_code = status.HTTP_200_OK
    return serialize_gallery_entry(result.entry)
