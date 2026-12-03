import pytest
from sqlalchemy import func, select
from test_image_set_generation import client as client
from test_image_set_generation import (
    count_calls,
    current,
    finish_image,
    headers,
    round_detail,
    start,
    update,
)
from test_image_set_generation import generation_ready as generation_ready
from test_image_set_generation import render_input as render_input

from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionOperation,
    ExecutionStage,
    ModelCall,
)
from productflow_backend.infrastructure.db.session import get_session_factory


def slot_path(root, generation, position):
    return f"/api/image-sets/{root['id']}/generations/{generation['id']}/items/{position['id']}"


def test_confirm_one_keeps_other_slots_and_uses_same_round_after_next_draft_edit(client, generation_ready):
    root = generation_ready
    response = start(client, root, position_key="selling-1")
    assert response.status_code == 202, response.text
    generation = response.json()
    first, second = generation["items"]
    assert generation["confirmation_mode"] == "per_slot" and second["operation"] is None
    finish_image(first["operation"]["id"])
    result = round_detail(client, root, generation)
    assert result["state"] == "active" and len(result["items"]) == 2 and count_calls() == 1
    root = current(client, root)
    update(client, root, info={**root["draft"]["info"], "name": "next draft"})
    path = slot_path(root, generation, second)
    saved = client.patch(path, headers=headers(), json={
        "expected_item_version": second["row_version"], "copy": "", "prompt": "An edited white background",
    })
    assert saved.status_code == 200, saved.text
    second = saved.json()["items"][1]
    assert second["row_version"] == 2 and second["copy"] == "" and count_calls() == 1
    key = headers()
    payload = {"expected_item_version": 2, "acknowledge_possible_duplicate_charge": False}
    accepted = client.post(path + "/confirm", headers=key, json=payload)
    assert accepted.status_code == 202, accepted.text
    assert client.post(path + "/confirm", headers=key, json=payload).json() == accepted.json()
    assert accepted.json()["id"] == generation["id"]
    finish_image(accepted.json()["items"][1]["operation"]["id"])
    assert count_calls() == 2 and round_detail(client, root, generation)["state"] == "finished"
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(ExecutionOperation).where(
            ExecutionOperation.image_set_generation_id == generation["id"], ExecutionOperation.purpose == "initial",
        )) == 2


def test_pending_slot_cas_cancel_and_accepted_input_protection(client, generation_ready):
    root = generation_ready
    generation = start(client, root, position_key="selling-1").json()
    first, second = generation["items"]
    payload = {"expected_item_version": 1, "copy": "Hello", "prompt": "Change"}
    assert client.patch(slot_path(root, generation, first), headers=headers(), json=payload).status_code == 409
    path = slot_path(root, generation, second)
    assert client.patch(path, headers=headers(), json=payload).status_code == 200
    assert client.patch(path, headers=headers(), json={**payload, "copy": "stale"}).status_code == 409
    cancelled = client.post(f"/api/image-sets/{root['id']}/generations/{generation['id']}/cancel", headers=headers(),
                            json={"expected_generation_version": generation["row_version"]})
    assert cancelled.status_code == 200
    assert len(cancelled.json()["items"]) == 2 and cancelled.json()["items"][1]["operation"] is None
    assert client.post(path + "/confirm", headers=headers(), json={"expected_item_version": 2}).status_code == 409
    assert client.patch(path, headers=headers(), json={**payload, "expected_item_version": 2}).status_code == 409


def test_other_unready_slot_does_not_block_confirmed_position(client, generation_ready):
    from test_image_set_planning import save

    root = generation_ready
    saved = save(client, root, [{"kind": "white", "number": 1, "purpose": "", "copy": "", "prompt": ""}])
    assert saved.status_code == 200, saved.text
    response = start(client, current(client, root), position_key="selling-1")
    assert response.status_code == 202, response.text
    generation = response.json()
    second = generation["items"][1]
    assert second["operation"] is None and second["prompt"] == ""
    rejected = client.post(slot_path(root, generation, second) + "/confirm", headers=headers(),
                           json={"expected_item_version": 1})
    assert rejected.status_code == 400 and count_calls() == 0


@pytest.mark.parametrize("state,outcome,requires_ack", [("running", "pending", False), ("cancelled", "unknown", True)])
def test_pending_confirmation_distinguishes_normal_dispatch_from_cancelled_unknown(
    client, generation_ready, state, outcome, requires_ack,
):
    root = generation_ready
    generation = start(client, root, position_key="selling-1").json()
    first, second = generation["items"]
    finish_image(first["operation"]["id"])
    # Ledger-only synthetic regression: no real transport is invoked.
    with get_session_factory()() as session, session.begin():
        operation = session.get(ExecutionOperation, first["operation"]["id"])
        operation.state = state
        call = session.scalar(select(ModelCall).join(ExecutionStage).join(ExecutionAttempt).where(
            ExecutionAttempt.operation_id == operation.id,
        ))
        call.transport_kind, call.outcome = "real", outcome
    assert round_detail(client, root, generation)["has_uncertain_request"] == requires_ack
    path = slot_path(root, generation, second) + "/confirm"
    result = client.post(path, headers=headers(), json={"expected_item_version": 1})
    assert result.status_code == (409 if requires_ack else 202), result.text
    if requires_ack:
        result = client.post(path, headers=headers(), json={
            "expected_item_version": 1, "acknowledge_possible_duplicate_charge": True,
        })
        assert result.status_code == 202, result.text
        with get_session_factory()() as session:
            operation = session.get(ExecutionOperation, result.json()["items"][1]["operation"]["id"])
            assert first["operation"]["id"] in operation.authorization_snapshot_json["image_set_acknowledged_unknowns"]


def test_slot_derived_prompt_cannot_differ_from_visible_prompt(client, generation_ready):
    from copy import deepcopy

    from productflow_backend.domain.model_execution import canonical_hash
    from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGenerationItem

    root = generation_ready
    generation = start(client, root, position_key="selling-1").json()
    second = generation["items"][1]
    with get_session_factory()() as session, session.begin():
        position = session.get(ImageSetGenerationItem, second["id"])
        data = deepcopy(position.snapshot_json)
        data["base_prompt"] = "hidden instruction"
        position.snapshot_json, position.input_hash = data, canonical_hash(data)
    response = client.post(slot_path(root, generation, second) + "/confirm", headers=headers(),
                           json={"expected_item_version": 1})
    assert response.status_code == 409 and count_calls() == 0


def test_first_confirm_remembers_closed_unknown_for_zero_model_local_edits(client, generation_ready):
    from productflow_backend.infrastructure.db.base import utcnow

    root = generation_ready
    old = start(client, root).json()
    for item in old["items"]:
        finish_image(item["operation"]["id"])
    old_id = old["items"][0]["operation"]["id"]
    with get_session_factory()() as session, session.begin():
        operation = session.get(ExecutionOperation, old_id)
        operation.state, operation.wait_closed_at = "unknown", utcnow()
    response = start(client, current(client, root), position_key="selling-1",
                     acknowledge_possible_duplicate_charge=True)
    assert response.status_code == 202, response.text
    generation = response.json()
    finish_image(generation["items"][0]["operation"]["id"])
    composite = round_detail(client, root, generation)["items"][0]["composite"]
    created = client.post(f"/api/image-sets/{root['id']}/composites/{composite['id']}/edit", headers=headers())
    assert created.status_code == 201, created.text
    draft = created.json()
    prefix = f"/api/image-sets/{root['id']}/compositions/{draft['id']}"
    checked = client.post(prefix + "/preflight", headers=headers(),
                          json={"expected_draft_version": draft["row_version"]})
    assert checked.status_code == 200, checked.text
    confirmed = client.post(prefix + "/confirm", headers=headers(), json={
        "expected_draft_version": draft["row_version"], "language": "zh",
        "input_sha256": checked.json()["input_sha256"],
    })
    assert confirmed.status_code == 202, confirmed.text
    finish_image(confirmed.json()["operation_id"])
    assert count_calls() == 3
