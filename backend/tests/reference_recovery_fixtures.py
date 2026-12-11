"""S6 image recovery fixtures shared by the guarded mock integration runners."""
from datetime import timedelta
from unittest.mock import patch as mock_patch

from sqlalchemy import select
from test_image_set_analysis import stages
from test_image_set_generation import finish_image, round_detail
from test_image_set_generation_recovery import act
from test_image_set_reference_generation import confirmed, generate, preflight
from test_image_set_workflow_execution import setup
from test_image_set_workflow_persistence import context, draft_url, patch, ready, ref, wh

from productflow_backend.application.execution.recovery import scan_deadlines
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionOperation,
    ExecutionStage,
    LocalRecoveryExecution,
    OutboxEvent,
)
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.model_gateway import UnknownProviderOutcome
from productflow_backend.infrastructure.storage import LocalStorage


class Unknown:
    def send(self, permit):
        raise UnknownProviderOutcome("isolated S6 recovery fixture")


def update_root(client, root, **changes):
    current = client.get(f"/api/image-sets/{root['id']}").json()
    response = client.patch(f"/api/image-sets/{root['id']}", headers=wh(client), json={
        "expected_row_version": current["row_version"], "draft": {**current["draft"], **changes},
    })
    assert response.status_code == 200, response.text
    return response.json()


def new_context_risk(client):
    root = ready(client)
    root = update_root(client, root, types={kind: {"enabled": kind == "selling", "count": 1}
                                          for kind in root["draft"]["types"]})
    old = context(client, root)
    url = draft_url(root, old)
    reference = ref(client, root).json()
    draft = patch(client, url, client.get(url).json(), reference_asset_id=reference["id"]).json()
    payload, _ = preflight(client, old, url, confirmed(client, url, draft))
    accepted = generate(client, url, payload)
    assert accepted.status_code == 202, accepted.text
    receipt = accepted.json()
    finish_image(receipt["operation_id"], Unknown())
    closed = act(client, root, receipt["generation"], 0, "close-wait")
    assert closed.status_code == 200 and closed.json()["state"] == "finished", closed.text
    root = update_root(client, root, product_info_text="新稿，保留旧请求的未知记录")
    new = context(client, root)
    url = draft_url(root, new)
    draft = patch(client, url, client.get(url).json(), reference_asset_id=reference["id"]).json()
    draft = confirmed(client, url, draft)
    return {"root": root["id"], "context": new["id"], "draft_path": url,
            "old_generation": receipt["generation"]["id"], "old_operation": receipt["operation_id"],
            "draft": draft, "context_detail": new}


def management(client, *, readonly):
    root, ctx, url, draft = setup(client)
    receipts = []
    for index in range(3):
        path = draft_url(root, ctx, index)
        current = draft if index == 0 else patch(client, path, client.get(path).json(),
                                                 reference_asset_id=draft["reference_asset_id"]).json()
        current = confirmed(client, path, current)
        payload, _ = preflight(client, ctx, path, current)
        accepted = generate(client, path, payload)
        assert accepted.status_code == 202, accepted.text
        receipts.append(accepted.json())
    # Delay only this fixture's queued delivery so a real browser can cancel it before dispatch.
    with get_session_factory()() as session, session.begin():
        for stage in session.scalars(select(ExecutionStage).join(ExecutionAttempt).where(
            ExecutionAttempt.operation_id == receipts[0]["operation_id"],
        )):
            stage.queue_deadline_at = utcnow() + timedelta(hours=1)
            for event in session.scalars(select(OutboxEvent).where(OutboxEvent.stage_id == stage.id)):
                event.available_at = utcnow() + timedelta(hours=1)
    finish_image(receipts[1]["operation_id"], Unknown())
    original = LocalStorage.save_execution_bytes

    def fail(storage, path, content):
        if path.startswith("artifacts/"):
            raise OSError("isolated S6 local storage failure")
        return original(storage, path, content)

    with mock_patch.object(LocalStorage, "save_execution_bytes", fail):
        finish_image(receipts[2]["operation_id"])
    stage = stages(receipts[2]["operation_id"], "local_store")[0]
    with get_session_factory()() as session, session.begin():
        recovery = session.scalar(select(LocalRecoveryExecution).where(LocalRecoveryExecution.stage_id == stage.id))
        recovery.deadline_at = utcnow() - timedelta(seconds=1)
    scan_deadlines(source_kind="image_set")
    detail = round_detail(client, root, receipts[0]["generation"])
    assert [p["operation"]["state"] for p in detail["items"][:3]] == ["queued", "unknown", "awaiting_local_decision"]
    for index in range(3):
        path = draft_url(root, ctx, index)
        changes = {"copy": "已改草稿，执行仍用原方案"} if index == 0 else {"reference_asset_id": None}
        saved = patch(client, path, client.get(path).json(), **changes)
        assert saved.status_code == 200 and saved.json()["confirmed_prompt_version_id"] is None, saved.text
    if readonly:
        context(client, update_root(client, root, product_info_text="使已受理任务所在旧稿只读"))
    with get_session_factory()() as session:
        snapshots = {r["operation_id"]: session.get(ExecutionOperation, r["operation_id"]).input_snapshot_json
                     for r in receipts}
    return {"root": root["id"], "context": ctx["id"], "generation": detail["id"],
            "draft_paths": [draft_url(root, ctx, i) for i in range(3)], "snapshots": snapshots,
            "operations": [r["operation_id"] for r in receipts]}
