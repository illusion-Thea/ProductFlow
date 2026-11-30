import json
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select
from test_execution_vertical import drain_inline

from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.composition_models import CompositionTemplateVersion
from productflow_backend.infrastructure.db.execution_models import ModelCall
from productflow_backend.infrastructure.db.prototype_models import ExperimentRun
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.verification import manifest
from productflow_backend.presentation.api import create_app


def post(client, url, payload, status=200, headers=None):
    response = client.post(url, json=payload, headers=headers or {"Idempotency-Key": str(uuid4())})
    assert response.status_code == status, response.text
    return response.json()


def start_composition(case, *, language="zh-CN", legacy=False):
    client = TestClient(create_app())
    client.post("/api/auth/session", json={"admin_key": get_settings().admin_access_key}).raise_for_status()
    with get_session_factory()() as session:
        template = session.scalar(select(CompositionTemplateVersion.id))
    payload = {key: value for key, value in case.items() if key != "product_id"}
    payload.update(content_language=language, output_spec={"width": 800, "height": 800, "test_only": True})
    if not legacy:
        payload["composition_template_id"] = template
    task = post(client, f"/api/products/{case['product_id']}/prototype-tasks", payload, 201)
    url = f"/api/prototype-tasks/{task['id']}"
    operation = post(
        client,
        url + "/text-preparations",
        {
            "expected_row_version": task["row_version"],
            "content_language": language,
        },
        202,
    )
    drain_inline([operation["operation_id"]])
    task = client.get(url).json()
    plan = task["plans"][-1]
    task = post(
        client,
        url + "/confirm",
        {
            "expected_row_version": task["row_version"],
            "plan_id": plan["id"],
            "plan_sha256": plan["input_sha256"],
            "content_language": language,
            "preview_revision": plan["preview_revision"],
        },
    )
    operations = post(
        client,
        url + "/generate",
        {
            "expected_row_version": task["row_version"],
            "accepted_plan_id": plan["id"],
        },
        202,
    )["operation_ids"]
    return client, url, operations, template


def local_draft(client, url, template, *, text=None, params=None, item_id=None):
    task = client.get(url).json()
    base = next(
        row
        for row in task["artifacts"]
        if row["asset_kind"] == "base_image" and (item_id is None or row["item_id"] == item_id)
    )
    previous = next((row for row in reversed(task["composites"]) if row["base_artifact_id"] == base["id"]), None)
    slot = next(slot for slot in task["plans"][-1]["slots"] if slot["item_id"] == base["item_id"])
    payload = {
        "expected_row_version": task["row_version"],
        "base_artifact_id": base["id"],
        "parent_composite_id": previous["id"] if previous else None,
        "content_language": task["draft_content_language"],
        "template_version_id": template,
        "parameters": params or {"font_size": 32, "text_height": 480},
        "copy_payload": {"version": 2, "summary": "manual revision", "content": {"kind": "freeform", "text": text}}
        if text is not None
        else slot["copy_payload"],
    }
    item_url = url + f"/items/{base['item_id']}"
    draft = post(client, item_url + "/composition-drafts", payload, 201)
    return item_url + f"/composition-drafts/{draft['id']}", draft


def confirm_local(client, url, draft_url, draft):
    prepared = post(client, draft_url + "/preflight", {"expected_row_version": draft["row_version"]})
    assert prepared["preflight"]["ready"], prepared
    task = client.get(url).json()
    payload = {
        "expected_row_version": task["row_version"],
        "expected_draft_row_version": prepared["row_version"],
        "content_language": prepared["content_language"],
        "input_sha256": prepared["preflight"]["input_sha256"],
    }
    return post(client, draft_url + "/confirm", payload, 202), payload


def call_evidence(experiment_id):
    with get_session_factory()() as session:
        calls = list(session.scalars(select(ModelCall).where(ModelCall.experiment_run_id == experiment_id)))
        ids = {row.id for row in calls}
        ledger = sorted((row.id, row.modality, row.quota_sequence) for row in calls)
        quota = session.get(ExperimentRun, experiment_id).image_reserved_count
    path = Path(manifest()["run_root"]) / "evidence/stub-requests.jsonl"
    requests = [json.loads(line) for line in path.read_text().splitlines() if json.loads(line)["call_id"] in ids]
    return {"ledger": ledger, "transport": requests, "image_reserved_count": quota}
