from __future__ import annotations

from sqlalchemy.orm import Session

from productflow_backend.application.image_sets.drafts import active_assets
from productflow_backend.application.image_sets.plans import current_input_hash, current_plan
from productflow_backend.domain.image_sets import ImageSetDraft, ImageSetLanguage, analysis_text
from productflow_backend.infrastructure.db.image_set_models import ImageSet, ImageSetAnalysis, ImageSetPlanVersion
from productflow_backend.presentation.schemas.image_sets import (
    ImageSetAnalysisResponse,
    ImageSetAssetResponse,
    ImageSetDetailResponse,
    ImageSetPlanResponse,
    ImageSetPlanVersionResponse,
    ImageSetSummaryResponse,
)


def analysis_response(analysis: ImageSetAnalysis) -> ImageSetAnalysisResponse:
    return ImageSetAnalysisResponse(
        id=analysis.id,
        operation_id=analysis.operation_id,
        input_revision=analysis.input_revision,
        schema_version=analysis.schema_version,
        result=analysis.result_json,
        product_info_text=analysis_text(analysis.result_json),
        user_supplementary_input=analysis.result_json.get("user_supplementary_input", ""),
        created_at=analysis.created_at,
    )


def summary(root: ImageSet) -> ImageSetSummaryResponse:
    return ImageSetSummaryResponse(
        id=root.id,
        title=root.title,
        product_name=next((line for line in ImageSetDraft.model_validate(root.draft_json).product_info_text.splitlines()
                           if line.strip() and not line.strip().startswith("[")), "")[:160],
        row_version=root.row_version,
        draft_revision=root.draft_revision,
        active_analysis_operation_id=root.active_analysis_operation_id,
        active_planning_operation_id=root.active_planning_operation_id,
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


def plan_version_response(version: ImageSetPlanVersion) -> ImageSetPlanVersionResponse:
    return ImageSetPlanVersionResponse(
        id=version.id, language=version.language, parent_version_id=version.parent_version_id, source=version.source,
        operation_id=version.operation_id, input_revision=version.input_revision, input_hash=version.input_hash,
        schema_version=version.schema_version, document=version.document_json, suggestions=version.suggestions_json,
        created_at=version.created_at,
    )


def current_plan_response(session: Session, root: ImageSet, language: ImageSetLanguage) -> ImageSetPlanResponse:
    version = current_plan(session, root.id, language)
    digest = current_input_hash(session, root, language)
    return ImageSetPlanResponse(
        image_set_id=root.id, language=language, row_version=root.row_version, current_input_hash=digest,
        stale=version is not None and version.input_hash != digest,
        version=plan_version_response(version) if version else None,
    )
