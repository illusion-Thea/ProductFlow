from fastapi import APIRouter, Response

from productflow_backend.application import mask_edit
from productflow_backend.application.execution.queries import operation_response
from productflow_backend.presentation.routes.prototype_tasks import Actor, Database, Key, mutate
from productflow_backend.presentation.schemas.prototype_masks import MaskConfirmRequest, MaskPrepareRequest

router = APIRouter(prefix="/api/prototype-tasks/{task_id}/items/{item_id}", tags=["prototype-mask"])


@router.get("/bases/{base_id}/mask-preview")
def preview(task_id: str, item_id: str, base_id: str, actor: Actor, session: Database):
    return Response(mask_edit.base_preview(session, task_id, item_id, base_id), media_type="image/png",
                    headers={"Cache-Control": "private, no-cache"})


@router.post("/masks")
def prepare(task_id: str, item_id: str, payload: MaskPrepareRequest, actor: Actor, session: Database, key: Key):
    prepared = {}

    def preflight():
        prepared.update(mask_edit.prepare(session, task_id, item_id, payload.model_dump(mode="json")))

    def action():
        row = mask_edit.save_prepared(session, task_id, item_id, payload.model_dump(mode="json"), prepared)
        return 201, mask_edit.response(row)

    return mutate(session, actor, f"mask:{item_id}:prepare", key, payload, action, prepare=preflight)


@router.post("/masks/{mask_id}/confirm")
def confirm(task_id: str, item_id: str, mask_id: str, payload: MaskConfirmRequest, actor: Actor,
            session: Database, key: Key):
    prepared = {}

    def preflight():
        prepared["hash"] = mask_edit.verify_prepared(session, task_id, item_id, mask_id)

    def action():
        operation = mask_edit.confirm(session, task_id, item_id, mask_id, payload.model_dump(), actor, prepared["hash"])
        return 202, operation_response(session, operation)

    return mutate(session, actor, f"mask:{mask_id}:confirm", key, payload, action, prepare=preflight)


@router.get("/masks/{mask_id}/{kind}")
def content(task_id: str, item_id: str, mask_id: str, kind: str, actor: Actor, session: Database):
    from productflow_backend.domain.errors import NotFoundError

    if kind not in {"base", "alpha"}:
        raise NotFoundError("mask_input_not_found")
    snapshot = mask_edit.owned_mask(session, task_id, item_id, mask_id).snapshot_json
    session.rollback()
    return Response(mask_edit.read_input(snapshot, kind), media_type="image/png",
                    headers={"Cache-Control": "private, no-cache"})
