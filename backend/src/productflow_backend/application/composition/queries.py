from sqlalchemy import select

from productflow_backend.domain.errors import NotFoundError
from productflow_backend.infrastructure.db.composition_models import (
    CompositeVersion,
    CompositionDraft,
    CompositionTemplateVersion,
    LayoutVersion,
    TextLayerVersion,
)
from productflow_backend.infrastructure.db.execution_models import ExecutionArtifact


def template_list(session) -> dict:
    return {
        "items": [
            {
                "id": row.id,
                "key": row.template_key,
                "version": row.version,
                "font_version_id": row.font_version_id,
                "defaults": row.defaults_json,
                "parameter_schema": row.parameter_schema_json,
            }
            for row in session.scalars(
                select(CompositionTemplateVersion).order_by(
                    CompositionTemplateVersion.template_key, CompositionTemplateVersion.version
                )
            )
        ]
    }


def draft_response(draft: CompositionDraft) -> dict:
    return {
        "id": draft.id,
        "task_id": draft.task_id,
        "item_id": draft.item_id,
        "base_artifact_id": draft.base_artifact_id,
        "parent_composite_id": draft.parent_composite_id,
        "copy_payload": draft.copy_json,
        "content_language": draft.content_language,
        "template_version_id": draft.template_version_id,
        "parameters": draft.params_json,
        "row_version": draft.row_version,
        "preflight": draft.preflight_result_json,
        "accepted_operation_id": draft.accepted_operation_id,
    }


def composite_response(session, row: CompositeVersion) -> dict:
    artifact = session.get(ExecutionArtifact, row.artifact_id)
    text = session.get(TextLayerVersion, row.text_layer_version_id)
    layout = session.get(LayoutVersion, row.layout_version_id)
    base = f"/api/prototype-tasks/{row.task_id}/items/{row.item_id}/composites/{row.id}"
    return {
        "id": row.id,
        "task_id": row.task_id,
        "item_id": row.item_id,
        "version_no": row.version_no,
        "artifact_id": row.artifact_id,
        "base_artifact_id": row.base_artifact_id,
        "text_layer_version_id": row.text_layer_version_id,
        "layout_version_id": row.layout_version_id,
        "parent_composite_id": row.parent_composite_id,
        "attempt_id": row.execution_attempt_id,
        "origin_base_attempt_id": row.origin_base_attempt_id,
        "source_plan_id": row.source_plan_id,
        "is_original_composite": row.is_original_composite,
        "sha256": row.output_sha256,
        "input_sha256": row.input_sha256,
        "width": artifact.width,
        "height": artifact.height,
        "byte_size": artifact.byte_size,
        "is_late": artifact.is_late,
        "availability": artifact.availability,
        "copy_payload": text.source_copy_json,
        "printable_blocks": text.printable_blocks_json,
        "content_language": text.content_language,
        "template_version_id": layout.template_version_id,
        "parameters": layout.resolved_params_json,
        "layout_report": row.layout_report_json,
        "content_url": base + "/content",
        "download_url": base + "/download",
    }


def owned_composite(session, task_id: str, item_id: str, composite_id: str) -> CompositeVersion:
    row = session.get(CompositeVersion, composite_id)
    if not row or (row.task_id, row.item_id) != (task_id, item_id):
        raise NotFoundError("composite_not_found")
    return row
