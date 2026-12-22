from __future__ import annotations

import pytest
from sqlalchemy import select
from test_image_set_generation import finish_image, round_detail
from test_image_set_reference_generation import confirmed, execution_ids, generate, preflight
from test_image_set_workflow_execution import client as client
from test_image_set_workflow_execution import execution_client as execution_client
from test_image_set_workflow_execution import setup
from test_image_set_workflow_persistence import context, draft_url, patch, wh

from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionOperation,
    ExecutionStage,
    ModelCall,
)
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.model_gateway import UnknownProviderOutcome


def cancelled_source_and_new_context(client):
    root, old, url, draft = setup(client)
    payload, _ = preflight(client, old, url, confirmed(client, url, draft))
    receipt = generate(client, url, payload).json()

    class Unknown:
        def send(self, permit):
            raise UnknownProviderOutcome("isolated unknown image response")

    finish_image(receipt["operation_id"], Unknown())
    generation = round_detail(client, root, receipt["generation"])
    cancelled = client.post(f"/api/image-sets/{root['id']}/generations/{generation['id']}/cancel",
                            headers=wh(client), json={"expected_generation_version": generation["row_version"]})
    assert cancelled.status_code == 200, cancelled.text
    current = client.get(f"/api/image-sets/{root['id']}").json()
    changed = client.patch(f"/api/image-sets/{root['id']}", headers=wh(client), json={
        "expected_row_version": current["row_version"],
        "draft": {**current["draft"], "product_info_text": "新稿商品资料"},
    })
    assert changed.status_code == 200, changed.text
    new = context(client, changed.json())
    new_url = draft_url(root, new)
    saved = patch(client, new_url, client.get(new_url).json(), reference_asset_id=draft["reference_asset_id"])
    assert saved.status_code == 200, saved.text
    return root, new, new_url, confirmed(client, new_url, saved.json()), receipt


def synthetic_real_outcome(operation_id, outcome):
    # Ledger-only fixture: transport above is injected and never reaches an external provider.
    with get_session_factory()() as session, session.begin():
        call = session.scalar(select(ModelCall).join(ExecutionStage).join(ExecutionAttempt).where(
            ExecutionAttempt.operation_id == operation_id,
        ))
        call.transport_kind, call.outcome = "real", outcome


@pytest.mark.parametrize("outcome", ["unknown", "pending"])
def test_new_context_preflight_reports_cancelled_real_uncertainty_and_receipt_replays(client, outcome):
    root, ctx, url, draft, old = cancelled_source_and_new_context(client)
    synthetic_real_outcome(old["operation_id"], outcome)
    old_history = round_detail(client, root, old["generation"])
    before = execution_ids()
    payload, preview = preflight(client, ctx, url, draft)
    assert preview["has_uncertain_request"] is True
    assert client.get(f"/api/image-sets/{root['id']}/workflow-contexts/{ctx['id']}/generation",
                      headers=wh(client)).json() is None
    assert execution_ids() == before
    rejected = generate(client, url, {**payload, "acknowledge_possible_duplicate_charge": False})
    assert rejected.status_code == 409, rejected.text
    assert execution_ids() == before
    key = wh(client)
    request = {**payload, "acknowledge_possible_duplicate_charge": True}
    accepted = generate(client, url, request, key)
    assert accepted.status_code == 202, accepted.text
    after = execution_ids()
    assert generate(client, url, request, key).json() == accepted.json()
    assert execution_ids() == after
    assert generate(client, url, request).status_code == 409
    with get_session_factory()() as session:
        operation = session.get(ExecutionOperation, accepted.json()["operation_id"])
        assert operation.authorization_snapshot_json["image_set_acknowledged_unknowns"] == [old["operation_id"]]
        assert "has_uncertain_request" not in operation.input_snapshot_json
    assert round_detail(client, root, old["generation"]) == old_history
    assert client.get(url).json() == draft


def test_preflight_risk_is_advisory_and_admission_rechecks_current_ledger(client):
    _, ctx, url, draft, old = cancelled_source_and_new_context(client)
    payload, preview = preflight(client, ctx, url, draft)
    assert preview["has_uncertain_request"] is False
    synthetic_real_outcome(old["operation_id"], "unknown")
    before = execution_ids()
    response = generate(client, url, {**payload, "acknowledge_possible_duplicate_charge": False})
    assert response.status_code == 409, response.text
    assert execution_ids() == before
    refreshed, risk = preflight(client, ctx, url, draft)
    assert risk["has_uncertain_request"] is True
    assert refreshed["preflight_sha256"] == payload["preflight_sha256"]
