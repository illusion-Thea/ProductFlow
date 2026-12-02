from __future__ import annotations

from sqlalchemy.orm import Session

from productflow_backend.application.image_sets.drafts import active_assets
from productflow_backend.infrastructure.db.image_set_models import ImageSet, ImageSetAnalysis
from productflow_backend.presentation.schemas.image_sets import (
    ImageSetAnalysisResponse,
    ImageSetAssetResponse,
    ImageSetDetailResponse,
    ImageSetSummaryResponse,
)


def analysis_response(analysis: ImageSetAnalysis) -> ImageSetAnalysisResponse:
    return ImageSetAnalysisResponse(
        id=analysis.id,
        operation_id=analysis.operation_id,
        input_revision=analysis.input_revision,
        schema_version=analysis.schema_version,
        result=analysis.result_json,
        created_at=analysis.created_at,
    )


def summary(root: ImageSet) -> ImageSetSummaryResponse:
    return ImageSetSummaryResponse(
        id=root.id,
        title=root.title,
        product_name=root.draft_json["info"]["name"],
        row_version=root.row_version,
        draft_revision=root.draft_revision,
        active_analysis_operation_id=root.active_analysis_operation_id,
        latest_analysis_id=root.latest_analysis_id,
        created_at=root.created_at,
        updated_at=root.updated_at,
    )


def detail(session: Session, root: ImageSet) -> ImageSetDetailResponse:
    analysis = session.get(ImageSetAnalysis, root.latest_analysis_id) if root.latest_analysis_id else None
    return ImageSetDetailResponse(
        **summary(root).model_dump(),
        draft=root.draft_json,
        assets=[
            ImageSetAssetResponse(
                id=asset.id,
                filename=asset.filename,
                mime_type=asset.mime_type,
                byte_size=asset.byte_size,
                processed_byte_size=asset.processed_byte_size,
                original_width=asset.original_width,
                original_height=asset.original_height,
                resized=asset.resized,
                width=asset.width,
                height=asset.height,
                position=asset.position,
                preview_url=f"/api/image-sets/{root.id}/assets/{asset.id}/preview",
            )
            for asset in active_assets(session, root.id)
        ],
        latest_analysis=analysis_response(analysis) if analysis else None,
    )
