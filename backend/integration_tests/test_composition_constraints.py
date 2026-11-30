import copy
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from composition_support import confirm_local, local_draft, post, start_composition
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from test_execution_vertical import drain_inline

from productflow_backend.infrastructure.db.base import new_id
from productflow_backend.infrastructure.db.composition_models import CompositeVersion
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation
from productflow_backend.infrastructure.db.session import get_session_factory


def test_composition_missing_payload_resolution_fences_all_late_actions(synthetic_case):
    from composition_support import call_evidence

    from productflow_backend.domain.model_execution import canonical_hash

    client, url, operations, template = start_composition(synthetic_case)
    drain_inline(operations)
    draft_url, draft = local_draft(client, url, template)
    before = call_evidence(synthetic_case["experiment_run_id"])
    prepared = post(client, draft_url + "/preflight", {"expected_row_version": draft["row_version"]})
    payload = {
        "expected_row_version": client.get(url).json()["row_version"],
        "expected_draft_row_version": draft["row_version"],
        "content_language": draft["content_language"],
        "input_sha256": prepared["preflight"]["input_sha256"],
    }
    key = str(uuid4())
    outcome = post(
        client,
        f"/api/execution-requests/{key}/resolve",
        {
            "root_kind": "composition",
            "root_id": draft["id"],
            "action": "confirm",
            "payload_sha256": canonical_hash(payload),
        },
    )
    assert outcome == {"status": "closed"}
    response = client.post(draft_url + "/confirm", json=payload, headers={"Idempotency-Key": key})
    assert response.status_code == 409 and response.json()["detail"] == "submission_closed"
    assert client.get(draft_url).json()["accepted_operation_id"] is None
    assert call_evidence(synthetic_case["experiment_run_id"]) == before


def test_immutable_versions_and_cross_slot_references_rejected_by_database(synthetic_case):
    client, url, operations, template = start_composition(synthetic_case)
    drain_inline(operations)
    task = client.get(url).json()
    row = task["composites"][0]
    for table, identifier in [
        ("composite_versions", row["id"]),
        ("text_layer_versions", row["text_layer_version_id"]),
        ("layout_versions", row["layout_version_id"]),
        ("composition_template_versions", template),
    ]:
        with pytest.raises(IntegrityError, match="composition_version_immutable"):
            with get_session_factory()() as session, session.begin():
                session.execute(text(f"UPDATE {table} SET id=id WHERE id=:id"), {"id": identifier})
    draft_url, draft = local_draft(client, url, template)
    other = next(slot["id"] for slot in task["slots"] if slot["id"] != draft["item_id"])
    with pytest.raises(IntegrityError):
        with get_session_factory()() as session, session.begin():
            session.execute(
                text("UPDATE composition_drafts SET item_id=:other WHERE id=:id"), {"other": other, "id": draft["id"]}
            )
    with get_session_factory()() as session:
        source = session.get(CompositeVersion, row["id"])
        values = {column.name: getattr(source, column.name) for column in CompositeVersion.__table__.columns}
    values.update(id=new_id(), artifact_id=task["composites"][1]["artifact_id"], version_no=99)
    with pytest.raises(IntegrityError):
        with get_session_factory()() as session, session.begin():
            session.add(CompositeVersion(**values))
    operation, _ = confirm_local(client, url, draft_url, draft)
    with pytest.raises(IntegrityError, match="composition_draft_identity_immutable"):
        with get_session_factory()() as session, session.begin():
            session.execute(
                text("UPDATE composition_drafts SET row_version=row_version+1 WHERE id=:id"), {"id": draft["id"]}
            )
    drain_inline([operation["operation_id"]])


def test_confirmation_replay_snapshot_and_uncertain_commit_recovery(synthetic_case, monkeypatch):
    from sqlalchemy.exc import DBAPIError
    from sqlalchemy.orm import Session

    client, url, operations, template = start_composition(synthetic_case)
    drain_inline(operations)
    draft_url, draft = local_draft(client, url, template)
    prepared = post(client, draft_url + "/preflight", {"expected_row_version": draft["row_version"]})
    task = client.get(url).json()
    payload = {
        "expected_row_version": task["row_version"],
        "expected_draft_row_version": draft["row_version"],
        "content_language": draft["content_language"],
        "input_sha256": prepared["preflight"]["input_sha256"],
    }
    headers = {"Idempotency-Key": str(uuid4())}
    original = Session.commit

    def lost_ack(session):
        original(session)
        raise DBAPIError("COMMIT", {}, ConnectionError("synthetic acknowledgement loss"))

    with monkeypatch.context() as patch:
        patch.setattr(Session, "commit", lost_ack)
        response = client.post(draft_url + "/confirm", json=payload, headers=headers)
        assert response.status_code == 503, response.text
    scope = f"?root_kind=composition&root_id={draft['id']}&action=confirm"
    recovered = client.get(f"/api/execution-requests/{headers['Idempotency-Key']}" + scope).json()
    assert recovered["status"] == "committed"
    original_response = recovered["response"]
    assert post(client, draft_url + "/confirm", payload, 202, headers) == original_response
    assert (
        client.post(draft_url + "/confirm", json={**payload, "content_language": "ms-MY"}, headers=headers).status_code
        == 409
    )
    with get_session_factory()() as session:
        accepted = session.get(ExecutionOperation, original_response["operation_id"])
        snapshot = copy.deepcopy(accepted.input_snapshot_json)
    assert snapshot["composition"]["copy_payload"] == prepared["copy_payload"]
    assert snapshot["composition"]["content_language"] == prepared["content_language"]
    assert snapshot["composition"]["base"]["id"] == prepared["base_artifact_id"]
    drain_inline([original_response["operation_id"]])


def test_new_keys_cannot_bypass_confirmation_or_cross_root_ownership(synthetic_case):
    from composition_support import call_evidence

    client, url, operations, template = start_composition(synthetic_case)
    drain_inline(operations)
    task = client.get(url).json()
    before = call_evidence(synthetic_case["experiment_run_id"])
    draft_url, draft = local_draft(client, url, template)
    prepared = post(client, draft_url + "/preflight", {"expected_row_version": draft["row_version"]})
    payload = {
        "expected_row_version": client.get(url).json()["row_version"],
        "expected_draft_row_version": draft["row_version"],
        "content_language": draft["content_language"],
        "input_sha256": prepared["preflight"]["input_sha256"],
    }
    for changed in (
        {"content_language": "ms-MY"},
        {"input_sha256": "0" * 64},
        {"expected_draft_row_version": 999},
        {"expected_row_version": 999},
    ):
        result = client.post(
            draft_url + "/confirm", json={**payload, **changed}, headers={"Idempotency-Key": str(uuid4())}
        )
        assert result.status_code == 409, result.text
        assert result.json()["detail"] in {"composition_confirmation_stale", "row_version_conflict"}
    fresh_url, fresh = local_draft(client, url, template)
    result = client.post(
        fresh_url + "/confirm",
        json={
            **payload,
            "expected_row_version": client.get(url).json()["row_version"],
            "expected_draft_row_version": fresh["row_version"],
        },
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert result.status_code == 409 and result.json()["detail"] == "composition_confirmation_stale"
    update = {
        "expected_row_version": draft["row_version"],
        "copy_payload": draft["copy_payload"],
        "parameters": {"font_size": 40},
    }
    response = client.patch(draft_url, json=update, headers={"Idempotency-Key": str(uuid4())})
    assert response.status_code == 200 and response.json()["preflight"] is None
    assert (
        client.post(draft_url + "/confirm", json=payload, headers={"Idempotency-Key": str(uuid4())}).status_code == 409
    )
    other = next(row for row in task["composites"] if row["item_id"] != draft["item_id"])
    create_payload = {
        key: draft[key]
        for key in (
            "base_artifact_id",
            "parent_composite_id",
            "content_language",
            "copy_payload",
            "template_version_id",
            "parameters",
        )
    }
    for changed in (
        {"base_artifact_id": other["base_artifact_id"]},
        {"parent_composite_id": other["id"]},
        {"content_language": "fil-PH"},
    ):
        result = client.post(
            url + f"/items/{draft['item_id']}/composition-drafts",
            json={
                **create_payload,
                **changed,
                "expected_row_version": client.get(url).json()["row_version"],
            },
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert result.status_code == 409, result.text
    other_task = post(
        client,
        f"/api/products/{synthetic_case['product_id']}/prototype-tasks",
        {
            **{key: value for key, value in synthetic_case.items() if key != "product_id"},
            "content_language": "zh-CN",
            "output_spec": {"width": 800, "height": 800, "test_only": True},
        },
        201,
    )
    result = client.post(
        f"/api/prototype-tasks/{other_task['id']}/items/{draft['item_id']}/composition-drafts",
        json={
            **create_payload,
            "expected_row_version": other_task["row_version"],
        },
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert result.status_code == 404 and result.json()["detail"] == "composition_item_not_found"
    assert client.get(url).json()["composites"] == task["composites"]
    assert call_evidence(synthetic_case["experiment_run_id"]) == before


def test_concurrent_confirmation_serializes_same_slot_but_allows_another_slot(synthetic_case):
    from composition_support import call_evidence

    client, url, operations, template = start_composition(synthetic_case)
    drain_inline(operations)
    drafts = [local_draft(client, url, template, text=text) for text in ("版本 A", "版本 B")]
    prepared = [
        post(client, path + "/preflight", {"expected_row_version": draft["row_version"]}) for path, draft in drafts
    ]
    task = client.get(url).json()
    before = call_evidence(synthetic_case["experiment_run_id"])
    barrier = Barrier(2)

    def confirm(index):
        draft = prepared[index]
        barrier.wait(timeout=5)
        return client.post(
            drafts[index][0] + "/confirm",
            json={
                "expected_row_version": task["row_version"],
                "expected_draft_row_version": draft["row_version"],
                "content_language": draft["content_language"],
                "input_sha256": draft["preflight"]["input_sha256"],
            },
            headers={"Idempotency-Key": str(uuid4())},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(confirm, (0, 1)))
    assert sorted(row.status_code for row in results) == [202, 409]
    loser = next(index for index, row in enumerate(results) if row.status_code == 409)
    draft = prepared[loser]
    blocked = client.post(
        drafts[loser][0] + "/confirm",
        json={
            "expected_row_version": client.get(url).json()["row_version"],
            "expected_draft_row_version": draft["row_version"],
            "content_language": draft["content_language"],
            "input_sha256": draft["preflight"]["input_sha256"],
        },
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert blocked.status_code == 409 and blocked.json()["detail"] == "slot_already_active"
    other_item = next(row["id"] for row in task["slots"] if row["id"] != draft["item_id"])
    path, other_draft = local_draft(client, url, template, item_id=other_item)
    accepted, _ = confirm_local(client, url, path, other_draft)
    drain_inline(
        [next(row.json()["operation_id"] for row in results if row.status_code == 202), accepted["operation_id"]]
    )
    assert len(client.get(url).json()["composites"]) == 12
    assert call_evidence(synthetic_case["experiment_run_id"]) == before
