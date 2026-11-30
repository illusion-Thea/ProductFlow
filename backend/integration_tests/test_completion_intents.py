from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from productflow_backend.application import prototype
from productflow_backend.config import get_settings
from productflow_backend.domain.model_execution import canonical_hash
from productflow_backend.infrastructure.db.execution_models import ExecutionEvent, ModelCall, RequestIdempotency
from productflow_backend.infrastructure.db.prototype_models import ProductionTask
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.presentation.api import create_app


@pytest.fixture
def admin():
    with TestClient(create_app()) as client:
        assert client.post("/api/auth/session", json={"admin_key": get_settings().admin_access_key}).status_code == 200
        yield client


def intent(case):
    payload = {name: value for name, value in case.items() if name != "product_id"}
    scope = {"root_kind": "product", "root_id": case["product_id"], "action": "create-prototype"}
    return str(uuid4()), payload, {**scope, "payload_sha256": canonical_hash(payload)}


def assert_original_key_lock_wait():
    deadline = monotonic() + 4
    while monotonic() < deadline:
        with get_session_factory()() as session:
            if session.scalar(
                text("""
                SELECT count(*) FROM pg_stat_activity
                WHERE datname=current_database() AND pid<>pg_backend_pid()
                  AND wait_event_type='Lock' AND query LIKE '%request_idempotency%'
            """)
            ):
                return
        Event().wait(0.02)
    pytest.fail("Competing original-key statement never waited on the PostgreSQL transaction lock")


def test_resolve_unused_original_key_fences_late_write_without_model_calls(admin, synthetic_case):
    key, payload, resolution = intent(synthetic_case)
    path = f"/api/products/{synthetic_case['product_id']}/prototype-tasks"
    query = {name: value for name, value in resolution.items() if name != "payload_sha256"}
    with get_session_factory()() as session:
        before_calls = session.scalar(select(func.count()).select_from(ModelCall))
    assert admin.get(f"/api/execution-requests/{key}", params=query).json() == {"status": "not_found"}
    closed = admin.post(f"/api/execution-requests/{key}/resolve", json=resolution)
    assert closed.status_code == 200, closed.text
    assert closed.json() == {"status": "closed"}
    assert admin.post(f"/api/execution-requests/{key}/resolve", json=resolution).json() == closed.json()
    assert admin.get(f"/api/execution-requests/{key}", params=query).json() == closed.json()
    for body in (payload, {**payload, "sku": "changed"}):
        late = admin.post(path, json=body, headers={"Idempotency-Key": key})
        assert late.status_code == 409 and late.json()["detail"] == "submission_closed"
    with get_session_factory()() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ProductionTask)
                .where(ProductionTask.product_id == synthetic_case["product_id"])
            )
            == 0
        )
        assert session.scalar(select(func.count()).select_from(ModelCall)) == before_calls
        assert (
            session.scalar(
                select(func.count())
                .select_from(ExecutionEvent)
                .where(
                    ExecutionEvent.event_type == "submission_closed",
                    ExecutionEvent.payload_json["key"].as_string() == key,
                )
            )
            == 1
        )
    fresh = admin.post(path, json={**payload, "sku": "new explicit draft"}, headers={"Idempotency-Key": str(uuid4())})
    assert fresh.status_code == 201 and fresh.json()["draft"]["sku"] == "new explicit draft"


def test_resolve_committed_original_returns_it_without_cancelling_or_changing_it(admin, synthetic_case):
    key, payload, resolution = intent(synthetic_case)
    original = admin.post(
        f"/api/products/{synthetic_case['product_id']}/prototype-tasks", json=payload, headers={"Idempotency-Key": key}
    )
    assert original.status_code == 201
    resolved = admin.post(f"/api/execution-requests/{key}/resolve", json=resolution)
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "committed"
    assert resolved.json()["response"] == original.json()
    assert admin.get(f"/api/prototype-tasks/{original.json()['id']}").json() == original.json()


def test_resolve_waits_for_inflight_original_transaction(admin, synthetic_case, monkeypatch):
    key, payload, resolution = intent(synthetic_case)
    entered, release = Event(), Event()
    original_create = prototype.create_task

    def pause_creation(*args, **kwargs):
        task = original_create(*args, **kwargs)
        entered.set()
        assert release.wait(10)
        return task

    monkeypatch.setattr(prototype, "create_task", pause_creation)
    with ThreadPoolExecutor(max_workers=2) as executor:
        submitted = executor.submit(
            admin.post,
            f"/api/products/{synthetic_case['product_id']}/prototype-tasks",
            json=payload,
            headers={"Idempotency-Key": key},
        )
        assert entered.wait(5)
        closing = executor.submit(admin.post, f"/api/execution-requests/{key}/resolve", json=resolution)
        try:
            assert_original_key_lock_wait()
            assert not closing.done()
        finally:
            release.set()
        original, resolved = submitted.result(timeout=5), closing.result(timeout=5)
    assert original.status_code == 201 and resolved.status_code == 200
    assert resolved.json()["status"] == "committed"
    assert resolved.json()["response"] == original.json()


def test_unused_key_closure_wins_before_original_acceptance(admin, synthetic_case):
    key, payload, resolution = intent(synthetic_case)
    entered, release = Event(), Event()
    with get_session_factory()() as session:
        engine = session.get_bind()

    def hold_closure(connection, cursor, statement, parameters, context, executemany):
        if (
            statement.startswith("INSERT INTO request_idempotency")
            and isinstance(parameters, dict)
            and parameters.get("idempotency_key") == key
            and parameters.get("response_status") == 409
        ):
            entered.set()
            assert release.wait(10)

    event.listen(engine, "after_cursor_execute", hold_closure)
    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            closing = executor.submit(admin.post, f"/api/execution-requests/{key}/resolve", json=resolution)
            try:
                assert entered.wait(5)
                submitted = executor.submit(
                    admin.post,
                    f"/api/products/{synthetic_case['product_id']}/prototype-tasks",
                    json=payload,
                    headers={"Idempotency-Key": key},
                )
                assert_original_key_lock_wait()
                assert not submitted.done()
            finally:
                release.set()
            assert closing.result(timeout=5).json() == {"status": "closed"}
            rejected = submitted.result(timeout=5)
            assert rejected.status_code == 409 and rejected.json() == {"detail": "submission_closed"}
    finally:
        event.remove(engine, "after_cursor_execute", hold_closure)
    with get_session_factory()() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ProductionTask)
                .where(ProductionTask.product_id == synthetic_case["product_id"])
            )
            == 0
        )


def test_lost_closure_commit_receipt_can_be_reconciled_without_reopening_key(admin, synthetic_case, monkeypatch):
    key, payload, resolution = intent(synthetic_case)
    commit = Session.commit

    def lost_receipt(session):
        commit(session)
        raise OperationalError("synthetic commit receipt loss", None, Exception("synthetic disconnect"))

    with monkeypatch.context() as patch:
        patch.setattr(Session, "commit", lost_receipt)
        first = admin.post(f"/api/execution-requests/{key}/resolve", json=resolution)
    assert first.status_code == 503
    scope = {name: value for name, value in resolution.items() if name != "payload_sha256"}
    assert admin.get(f"/api/execution-requests/{key}", params=scope).json() == {"status": "closed"}
    assert admin.post(f"/api/execution-requests/{key}/resolve", json=resolution).json() == {"status": "closed"}
    late = admin.post(
        f"/api/products/{synthetic_case['product_id']}/prototype-tasks", json=payload, headers={"Idempotency-Key": key}
    )
    assert late.status_code == 409


def test_closure_keeps_other_actor_and_route_receipts_unchanged(admin, synthetic_case):
    key, payload, resolution = intent(synthetic_case)
    actor = f"shared_admin:{get_settings().execution_environment_id}"
    route = f"product:{synthetic_case['product_id']}:create-prototype"
    with get_session_factory()() as session, session.begin():
        for owner, scope in (("another_actor", route), (actor, route.replace("create-prototype", "run"))):
            session.add(
                RequestIdempotency(
                    actor_scope=owner,
                    route_scope=scope,
                    idempotency_key=key,
                    payload_sha256=canonical_hash(payload),
                    response_status=202,
                    response_json={"id": owner + scope},
                )
            )
    assert admin.post(f"/api/execution-requests/{key}/resolve", json=resolution).json() == {"status": "closed"}
    with get_session_factory()() as session:
        rows = list(session.scalars(select(RequestIdempotency).where(RequestIdempotency.idempotency_key == key)))
        assert len(rows) == 3
        for row in rows:
            if row.actor_scope != actor or row.route_scope != route:
                assert row.response_status == 202
                assert row.response_json == {"id": row.actor_scope + row.route_scope}


def test_resolve_rejects_invalid_or_unauthorized_requests(admin, synthetic_case):
    key, _, resolution = intent(synthetic_case)
    path = f"/api/execution-requests/{key}/resolve"
    with TestClient(create_app()) as anonymous:
        assert anonymous.post(path, json=resolution).status_code == 401
    for change in ({"payload_sha256": "bad"}, {"action": "delete-everything"}, {"root_kind": "other"}):
        assert admin.post(path, json={**resolution, **change}).status_code == 422
    assert admin.post("/api/execution-requests/not-a-uuid/resolve", json=resolution).status_code == 422


def test_preexisting_unfinished_record_is_not_assumed_safe_to_close(admin, synthetic_case):
    key, payload, resolution = intent(synthetic_case)
    actor = f"shared_admin:{get_settings().execution_environment_id}"
    route = f"product:{synthetic_case['product_id']}:create-prototype"
    with get_session_factory()() as session, session.begin():
        session.add(
            RequestIdempotency(
                actor_scope=actor, route_scope=route, idempotency_key=key, payload_sha256=canonical_hash(payload)
            )
        )
    response = admin.post(f"/api/execution-requests/{key}/resolve", json=resolution)
    assert response.status_code == 503
    with get_session_factory()() as session:
        row = session.scalar(select(RequestIdempotency).where(RequestIdempotency.idempotency_key == key))
        assert row.response_json is None and row.response_status is None
