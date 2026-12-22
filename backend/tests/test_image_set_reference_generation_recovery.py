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


def test_cancel_before_image_dispatch_can_explicitly_retry_same_position(client):
    from test_image_set_analysis import count_calls
    from test_image_set_generation_recovery import act

    root, ctx, url, draft = setup(client)
    payload, _ = preflight(client, ctx, url, confirmed(client, url, draft))
    receipt = generate(client, url, payload).json()
    generation, original = receipt["generation"], receipt["operation_id"]
    cancelled = act(client, root, generation, 0, "cancel").json()["items"][0]["operation"]
    assert cancelled["state"] == "cancelled" and count_calls() == 0
    path = f"/api/image-sets/{root['id']}/generations/{generation['id']}/operations/{original}/retry"
    body, key = {"expected_operation_version": cancelled["row_version"]}, wh(client)
    result = client.post(path, headers=key, json=body)
    assert result.status_code == 200, result.text
    assert client.post(path, headers=key, json=body).json() == result.json()
    assert client.post(path, headers=wh(client), json=body).status_code == 409
    current = result.json()["items"][0]["operation"]["id"]
    with get_session_factory()() as session:
        old, new = (session.get(ExecutionOperation, op) for op in (original, current))
        assert old.state == "cancelled" and new.parent_operation_id == old.id
        assert new.input_snapshot_json == old.input_snapshot_json
    for op in (original, current, current):
        finish_image(op)
    assert count_calls() == 1
    assert round_detail(client, root, generation)["items"][0]["composite"]


def test_cancel_after_image_dispatch_does_not_enable_undispatched_retry(client):
    from test_image_set_generation_recovery import act

    root, ctx, url, draft = setup(client)
    payload, _ = preflight(client, ctx, url, confirmed(client, url, draft))
    receipt = generate(client, url, payload).json()

    class Lost:
        def send(self, permit):
            raise UnknownProviderOutcome("injected")

    finish_image(receipt["operation_id"], Lost())
    generation = receipt["generation"]
    assert act(client, root, generation, 0, "cancel").status_code == 200
    before = execution_ids()
    assert act(client, root, generation, 0, "retry", acknowledge_possible_duplicate_charge=True).status_code == 409
    assert execution_ids() == before


def test_claimed_first_image_can_be_cancelled_twice_without_dispatching_old_claim(client, monkeypatch):
    from test_image_set_analysis import count_calls, stages
    from test_image_set_generation_recovery import act

    from productflow_backend.application.execution.dispatch import authorize_dispatch, claim_stage
    from productflow_backend.config import get_settings

    root, ctx, url, draft = setup(client)
    payload, _ = preflight(client, ctx, url, confirmed(client, url, draft))
    receipt = generate(client, url, payload).json()
    generation, current = receipt["generation"], receipt["operation_id"]
    settings = get_settings()
    for _ in range(2):
        stage = stages(current, "model_image")[0]
        token = claim_stage(stage.id, stage.schedule_generation, settings.execution_environment_id,
                            settings.execution_release_id)
        assert token and act(client, root, generation, 0, "cancel").status_code == 200
        assert authorize_dispatch(stage.id, token) is None
        with monkeypatch.context() as off:
            off.setattr(settings, "image_set_reference_workflow_enabled", False)
            assert act(client, root, generation, 0, "retry").status_code == 403
        retry = act(client, root, generation, 0, "retry")
        assert retry.status_code == 200, retry.text
        current = retry.json()["items"][0]["operation"]["id"]
    assert count_calls() == 0
    finish_image(current)
    assert count_calls() == 1
