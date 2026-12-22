"""Retained PG/app-role and Redis evidence; no external provider transport is enabled."""

from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from threading import Barrier, Event
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from test_image_set_workflow_execution import setup, submit
from test_image_set_workflow_failures import review, rewrite
from test_image_set_workflow_persistence import draft_url, patch, wh
from workflow_execution_fixtures import native_history

from productflow_backend.application.execution.recovery import scan_deadlines
from productflow_backend.config import get_settings
from productflow_backend.image_set_worker import start_workers
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionAttempt,
    ExecutionOperation,
    ExecutionStage,
    ModelCall,
    OutboxEvent,
)
from productflow_backend.infrastructure.db.session import get_engine, get_session_factory
from productflow_backend.infrastructure.outbox import execution_broker, publish_one
from productflow_backend.infrastructure.verification_process import process_identity, stop_owned
from productflow_backend.presentation.api import create_app


@pytest.fixture(scope="module")
def client():
    if not os.environ.get("PF_WORKFLOW_EXECUTION_EVIDENCE"):
        pytest.skip("Requires registered mock environment runner")
    contract = json.loads(Path(os.environ["PF_RUNTIME_CONTRACT"]).read_text())
    settings = get_settings()
    assert contract["mock_only"] and contract["role"] == "check" and settings.execution_stub_only
    assert settings.image_set_real_request_limit == 0 and settings.execution_environment_id == contract["id"]
    assert get_engine().url.database == contract["database"]["name"]
    assert get_engine().url.username == contract["database"]["app"]
    with get_engine().connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "20261211_0047"
    with get_session_factory()() as session:
        real_before = session.scalar(
            select(func.count()).select_from(ModelCall).where(ModelCall.transport_kind != "stub")
        )
    with TestClient(create_app()) as value:
        assert (
            value.post("/api/auth/verified-session", json={"admin_key": settings.admin_access_key}).status_code == 200
        )
        yield value
    with get_session_factory()() as session:
        assert (
            session.scalar(select(func.count()).select_from(ModelCall).where(ModelCall.transport_kind != "stub"))
            == real_before
        )


def parallel(*actions):
    barrier = Barrier(len(actions))

    def run(action):
        barrier.wait(timeout=10)
        return action()

    with ThreadPoolExecutor(max_workers=len(actions)) as pool:
        return list(pool.map(run, actions))


def calls(identifiers):
    with get_session_factory()() as session:
        return list(
            session.scalars(
                select(ModelCall)
                .join(ExecutionStage)
                .join(ExecutionAttempt)
                .where(ExecutionAttempt.operation_id.in_(identifiers))
            )
        )


def drain(identifiers):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        publish_one(source_kind="image_set")
        scan_deadlines(source_kind="image_set")
        with get_session_factory()() as session:
            rows = list(session.scalars(select(ExecutionOperation).where(ExecutionOperation.id.in_(identifiers))))
            if all(row.state == "succeeded" for row in rows):
                return
            assert not any(row.state in {"failed", "unknown"} for row in rows), [(r.id, r.state) for r in rows]
        time.sleep(0.05)
    raise AssertionError("Real Redis delivery did not complete in 30 seconds")


def stop(workers):
    for worker in workers:
        worker.stop(timeout=5000)
        worker.broker.close()
    execution_broker.cache_clear()  # A restarted worker process starts with a fresh broker/actor registry.


@contextmanager
def crash_worker(phase):
    """Retain PID/birth evidence and terminate only this child, including the Windows venv launcher."""
    evidence = Path(os.environ["PF_WORKFLOW_EXECUTION_EVIDENCE"])
    marker = evidence / f"s9-worker-{phase}-{uuid4().hex}.json"
    identity = None
    with marker.with_suffix(".log").open("wb") as stream:
        child = subprocess.Popen(
            [sys.executable, "-B", str(Path(__file__).with_name("workflow_crash_worker.py")), str(marker), phase],
            env=os.environ.copy(), stdout=stream, stderr=stream, stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            deadline = time.monotonic() + 30
            while not marker.exists():
                assert child.poll() is None, marker.with_suffix(".log")
                assert time.monotonic() < deadline, marker.with_suffix(".log")
                time.sleep(0.05)
            identity = json.loads(marker.read_text())
            assert identity["creation_time"] == process_identity(identity["pid"])
            assert identity["environment"] == get_settings().execution_environment_id
            reached = marker.with_suffix(f".{('ready' if phase == 'normal' else phase)}.json")
            while not reached.exists():
                assert child.poll() is None, marker.with_suffix(".log")
                assert time.monotonic() < deadline, marker.with_suffix(".log")
                time.sleep(0.05)
            yield identity
        finally:
            if identity is not None:
                stop_owned(identity["pid"], identity["creation_time"])
            elif child.poll() is None:
                child.terminate()
            child.wait(timeout=10)
            if identity is not None:
                # Expire only the terminated child's heartbeat. Run real Redis maintenance deterministically;
                # the production timeout and random maintenance probability need not slow this fault test.
                broker = execution_broker("image_set")
                broker.client.zadd(broker.namespace + ":__heartbeats__", {identity["broker"]: 0})
                chance = broker.maintenance_chance
                broker.maintenance_chance = 1_000_000
                try:
                    from productflow_backend.infrastructure.outbox import delivery_target

                    for kind in ("model_image", "local_store"):
                        broker.do_qsize(delivery_target("image_set", kind)[0])
                finally:
                    broker.maintenance_chance = chance


@pytest.mark.parametrize("phase", ["before_dispatch", "after_dispatch"])
def test_actual_worker_process_crash_duplicate_delivery_and_frozen_inputs(client, phase):
    from test_image_set_workflow_execution import history, operation

    root, _, url, draft = setup(client)
    key = wh(client)
    receipt = submit(client, url, draft, key)
    assert receipt.status_code == 202, receipt.text
    identifier = receipt.json()["operation_id"]
    while publish_one(source_kind="image_set"):
        pass
    with crash_worker(phase) as original:
        # A second tab may edit while execution is stopped at the real worker boundary.
        changed = patch(client, url, draft, reference_asset_id=None, copy="S9 保留后来修改").json()
        assert submit(client, url, draft, key).json() == receipt.json()
        assert len(calls([identifier])) == (phase == "after_dispatch")
    # The worker process is now gone. Expire only this test operation's claim/request, then redeliver.
    with get_session_factory()() as session, session.begin():
        stage = session.scalar(select(ExecutionStage).join(ExecutionAttempt).where(
            ExecutionAttempt.operation_id == identifier, ExecutionStage.kind == "model_text"))
        stage.claim_deadline_at = utcnow() - timedelta(seconds=2)
        for call in session.scalars(select(ModelCall).where(ModelCall.stage_id == stage.id)):
            call.wait_deadline_at = utcnow() - timedelta(seconds=2)
        for event in session.scalars(select(OutboxEvent).where(OutboxEvent.stage_id == stage.id)):
            event.publish_state = "pending"
    scan_deadlines(source_kind="image_set")
    with crash_worker("normal") as restarted:
        assert (original["pid"], original["creation_time"]) != (restarted["pid"], restarted["creation_time"])
        if phase == "before_dispatch":
            drain([identifier])
            assert history(client, url)[0]["operation_id"] == identifier
        else:
            for _ in range(20):
                publish_one(source_kind="image_set")
                scan_deadlines(source_kind="image_set")
                time.sleep(0.1)
            assert operation(client, root, identifier)["state"] == "unknown"
            assert all(row["operation_id"] is None for row in history(client, url))
    assert client.get(url).json() == changed
    assert len(calls([identifier])) == 1
    assert calls([identifier])[0].transport_kind == "stub"


def test_three_slots_image_analysis_and_edit_remain_independent_on_real_queue(client, monkeypatch):
    from test_image_set_reference_generation import confirmed, generate, preflight

    from productflow_backend.infrastructure.image.image_set_provider import ImageSetImageTransport

    root, ctx, first_url, first = setup(client)
    first = confirmed(client, first_url, first)
    payload, _ = preflight(client, ctx, first_url, first)
    image_id = generate(client, first_url, payload).json()["operation_id"]
    second_url, third_url = draft_url(root, ctx, 1), draft_url(root, ctx, 2)
    second = patch(client, second_url, client.get(second_url).json(),
                   reference_asset_id=first["reference_asset_id"]).json()
    entered, release = Event(), Event()
    original_send = ImageSetImageTransport.send

    def blocked_send(transport, permit):
        entered.set()
        assert release.wait(timeout=20), "test did not release mock image transport"
        return original_send(transport, permit)

    monkeypatch.setattr(ImageSetImageTransport, "send", blocked_send)
    while publish_one(source_kind="image_set"):
        pass
    workers = start_workers()
    try:
        assert entered.wait(timeout=15)
        text_id = submit(client, second_url, second).json()["operation_id"]
        third = patch(client, third_url, client.get(third_url).json(),
                      copy="第三槽独立文案", visual_prompt="第三槽独立构图").json()
        changed_second = patch(client, second_url, second, reference_asset_id=None, copy="图解期间换稿").json()
        with get_session_factory()() as session:
            assert session.get(ExecutionOperation, image_id).state == "running"
            assert session.get(ExecutionOperation, text_id).state == "queued"
        assert client.get(third_url).json() == third
        release.set()
        drain([image_id, text_id])
        assert client.get(second_url).json() == changed_second
        assert client.get(third_url).json() == third
        assert sorted(row.modality for row in calls([image_id, text_id])) == ["image", "text"]
    finally:
        release.set()
        stop(workers)


def test_compatible_rollout_old_worker_fence_and_disabled_accepted_delivery(client, monkeypatch):
    from test_image_set_generation import round_detail
    from test_image_set_reference_generation import confirmed, generate, preflight
    from test_image_set_workflow_execution import operation

    from productflow_backend.infrastructure import outbox

    root, ctx, url, draft = setup(client)
    draft = confirmed(client, url, draft)
    payload, _ = preflight(client, ctx, url, draft)
    key = wh(client)
    first = generate(client, url, payload, key)
    assert first.status_code == 202, first.text
    image_id = first.json()["operation_id"]
    other_url = draft_url(root, ctx, 1)
    other = patch(client, other_url, client.get(other_url).json(),
                  reference_asset_id=draft["reference_asset_id"]).json()
    text_id = submit(client, other_url, other).json()["operation_id"]
    legacy = runpy.run_path(str(Path(__file__).with_name("fixtures") / "legacy_image_set_worker_0045.py"))

    def forbidden_database_access():
        raise AssertionError("Legacy worker tried to claim an unsupported workflow message")

    legacy["execute"].__globals__["get_session_factory"] = forbidden_database_access
    observed = []
    broker = execution_broker("image_set")
    original_enqueue = broker.enqueue

    def enqueue(message, **kwargs):
        assert message.args[-1] == "image-set-workflow-v1"
        legacy["execute"](*message.args)  # Exact frozen 0045 worker rejects before any DB access.
        observed.append(message.actor_name)
        return original_enqueue(message, **kwargs)

    monkeypatch.setattr(broker, "enqueue", enqueue)
    monkeypatch.setenv("IMAGE_SET_REFERENCE_WORKFLOW_ENABLED", "false")
    get_settings.cache_clear()
    workers = []
    try:
        assert generate(client, url, payload, key).json() == first.json()
        assert submit(client, other_url, other).status_code == 403
        assert client.get(url).status_code == 200
        workers = start_workers()
        drain([image_id, text_id])
        assert len(calls([image_id, text_id])) == 2
        assert operation(client, root, text_id)["state"] == "succeeded"
        result = round_detail(client, root, first.json()["generation"])["items"][0]
        assert result["current_composite"] is None
        assert client.get(result["composite"]["download_url"]).status_code == 200
        assert set(observed) == {"image_set_execute_stage", "image_set_execute_local"}
        # Existing compatible readers still expose both frozen inputs and history while admission is closed.
        assert client.get(url).json() == draft
        assert client.get(other_url).json() == other
        assert outbox.publish_one(source_kind="image_set") is False
    finally:
        stop(workers)
        monkeypatch.setenv("IMAGE_SET_REFERENCE_WORKFLOW_ENABLED", "true")
        get_settings.cache_clear()


def test_concurrent_slots_real_queue_duplicate_delivery_and_worker_restart(client):
    root, ctx, url, draft = setup(client)
    key = wh(client)
    accepted = parallel(lambda: submit(client, url, draft, key), lambda: submit(client, url, draft, key))
    assert [r.status_code for r in accepted] == [202, 202], [r.text for r in accepted]
    assert accepted[0].json() == accepted[1].json()
    first = accepted[0].json()["operation_id"]
    other_url = draft_url(root, ctx, 1)
    other = patch(
        client, other_url, client.get(other_url).json(), reference_asset_id=draft["reference_asset_id"]
    ).json()
    results = parallel(lambda: submit(client, other_url, other), lambda: submit(client, other_url, other))
    assert sorted(r.status_code for r in results) == [202, 409], [r.text for r in results]
    second = next(r for r in results if r.status_code == 202).json()["operation_id"]
    assert calls([first, second]) == []
    # Publish with consumers stopped, then restart workers. Existing Redis messages remain durable.
    while publish_one(source_kind="image_set"):
        pass
    workers = start_workers()
    try:
        drain([first, second])
    finally:
        stop(workers)
    assert len(calls([first, second])) == 2
    with get_session_factory()() as session, session.begin():
        events = session.scalars(
            select(OutboxEvent)
            .join(ExecutionStage)
            .join(ExecutionAttempt)
            .where(ExecutionAttempt.operation_id.in_([first, second]))
        )
        for event in events:
            event.publish_state = "pending"  # Inject duplicate delivery only; no operation reset.
    third_url = draft_url(root, ctx, 2)
    third_draft = patch(
        client, third_url, client.get(third_url).json(), reference_asset_id=draft["reference_asset_id"]
    ).json()
    third = submit(client, third_url, third_draft).json()["operation_id"]
    # Reproduce a pre-dispatch worker crash: expired claim has no ModelCall and may be redelivered safely.
    with get_session_factory()() as session, session.begin():
        stage = session.scalar(
            select(ExecutionStage).join(ExecutionAttempt).where(ExecutionAttempt.operation_id == third)
        )
        stage.state, stage.claim_epoch = "claimed", 1
        stage.claim_token, stage.claim_deadline_at = "synthetic-crashed-worker", utcnow() - timedelta(seconds=2)
    scan_deadlines(source_kind="image_set")
    workers = start_workers()
    try:
        drain([first, second, third])
    finally:
        stop(workers)
    rows = calls([first, second, third])
    assert len(rows) == 3 and all(row.transport_kind == "stub" and row.modality == "text" for row in rows)
    data = client.get(f"/api/image-sets/{root['id']}/workflow-contexts/{ctx['id']}/status").json()
    assert [slot["preparation"]["state"] for slot in data["items"][:3]] == ["succeeded"] * 3
    assert client.get(f"/api/image-sets/{root['id']}/status").json()["operation"] is None


def test_rewrite_and_review_persist_through_pg_guards_and_real_redis(client):
    root, ctx, url, draft = setup(client)
    with get_session_factory()() as session, session.begin():
        composite_id, revision_id = native_history(session, ctx["id"], draft["id"])
    draft = client.get(url).json()
    responses = parallel(lambda: rewrite(client, root, draft, revision_id), lambda: review(client, root, composite_id))
    assert [r.status_code for r in responses] == [202, 202], [r.text for r in responses]
    identifiers = [r.json()["operation_id"] for r in responses]
    workers = start_workers()
    try:
        drain(identifiers)
    finally:
        stop(workers)
    assert len(calls(identifiers)) == 2
    prompt = client.get(url.removesuffix("/draft") + "/prompt-versions").json()[0]
    report = client.get(f"/api/image-sets/{root['id']}/composites/{composite_id}/reviews").json()[0]
    assert prompt["source"] == "prompt_rewrite" and prompt["revision_draft_id"] == revision_id
    assert report["document"]["composite_id"] == composite_id and report["operation_id"] in identifiers
    assert client.get(url).json() == draft


def test_candidate_selection_confirmation_races_and_receipts_use_pg_constraints(client):
    from test_image_set_reference_plans import plan_action
    from test_image_set_workflow_execution import history

    root, ctx, url, draft = setup(client)
    other_url = draft_url(root, ctx, 1)
    other = patch(
        client, other_url, client.get(other_url).json(), reference_asset_id=draft["reference_asset_id"]
    ).json()
    identifiers = [submit(client, path, row).json()["operation_id"] for path, row in ((url, draft), (other_url, other))]
    workers = start_workers()
    try:
        drain(identifiers)
    finally:
        stop(workers)
    candidate = history(client, url)[0]
    attempts = parallel(lambda: plan_action(client, url, draft, candidate["id"]),
                        lambda: plan_action(client, url, draft, candidate["id"]))
    assert sorted(r.status_code for r in attempts) == [200, 409], [r.text for r in attempts]
    saved = next(r.json() for r in attempts if r.status_code == 200)
    # Selection/confirmation does not add calls or change the original model candidate.
    second = history(client, other_url)[0]
    selected_other = plan_action(client, other_url, other, second["id"])
    assert selected_other.status_code == 200, selected_other.text
    selected_other = selected_other.json()
    confirmed = parallel(
        lambda: plan_action(client, url, saved, saved["selected_prompt_version_id"], "plan-confirmations"),
        lambda: plan_action(client, other_url, selected_other,
                            selected_other["selected_prompt_version_id"], "plan-confirmations"),
    )
    assert [r.status_code for r in confirmed] == [200, 200], [r.text for r in confirmed]
    assert all(r.json()["confirmed_prompt_version_id"] for r in confirmed)
    assert len(calls(identifiers)) == 2
    assert history(client, url)[-1]["input_sha256"] == candidate["input_sha256"]
    # A concurrent edit either precedes confirmation or invalidates it; never leave stale confirmation.
    edit = patch(client, url, confirmed[0].json(), visual_prompt="商品居中展示，柔和侧光。")
    assert edit.status_code == 200, edit.text
    changed = edit.json()
    races = parallel(
        lambda: plan_action(client, url, changed, changed["selected_prompt_version_id"], "plan-confirmations"),
        lambda: patch(client, url, changed, copy="新稿"),
    )
    assert sorted(r.status_code for r in races) == [200, 409], [r.text for r in races]
    current = client.get(url).json()
    if current["copy"] == "新稿":
        assert current["confirmed_prompt_version_id"] is None
    else:
        assert current["confirmed_prompt_version_id"] == changed["selected_prompt_version_id"]


def test_reference_image_first_round_race_and_same_slot_cas_through_real_queue(client):
    from test_image_set_reference_generation import confirmed, generate, preflight

    from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGeneration

    root, ctx, url, draft = setup(client)
    first = confirmed(client, url, draft)
    other_url = draft_url(root, ctx, 1)
    other = patch(client, other_url, client.get(other_url).json(),
                  reference_asset_id=draft["reference_asset_id"]).json()
    second = confirmed(client, other_url, other)
    first_payload, _ = preflight(client, ctx, url, first)
    second_payload, _ = preflight(client, ctx, other_url, second)
    # Both clients preflight before a round exists. Their short locked transactions share one round.
    results = parallel(
        lambda: generate(client, url, first_payload), lambda: generate(client, other_url, second_payload),
    )
    assert [r.status_code for r in results] == [202, 202], [r.text for r in results]
    receipts = [r.json() for r in results]
    assert receipts[0]["generation"]["id"] == receipts[1]["generation"]["id"]
    with get_session_factory()() as session:
        rounds = list(session.scalars(select(ImageSetGeneration).where(ImageSetGeneration.context_id == ctx["id"])))
        assert len(rounds) == 1
    third_url = draft_url(root, ctx, 2)
    third = patch(
        client, third_url, client.get(third_url).json(), reference_asset_id=draft["reference_asset_id"],
    ).json()
    third = confirmed(client, third_url, third)
    payload, _ = preflight(client, ctx, third_url, third)
    attempts = parallel(lambda: generate(client, third_url, payload), lambda: generate(client, third_url, payload))
    assert sorted(r.status_code for r in attempts) == [202, 409], [r.text for r in attempts]
    receipts.append(next(r.json() for r in attempts if r.status_code == 202))
    identifiers = [r["operation_id"] for r in receipts]
    assert not calls(identifiers)
    while publish_one(source_kind="image_set"):
        pass
    workers = start_workers()
    try:
        drain(identifiers)
    finally:
        stop(workers)
    assert len(calls(identifiers)) == 3
    for receipt in receipts:
        response = client.get(f"/api/image-sets/{root['id']}/generations/{receipt['generation']['id']}")
        assert response.status_code == 200, response.text
        position = next(p for p in response.json()["items"] if p["id"] == receipt["generation_item_id"])
        assert position["composite"]["render_mode"] == "native" and position["current_composite"] is None
        assert client.get(position["composite"]["download_url"]).status_code == 200
    # Repeated outbox deliveries do not add image calls or versions.
    with get_session_factory()() as session, session.begin():
        for event in session.scalars(select(OutboxEvent).join(ExecutionStage).join(ExecutionAttempt).where(
            ExecutionAttempt.operation_id.in_(identifiers),
        )):
            event.publish_state = "pending"
    workers = start_workers()
    try:
        while publish_one(source_kind="image_set"):
            pass
        for worker in workers:
            for queue in worker.consumer_whitelist:
                worker.broker.join(queue, timeout=10000)
    finally:
        stop(workers)
    assert len(calls(identifiers)) == 3


def test_new_context_risk_confirmation_serializes_and_replays_through_real_queue(client):
    from reference_recovery_fixtures import new_context_risk
    from test_image_set_reference_generation import execution_ids, generate, preflight

    fixture = new_context_risk(client)
    before = execution_ids()
    payload, preview = preflight(client, fixture["context_detail"], fixture["draft_path"], fixture["draft"])
    assert preview["has_uncertain_request"] is True
    assert generate(client, fixture["draft_path"], payload).status_code == 409
    assert execution_ids() == before
    request = {**payload, "acknowledge_possible_duplicate_charge": True}
    keys = [wh(client), wh(client)]
    responses = parallel(*(lambda key=key: generate(client, fixture["draft_path"], request, key) for key in keys))
    assert sorted(r.status_code for r in responses) == [202, 409], [r.text for r in responses]
    index = next(i for i, response in enumerate(responses) if response.status_code == 202)
    receipt = responses[index].json()
    admitted = execution_ids()
    assert generate(client, fixture["draft_path"], request, keys[index]).json() == receipt
    assert execution_ids() == admitted
    workers = start_workers()
    try:
        drain([receipt["operation_id"]])
    finally:
        stop(workers)
    assert len(calls([fixture["old_operation"], receipt["operation_id"]])) == 2
    with get_session_factory()() as session:
        accepted = session.get(ExecutionOperation, receipt["operation_id"])
        assert accepted.authorization_snapshot_json["image_set_acknowledged_unknowns"] == [fixture["old_operation"]]
        assert "has_uncertain_request" not in accepted.input_snapshot_json


def test_revision_candidates_parent_selection_and_cancelled_continuation_through_real_queue(client):
    from test_image_set_generation import round_detail
    from test_image_set_image_revisions import confirm, revision
    from test_image_set_reference_generation import confirmed, generate, preflight
    from test_image_set_reference_revisions import save_revision
    from test_image_set_results import choose, feedback

    root, ctx, url, slot = setup(client)
    slot = confirmed(client, url, slot)
    payload, _ = preflight(client, ctx, url, slot)
    first = generate(client, url, payload).json()
    ids = [first['operation_id']]
    workers = start_workers()
    try:
        drain(ids)
        generation = round_detail(client, root, first['generation'])
        source = generation['items'][0]['composite']
        prefix, draft = revision(client, root, source)
        draft = save_revision(client, prefix, draft)
        response = client.post(prefix+'/prompt-rewrites', headers=wh(client), json={
            'expected_draft_id': slot['id'], 'expected_draft_version': slot['row_version'],
            'expected_revision_version': draft['row_version'],
        })
        assert response.status_code == 202, response.text
        ids.append(response.json()['operation_id'])
        drain(ids)
        candidate = client.get(prefix+'/prompt-versions').json()[0]
        assert candidate['applicable']
        request = {'expected_draft_version': draft['row_version'], 'prompt_version_id': candidate['id']}
        responses = parallel(*(lambda: client.post(prefix+'/prompt-selection', headers=wh(client), json=request)
                               for _ in range(2)))
        assert sorted(r.status_code for r in responses) == [200, 409], [r.text for r in responses]
        draft = next(r.json() for r in responses if r.status_code == 200)
        # Preflight followed by a manual edit must clear both SQL and JSON preflight values.
        response = client.post(prefix+'/preflight', headers=wh(client),
                               json={'expected_draft_version': draft['row_version']})
        assert response.status_code == 200, response.text
        draft = save_revision(client, prefix, response.json(), prompt='只调整光照，保持商品结构与文案')
        response = client.post(prefix+'/preflight', headers=wh(client),
                               json={'expected_draft_version': draft['row_version']})
        assert response.status_code == 200, response.text
        receipt = confirm(client, prefix, response.json())
        assert receipt.status_code == 202, receipt.text
        ids.append(receipt.json()['operation_id'])
        drain(ids)
        generation = round_detail(client, root, generation)
        v2 = generation['items'][0]['composite']
        assert v2['parent_composite_id'] == source['id']
        from sqlalchemy.exc import IntegrityError

        from productflow_backend.infrastructure.db.image_set_result_models import ImageSetImageRevisionDraft

        with get_session_factory()() as session:
            with (pytest.raises(IntegrityError, match='image_set_(workflow_revision_stale|revision_draft_immutable)'),
                  session.begin_nested()):
                stored = session.get(ImageSetImageRevisionDraft, draft['id'])
                stored.source_composite_id = v2['id']
                stored.row_version += 1
                session.flush()
            session.rollback()

        assert feedback(client, root, v2, 'adopted').status_code == 200
        assert choose(client, root, generation, generation['items'][0], v2['id']).status_code == 200
        generation = round_detail(client, root, generation)
        cancelled = client.post(f"/api/image-sets/{root['id']}/generations/{generation['id']}/cancel",
                                headers=wh(client), json={'expected_generation_version': generation['row_version']})
        assert cancelled.status_code == 200, cancelled.text
        assert patch(client, url, slot, copy='后来的方案草稿').status_code == 200
        prefix, draft = revision(client, root, source)
        key = wh(client)
        receipts = parallel(lambda: confirm(client, prefix, draft, headers=key),
                            lambda: confirm(client, prefix, draft, headers=key))
        assert [r.status_code for r in receipts] == [202, 202], [r.text for r in receipts]
        assert receipts[0].json() == receipts[1].json()
        receipt = receipts[0].json()
        ids.append(receipt['operation_id'])
        drain(ids)
        result = client.get(f"/api/image-sets/{root['id']}/generations/{receipt['generation_id']}").json()
        assert result['kind'] == 'single_revision' and result['context_id'] == ctx['id']
        assert result['items'][0]['composite']['parent_composite_id'] == source['id']
        assert round_detail(client, root, generation)['items'][0]['current_composite']['id'] == v2['id']
        assert len(calls(ids)) == 4
    finally:
        stop(workers)


def test_review_competing_admission_and_immutable_reports_through_real_queue(client):
    from test_image_set_workflow_failures import sources

    root, _, _, _, composite, _ = sources(client)
    path = f"/api/image-sets/{root['id']}/composites/{composite}"
    keys = [wh(client), wh(client)]
    responses = parallel(*(lambda key=key: client.post(path + '/reviews', headers=key, json={}) for key in keys))
    assert sorted(r.status_code for r in responses) == [202, 409], [r.text for r in responses]
    index = next(i for i, response in enumerate(responses) if response.status_code == 202)
    receipt = responses[index].json()
    assert client.post(path + '/reviews', headers=keys[index], json={}).json() == receipt
    ids = [receipt['operation_id']]
    workers = start_workers()
    try:
        drain(ids)
        first = client.get(path + '/reviews').json()[0]
        assert first['rules_version'] == 'slot_text_result_review_v2'
        assert first['document']['file_facts']['sha256'] == first['composite_sha256']
        assert len(first['document']['items']) == 6
        again = client.post(path + '/reviews', headers=wh(client), json={})
        assert again.status_code == 202, again.text
        ids.append(again.json()['operation_id'])
        drain(ids)
        reports = client.get(path + '/reviews').json()
        assert len(reports) == 2 and reports[1] == first
        assert len(calls(ids)) == 2
        assert all(call.modality == 'text' for call in calls(ids))
    finally:
        stop(workers)


def test_cancelled_queued_first_image_retries_once_on_existing_position(client):
    from test_image_set_generation_recovery import act
    from test_image_set_reference_generation import confirmed, generate, preflight

    root, ctx, url, draft = setup(client)
    payload, _ = preflight(client, ctx, url, confirmed(client, url, draft))
    first = generate(client, url, payload).json()
    generation = first["generation"]
    old = first["operation_id"]
    cancelled = act(client, root, generation, 0, "cancel").json()["items"][0]["operation"]
    path = f"/api/image-sets/{root['id']}/generations/{generation['id']}/operations/{old}/retry"

    def retry():
        return client.post(path, headers=wh(client), json={"expected_operation_version": cancelled["row_version"]})

    results = parallel(retry, retry)
    assert sorted(r.status_code for r in results) == [200, 409], [r.text for r in results]
    position = next(r.json()["items"][0] for r in results if r.status_code == 200)
    assert position["id"] == first["generation_item_id"]
    current = position["operation"]["id"]
    workers = start_workers()
    try:
        drain([current])
    finally:
        stop(workers)
    assert not calls([old]) and len(calls([current])) == 1
