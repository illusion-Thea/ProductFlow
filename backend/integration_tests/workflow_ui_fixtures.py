"""Seed fault paths through real application code in the registered mock UI environment."""
from __future__ import annotations

import json
import os
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import patch as mock_patch

from fastapi.testclient import TestClient
from PIL import Image
from reference_recovery_fixtures import management, new_context_risk
from reference_revision_ui_fixtures import revision_restoration
from sqlalchemy import select
from test_image_set_analysis import run_local, run_model, stages
from test_image_set_workflow_execution import operation, setup, submit
from test_image_set_workflow_persistence import context as create_context
from test_image_set_workflow_persistence import draft_url, patch, wh

from productflow_backend.application.execution.recovery import scan_deadlines
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.execution_models import LocalRecoveryExecution
from productflow_backend.infrastructure.db.session import get_engine, get_session_factory
from productflow_backend.infrastructure.model_gateway import UnknownProviderOutcome
from productflow_backend.infrastructure.storage import LocalStorage
from productflow_backend.presentation.api import create_app


def history_fixture(client) -> dict:
    root, old, url, draft = setup(client)
    saved = patch(client, url, draft, copy="历史保留文案", visual_prompt="使用商品原图 A 的旧稿画面方案。")
    assert saved.status_code == 200, saved.text
    removed = patch(client, url, saved.json(), reference_asset_id=None)
    assert removed.status_code == 200, removed.text
    original_id = old["snapshot"]["product_assets"][0]["asset_id"]
    stream = BytesIO()
    Image.new("RGB", (80, 120), "blue").save(stream, format="PNG")
    replaced = client.post(f"/api/image-sets/{root['id']}/assets", headers=wh(client),
        data={"expected_row_version": root["row_version"], "replace_asset_id": original_id},
        files={"images": ("product-B.png", stream.getvalue(), "image/png")})
    assert replaced.status_code == 200, replaced.text
    current = create_context(client, replaced.json())
    return {"root": root["id"], "old_context": old["id"], "new_context": current["id"],
            "original_asset": original_id, "current_asset": current["snapshot"]["product_assets"][0]["asset_id"],
            "draft_path": url, "version": saved.json()["selected_prompt_version_id"]}


def seed() -> dict:
    contract = json.loads(Path(os.environ["PF_RUNTIME_CONTRACT"]).read_text())
    settings = get_settings()
    assert contract["mock_only"] and contract["role"] == "check" and settings.execution_stub_only
    assert settings.image_set_real_request_limit == 0 and get_engine().url.database == contract["database"]["name"]

    class Unknown:
        def send(self, permit):
            raise UnknownProviderOutcome("isolated browser fault injection")

    original = LocalStorage.save_execution_bytes

    def fail(self, path, content):
        if path.startswith("artifacts/"):
            raise OSError("isolated browser disk failure")
        return original(self, path, content)

    with TestClient(create_app()) as client:
        auth = client.post("/api/auth/verified-session", json={"admin_key": settings.admin_access_key})
        assert auth.status_code == 200
        root, context, url, draft = setup(client)
        identifiers = []
        for index in range(3):
            path = draft_url(root, context, index)
            current = draft if index == 0 else patch(client, path, client.get(path).json(),
                reference_asset_id=draft["reference_asset_id"]).json()
            accepted = submit(client, path, current)
            assert accepted.status_code == 202, accepted.text
            identifier = accepted.json()["operation_id"]
            identifiers.append(identifier)
            run_model(identifier, Unknown() if index != 1 else None)
            if index == 1:
                with mock_patch.object(LocalStorage, "save_execution_bytes", fail):
                    run_local(identifier)
                stage = stages(identifier, "local_store")[0]
                with get_session_factory()() as session, session.begin():
                    recovery = session.scalar(select(LocalRecoveryExecution).where(
                        LocalRecoveryExecution.stage_id == stage.id))
                    recovery.deadline_at = utcnow() - timedelta(seconds=1)
                scan_deadlines(source_kind="image_set")
                assert operation(client, root, identifier)["state"] == "awaiting_local_decision"
            else:
                assert operation(client, root, identifier)["state"] == "unknown"
        return {"root": root["id"], "context": context["id"], "operations": identifiers,
                "items": [row["item_id"] for row in context["snapshot"]["items"]], "history": history_fixture(client),
                "image_recovery": [management(client, readonly=False), management(client, readonly=True)],
                "image_risk": new_context_risk(client), "revision_restoration": revision_restoration(client)}


if __name__ == "__main__":
    print(json.dumps(seed()))
