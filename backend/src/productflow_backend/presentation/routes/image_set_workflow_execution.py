"""Explicit per-slot text submission, actions, bounded status and immutable result history."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.image_sets import (
    image_revisions,
    result_reviews,
    slot_workflows,
    workflow_execution,
    workflow_inputs,
)
from productflow_backend.application.image_sets.generation import get_generation
from productflow_backend.application.image_sets.generation_queries import get_composite
from productflow_backend.application.image_sets.workflow_contexts import require_workflow_enabled
from productflow_backend.application.image_sets.workflow_status import operation_status, workflow_status
from productflow_backend.domain.model_execution import ExecutionConflict
from productflow_backend.infrastructure.db.execution_repository import idempotent
from productflow_backend.infrastructure.db.image_set_workflow_models import ImageSetSlotPromptVersion
from productflow_backend.presentation.deps import get_session, require_verified_admin
from productflow_backend.presentation.routes.image_set_requests import (
    environment_identity,
    require_matching_environment,
)
from productflow_backend.presentation.routes.image_set_workflows import require_workflow_environment
from productflow_backend.presentation.schemas.image_set_workflow_execution import (
    AnalysisSubmit,
    OperationAction,
    OperationReceipt,
    ResultReviewStatus,
    ReviewSubmit,
    RewriteSubmit,
    WorkflowAction,
    WorkflowStatus,
)
from productflow_backend.presentation.schemas.image_set_workflows import ResultReviewResponse, SlotPromptVersionResponse

router = APIRouter(
    prefix="/api/image-sets",
    tags=["image-sets"],
    dependencies=[Depends(require_verified_admin), Depends(require_matching_environment)],
)


def receipt(session: Session, operation) -> dict:
    return OperationReceipt(
        environment=environment_identity(),
        set_id=operation.image_set_id,
        context_id=operation.image_set_context_id,
        item_id=operation.image_set_item_id,
        operation_id=operation.id,
        accepted_draft_version=operation.input_snapshot_json["draft_row_version"],
        accepted_revision_version=operation.input_snapshot_json["revision_row_version"],
        operation=operation_status(session, operation),
    ).model_dump(mode="json")


def submit(session, actor, route, key, payload, prepare) -> JSONResponse:
    prepared = {}

    def prepare_request():
        prepared.update(prepare())

    def action():
        operation = workflow_execution.accept_text(
            session, prepared, actor, payload.acknowledge_possible_duplicate_charge
        )
        session.flush()
        return 202, receipt(session, operation)

    code, response = idempotent(
        session,
        actor=actor,
        route=route,
        key=str(key),
        payload=payload.model_dump(mode="json"),
        prepare=prepare_request,
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.post(
    "/{image_set_id}/workflow-contexts/{context_id}/items/{item_id}/analyses",
    response_model=OperationReceipt,
    status_code=202,
    dependencies=[Depends(require_workflow_environment)],
)
def submit_analysis(
    image_set_id: UUID,
    context_id: UUID,
    item_id: UUID,
    payload: AnalysisSubmit,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
):
    return submit(
        session,
        actor,
        f"image_sets:{image_set_id}:workflow:{context_id}:{item_id}:analyses",
        idempotency_key,
        payload,
        lambda: workflow_inputs.prepare_inputs(
            session,
            str(image_set_id),
            str(context_id),
            str(item_id),
            "reference_analysis",
            draft_id=str(payload.expected_draft_id),
            draft_version=payload.expected_draft_version,
        ),
    )


@router.post(
    "/{image_set_id}/image-revisions/{revision_id}/prompt-rewrites",
    response_model=OperationReceipt,
    status_code=202,
    dependencies=[Depends(require_workflow_environment)],
)
def submit_rewrite(
    image_set_id: UUID,
    revision_id: UUID,
    payload: RewriteSubmit,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
):
    def prepare():
        require_workflow_enabled()
        revision = image_revisions.get_draft(session, str(image_set_id), str(revision_id))
        if not revision.context_id:
            raise ExecutionConflict("此改稿尚未绑定单槽工作流，请从对应成图创建改稿")
        return workflow_inputs.prepare_inputs(
            session,
            str(image_set_id),
            revision.context_id,
            revision.image_set_item_id,
            "prompt_rewrite",
            draft_id=str(payload.expected_draft_id),
            draft_version=payload.expected_draft_version,
            revision_id=revision.id,
            revision_version=payload.expected_revision_version,
        )

    return submit(
        session,
        actor,
        f"image_sets:{image_set_id}:image-revisions:{revision_id}:prompt-rewrites",
        idempotency_key,
        payload,
        prepare,
    )


@router.post(
    "/{image_set_id}/composites/{composite_id}/reviews",
    response_model=OperationReceipt,
    status_code=202,
    dependencies=[Depends(require_workflow_environment)],
)
def submit_review(
    image_set_id: UUID,
    composite_id: UUID,
    payload: ReviewSubmit,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
):
    def prepare():
        require_workflow_enabled()
        composite = get_composite(session, str(image_set_id), str(composite_id))
        generation = get_generation(session, str(image_set_id), composite.image_set_generation_id)
        if not generation.context_id:
            raise ExecutionConflict("此版本不属于单槽参考工作流")
        return workflow_inputs.prepare_inputs(
            session,
            str(image_set_id),
            generation.context_id,
            composite.image_set_item_id,
            "result_review",
            composite_id=composite.id,
            include_reference=payload.include_reference,
        )

    return submit(
        session,
        actor,
        f"image_sets:{image_set_id}:composites:{composite_id}:reviews",
        idempotency_key,
        payload,
        prepare,
    )


@router.get("/{image_set_id}/workflow-contexts/{context_id}/status", response_model=WorkflowStatus)
def get_status(image_set_id: UUID, context_id: UUID, session: Session = Depends(get_session)):
    return {"environment": environment_identity(), **workflow_status(session, str(image_set_id), str(context_id))}


@router.get("/{image_set_id}/workflow-operations/{operation_id}", response_model=OperationReceipt)
def get_operation(image_set_id: UUID, operation_id: UUID, session: Session = Depends(get_session)):
    return receipt(session, workflow_execution.get_operation(session, str(image_set_id), str(operation_id)))


@router.post(
    "/{image_set_id}/workflow-operations/{operation_id}/{action_name}",
    response_model=OperationReceipt,
    dependencies=[Depends(require_workflow_environment)],
)
def act(
    image_set_id: UUID,
    operation_id: UUID,
    action_name: WorkflowAction,
    payload: OperationAction,
    idempotency_key: UUID = Header(),
    actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
):
    def action():
        operation = workflow_execution.operation_action(
            session, str(image_set_id), str(operation_id), action_name, payload.model_dump(), actor
        )
        session.flush()
        return 202 if action_name == "retry" else 200, receipt(session, operation)

    code, response = idempotent(
        session,
        actor=actor,
        route=f"image_sets:{image_set_id}:workflow-operations:{operation_id}:{action_name}",
        key=str(idempotency_key),
        payload=payload.model_dump(),
        action=action,
    )
    return JSONResponse(response, status_code=code)


@router.get(
    "/{image_set_id}/workflow-contexts/{context_id}/items/{item_id}/prompt-versions",
    response_model=list[SlotPromptVersionResponse],
)
def prompts(
    image_set_id: UUID,
    context_id: UUID,
    item_id: UUID,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
    session: Session = Depends(get_session),
):
    from productflow_backend.application.image_sets.reference_analysis import applicable
    from productflow_backend.presentation.image_set_workflow_serialization import prompt_response

    slot_workflows.get_draft(session, str(image_set_id), str(context_id), str(item_id))
    rows = session.scalars(
        select(ImageSetSlotPromptVersion)
        .where(
            ImageSetSlotPromptVersion.context_id == str(context_id),
            ImageSetSlotPromptVersion.item_id == str(item_id),
        )
        .order_by(ImageSetSlotPromptVersion.created_at.desc(), ImageSetSlotPromptVersion.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return [prompt_response(row, applicable=applicable(session, row)) for row in rows]


@router.get("/{image_set_id}/composites/{composite_id}/reviews", response_model=list[ResultReviewResponse])
def reviews(
    image_set_id: UUID,
    composite_id: UUID,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
    session: Session = Depends(get_session),
):
    from productflow_backend.presentation.image_set_workflow_serialization import review_response

    return [review_response(session, row) for row in
            result_reviews.list_reviews(session, str(image_set_id), str(composite_id), offset, limit)]


@router.get("/{image_set_id}/composites/{composite_id}/review-status", response_model=ResultReviewStatus)
def review_status(image_set_id: UUID, composite_id: UUID, session: Session = Depends(get_session)):
    return {"environment": environment_identity(),
            **result_reviews.review_status(session, str(image_set_id), str(composite_id))}
