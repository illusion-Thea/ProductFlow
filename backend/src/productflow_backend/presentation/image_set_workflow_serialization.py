"""Public reference workflow records never contain filesystem locations or provider credentials."""

from __future__ import annotations

from productflow_backend.domain.image_set_reference import confirmation_warnings
from productflow_backend.domain.model_execution import utc
from productflow_backend.infrastructure.db.image_set_workflow_models import (
    ImageSetReferenceAsset,
    ImageSetSlotDraft,
    ImageSetWorkflowContext,
)
from productflow_backend.presentation.routes.image_set_requests import environment_identity
from productflow_backend.presentation.schemas.image_set_workflows import (
    ReferenceAssetResponse,
    SlotDraftResponse,
    WorkflowContextResponse,
)


def context_response(row: ImageSetWorkflowContext) -> WorkflowContextResponse:
    return WorkflowContextResponse(
        environment=environment_identity(),
        id=row.id,
        set_id=row.image_set_id,
        snapshot=row.snapshot_json,
        input_sha256=row.input_hash,
        created_at=utc(row.created_at),
    )


def reference_response(row: ImageSetReferenceAsset) -> ReferenceAssetResponse:
    return ReferenceAssetResponse(
        environment=environment_identity(),
        id=row.id,
        set_id=row.image_set_id,
        filename=row.original_filename,
        mime_type=row.mime_type,
        width=row.width,
        height=row.height,
        byte_size=row.byte_size,
        sha256=row.sha256,
        original_sha256=row.original_sha256,
        content_url=f"/api/image-sets/{row.image_set_id}/reference-assets/{row.id}/content",
    )


def draft_response(row: ImageSetSlotDraft) -> SlotDraftResponse:
    return SlotDraftResponse(
        environment=environment_identity(),
        id=row.id,
        set_id=row.image_set_id,
        context_id=row.context_id,
        item_id=row.item_id,
        row_version=row.row_version,
        reference_asset_id=row.reference_asset_id,
        copy=row.copy_text,
        visual_prompt=row.visual_prompt,
        input_sha256=row.input_hash,
        selected_prompt_version_id=row.selected_prompt_version_id,
        confirmed_prompt_version_id=row.confirmed_prompt_version_id,
        plan_warnings=confirmation_warnings(row.copy_text, row.visual_prompt),
    )


def review_response(session, row):
    from productflow_backend.application.image_sets.analysis import is_cancelled
    from productflow_backend.infrastructure.db.execution_models import ExecutionOperation
    from productflow_backend.presentation.schemas.image_set_workflows import ResultReviewResponse

    operation = session.get(ExecutionOperation, row.operation_id)
    snapshot = operation.input_snapshot_json
    selected = next(asset for asset in snapshot["assets"] if asset["role"] == "selected_composite")
    return ResultReviewResponse(
        environment=environment_identity(), set_id=row.image_set_id, document=row.report_json,
        input_sha256=row.input_hash, composite_sha256=selected["normalized_sha256"],
        model=snapshot["provider"]["model"], is_mock=snapshot["provider"]["transport_kind"] == "stub",
        historical=operation.state != "succeeded" or is_cancelled(session, operation), created_at=utc(row.created_at),
        **{key: getattr(row, key) for key in
           ("id", "context_id", "item_id", "operation_id", "attempt_id", "rules_version", "rules_sha256")},
    )


def prompt_response(row, *, applicable: bool = False):
    from productflow_backend.presentation.schemas.image_set_workflows import SlotPromptVersionResponse

    return SlotPromptVersionResponse(
        environment=environment_identity(), set_id=row.image_set_id, input_sha256=row.input_hash,
        copy=row.copy_text, document=row.result_json, applicable=applicable, created_at=utc(row.created_at),
        **{key: getattr(row, key) for key in (
            "id", "context_id", "item_id", "slot_draft_id", "revision_draft_id", "source",
            "source_prompt_version_id", "reference_asset_id", "visual_prompt", "rules_version",
            "rules_sha256", "operation_id", "attempt_id",
        )},
    )
