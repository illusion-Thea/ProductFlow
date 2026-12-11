"""One-slot image admission; preflight never queues or sends a provider request."""

from uuid import UUID

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.image_sets import reference_generation
from productflow_backend.application.image_sets.generation_queries import generation_response
from productflow_backend.application.image_sets.workflow_contexts import get_context
from productflow_backend.infrastructure.db.execution_repository import idempotent
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGeneration
from productflow_backend.presentation.deps import get_session, require_verified_admin
from productflow_backend.presentation.routes.image_set_requests import environment_identity
from productflow_backend.presentation.routes.image_set_workflows import require_workflow_environment
from productflow_backend.presentation.schemas.image_set_generation import GenerationStatusResponse
from productflow_backend.presentation.schemas.image_set_reference_generation import (
    ReferenceGenerationConfirm,
    ReferenceGenerationInput,
    ReferenceGenerationPreflight,
    ReferenceGenerationReceipt,
)

router = APIRouter(prefix="/api/image-sets", tags=["image-sets"],
                   dependencies=[Depends(require_verified_admin), Depends(require_workflow_environment)])


@router.get("/{image_set_id}/workflow-contexts/{context_id}/generation", response_model=GenerationStatusResponse | None)
def context_generation(image_set_id: UUID, context_id: UUID, session: Session = Depends(get_session)):
    get_context(session, str(image_set_id), str(context_id))
    identifier = session.scalar(select(ImageSetGeneration.id).where(
        ImageSetGeneration.context_id == str(context_id), ImageSetGeneration.image_set_id == str(image_set_id),
    ).order_by(ImageSetGeneration.created_at.desc(), ImageSetGeneration.id.desc()).limit(1))
    return generation_response(session, str(image_set_id), identifier, status_only=True) if identifier else None


@router.post("/{image_set_id}/workflow-contexts/{context_id}/items/{item_id}/generation/preflight",
             response_model=ReferenceGenerationPreflight)
def preflight(image_set_id: UUID, context_id: UUID, item_id: UUID, payload: ReferenceGenerationInput,
              session: Session = Depends(get_session)):
    prepared = reference_generation.prepare(session, str(image_set_id), str(context_id), str(item_id),
                                            payload.model_dump(mode="json"))
    return ReferenceGenerationPreflight(environment=environment_identity(),
                                        **reference_generation.preflight_response(session, prepared))


@router.post("/{image_set_id}/workflow-contexts/{context_id}/items/{item_id}/generation/confirm",
             response_model=ReferenceGenerationReceipt, status_code=202)
def confirm(image_set_id: UUID, context_id: UUID, item_id: UUID, payload: ReferenceGenerationConfirm,
            idempotency_key: UUID = Header(), actor: str = Depends(require_verified_admin),
            session: Session = Depends(get_session)):
    root, context, item = str(image_set_id), str(context_id), str(item_id)
    values, prepared = payload.model_dump(mode="json"), {}

    def prepare():
        prepared.update(reference_generation.prepare(session, root, context, item, values))

    def action():
        generation, position = reference_generation.accept(session, root, context, item, values, prepared, actor)
        result = ReferenceGenerationReceipt(
            environment=environment_identity(),
            set_id=root, context_id=context, item_id=item, draft_id=values["expected_draft_id"],
            accepted_draft_version=values["expected_row_version"], prompt_version_id=values["prompt_version_id"],
            input_sha256=values["preflight_sha256"], operation_id=position.latest_operation_id,
            generation_item_id=position.id, generation=generation_response(session, root, generation.id),
        )
        return 202, result.model_dump(mode="json")

    code, response = idempotent(session, actor=actor, route=f"image_sets:{root}:workflow:{context}:{item}:generate",
                               key=str(idempotency_key), payload=values, prepare=prepare, action=action)
    return JSONResponse(response, status_code=code)
