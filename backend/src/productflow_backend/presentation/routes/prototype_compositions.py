import hashlib

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from productflow_backend.application.composition import queries, submission
from productflow_backend.application.execution.queries import operation_response
from productflow_backend.infrastructure.db.execution_models import ExecutionArtifact
from productflow_backend.infrastructure.storage import LocalStorage
from productflow_backend.presentation.routes.prototype_tasks import Actor, Database, Key, mutate
from productflow_backend.presentation.schemas.prototype_compositions import (
    CompositionConfirmRequest,
    CompositionDraftRequest,
    CompositionUpdateRequest,
)
from productflow_backend.presentation.schemas.prototype_tasks import VersionRequest

router = APIRouter(prefix="/api", tags=["prototype-composition"])
ITEM = "/prototype-tasks/{task_id}/items/{item_id}"


@router.get("/composition-templates")
def templates(actor: Actor, session: Database):
    return queries.template_list(session)


@router.post(ITEM + "/composition-drafts")
def create(task_id: str, item_id: str, payload: CompositionDraftRequest, actor: Actor, session: Database, key: Key):
    def action():
        draft = submission.create_draft(session, task_id, item_id, payload.model_dump(mode="json"))
        return 201, queries.draft_response(draft)

    return mutate(session, actor, f"composition:{item_id}:create", key, payload, action)


@router.get(ITEM + "/composition-drafts/{draft_id}")
def detail(task_id: str, item_id: str, draft_id: str, actor: Actor, session: Database):
    return queries.draft_response(submission.draft_for_item(session, task_id, item_id, draft_id))


@router.patch(ITEM + "/composition-drafts/{draft_id}")
def update(
    task_id: str,
    item_id: str,
    draft_id: str,
    payload: CompositionUpdateRequest,
    actor: Actor,
    session: Database,
    key: Key,
):
    def action():
        draft = submission.update_draft(session, task_id, item_id, draft_id, payload.model_dump(mode="json"))
        return 200, queries.draft_response(draft)

    return mutate(session, actor, f"composition:{draft_id}:update", key, payload, action)


@router.post(ITEM + "/composition-drafts/{draft_id}/preflight")
def preflight(
    task_id: str, item_id: str, draft_id: str, payload: VersionRequest, actor: Actor, session: Database, key: Key
):
    prepared = {}

    def prepare():
        prepared.update(submission.prepare_draft(session, task_id, item_id, draft_id, payload.expected_row_version))

    def action():
        draft = submission.store_preflight(session, task_id, item_id, draft_id, payload.expected_row_version, prepared)
        return 200, queries.draft_response(draft)

    return mutate(
        session, actor, f"composition:{draft_id}:preflight", key, payload, action, prepare=prepare
    )


@router.post(ITEM + "/composition-drafts/{draft_id}/confirm")
def confirm(
    task_id: str,
    item_id: str,
    draft_id: str,
    payload: CompositionConfirmRequest,
    actor: Actor,
    session: Database,
    key: Key,
):
    prepared = {}

    def prepare():
        prepared.update(
            submission.prepare_draft(session, task_id, item_id, draft_id, payload.expected_draft_row_version)
        )

    def action():
        operation = submission.confirm_draft(
            session, task_id, item_id, draft_id, payload.model_dump(mode="json"), actor, prepared
        )
        return 202, operation_response(session, operation)

    return mutate(
        session, actor, f"composition:{draft_id}:confirm", key, payload, action, prepare=prepare
    )


@router.get(ITEM + "/composites/{composite_id}")
def composite(task_id: str, item_id: str, composite_id: str, actor: Actor, session: Database):
    return queries.composite_response(session, queries.owned_composite(session, task_id, item_id, composite_id))


def file_response(session, task_id: str, item_id: str, composite_id: str, *, download: bool):
    row = queries.owned_composite(session, task_id, item_id, composite_id)
    artifact = session.get(ExecutionArtifact, row.artifact_id)
    if artifact.availability != "available":
        raise HTTPException(404, "composite_unavailable")
    path = LocalStorage().resolve(artifact.storage_path)
    expected_hash, expected_size = row.output_sha256, artifact.byte_size
    session.rollback()
    try:
        with path.open("rb") as handle:
            valid = (
                path.stat().st_size == expected_size
                and hashlib.file_digest(handle, "sha256").hexdigest() == expected_hash
            )
    except OSError:
        valid = False
    if not valid:
        raise HTTPException(409, "composite_bytes_unavailable")
    return FileResponse(
        path,
        media_type="image/png",
        filename=f"composite-{composite_id}.png" if download else None,
        headers={"ETag": f'"{expected_hash}"', "Cache-Control": "private, no-cache"},
    )


@router.get(ITEM + "/composites/{composite_id}/content")
def content(task_id: str, item_id: str, composite_id: str, actor: Actor, session: Database):
    return file_response(session, task_id, item_id, composite_id, download=False)


@router.get(ITEM + "/composites/{composite_id}/download")
def download(task_id: str, item_id: str, composite_id: str, actor: Actor, session: Database):
    return file_response(session, task_id, item_id, composite_id, download=True)
