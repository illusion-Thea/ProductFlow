"""Immutable text candidates/reports; never rewrite a newer draft or choose a generated image."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.image_sets.analysis import is_cancelled, response_document
from productflow_backend.application.image_sets.workflow_inputs import source_matches
from productflow_backend.domain.errors import BusinessValidationError
from productflow_backend.domain.image_set_reference import validate_reference_plan
from productflow_backend.domain.image_set_result_reviews import (
    REVIEW_RULES_VERSION,
    ResultReviewReport,
    VisualReviewDocument,
)
from productflow_backend.domain.image_set_workflow_execution import OUTPUTS
from productflow_backend.infrastructure.db.execution_repository import append_event
from productflow_backend.infrastructure.db.image_set_workflow_models import (
    ImageSetResultReview,
    ImageSetSlotPromptVersion,
)


def materialize_workflow(session: Session, operation, attempt, artifact, payload: bytes, *, late: bool) -> None:
    snapshot, task = operation.input_snapshot_json, operation.image_set_workflow_task
    model = ImageSetResultReview if task == "result_review" else ImageSetSlotPromptVersion
    if session.scalar(select(model.id).where(model.operation_id == operation.id)):
        return
    schema = OUTPUTS[task]
    if task == "result_review" and snapshot["rules_version"] == REVIEW_RULES_VERSION:
        schema = VisualReviewDocument
    result = schema.model_validate(response_document(payload)).model_dump(mode="json")
    owner = {
        "image_set_id": operation.image_set_id,
        "context_id": operation.image_set_context_id,
        "item_id": operation.image_set_item_id,
        "language": snapshot["language"],
        "operation_id": operation.id,
        "attempt_id": attempt.id,
        "input_hash": operation.input_hash,
        "rules_version": snapshot["rules_version"],
        "rules_sha256": snapshot["rules_sha256"],
    }
    if task == "result_review":
        if result["composite_id"] != snapshot["composite_id"]:
            raise ValueError("review_composite_mismatch")
        if snapshot["rules_version"] == REVIEW_RULES_VERSION:
            result = ResultReviewReport(**result, file_facts=snapshot["review_file_facts"]).model_dump(mode="json")
        row = ImageSetResultReview(**owner, composite_id=snapshot["composite_id"], report_json=result)
    else:
        if result["language"] != snapshot["language"]:
            raise ValueError("workflow_output_language_mismatch")
        prompt = result["visual_prompt" if task == "reference_analysis" else "edit_prompt"]
        if not prompt.strip():
            raise ValueError("workflow_output_prompt_empty")
        if task == "prompt_rewrite":
            limits = snapshot["response_schema"]["properties"]
            if len(prompt) > limits["edit_prompt"].get("maxLength", 100000) or (
                len(result["copy"]) > limits["copy"].get("maxLength", 16000)
            ):
                raise ValueError("workflow_rewrite_output_too_long")
        if task == "reference_analysis":
            try:
                limit = snapshot["response_schema"]["properties"]["visual_prompt"].get("maxLength", 100_000)
                validate_reference_plan(result["copy"], prompt, limit)
            except BusinessValidationError as error:
                raise ValueError("workflow_reference_plan_invalid") from error
        row = ImageSetSlotPromptVersion(
            **owner,
            slot_draft_id=snapshot["slot_draft_id"],
            revision_draft_id=snapshot["revision_draft_id"],
            reference_asset_id=snapshot["reference_asset_id"],
            source_prompt_version_id=snapshot["source_prompt_version_id"],
            source=task,
            copy_text=result["copy"],
            visual_prompt=prompt,
            result_json=result,
        )
    session.add(row)
    session.flush()
    applicable = not late and not is_cancelled(session, operation) and source_matches(session, snapshot)
    # The candidate is ready for explicit selection/confirmation in later UI stages; user text stays untouched.
    append_event(
        session,
        "workflow_candidate_ready" if applicable else "workflow_result_historical",
        f"workflow-result:{operation.id}",
        operation_id=operation.id,
        payload={"artifact_id": artifact.id, "result_id": row.id, "task": task, "input_hash": operation.input_hash},
    )
