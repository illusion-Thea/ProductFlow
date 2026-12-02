from __future__ import annotations

import io
import json
from datetime import timedelta

import pytest
from PIL import Image
from sqlalchemy import select
from test_composition_rendering import render_input as render_input
from test_image_set_analysis import client as client
from test_image_set_analysis import count_calls, run_local, stages
from test_image_set_generation import finish_image, round_detail, start
from test_image_set_generation import generation_ready as generation_ready
from test_image_set_planning import current
from test_image_sets import headers

from productflow_backend.application.composition.execution import execute_compose
from productflow_backend.application.execution.dispatch import execute_stage
from productflow_backend.application.execution.ports import TransportResult
from productflow_backend.application.execution.recovery import scan_deadlines
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionOperation,
    ModelCall,
)
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.storage import LocalStorage


def act(client, root, generation, index, action, **extra):
    operation = round_detail(client, root, generation)["items"][index]["operation"]
    path = f"/api/image-sets/{root['id']}/generations/{generation['id']}/operations/{operation['id']}/{action}"
    return client.post(path,
                       headers=headers(), json={"expected_operation_version": operation["row_version"], **extra})


def result():
    output = io.BytesIO()
    Image.new("RGB", (80, 80), (90, 110, 150)).save(output, format="PNG")
    return TransportResult("synthetic-request", output.getvalue(), "image/png")


def test_unknown_keeps_one_request_until_explicit_retry_and_other_position_finishes(client, generation_ready):
    root = generation_ready
    generation = start(client, root).json()
    operation_id = generation["items"][0]["operation"]["id"]

    class Lost:
        calls = 0

        def send(self, permit):
            self.calls += 1
            raise TimeoutError("synthetic lost response")

    lost = Lost()
    finish_image(generation["items"][1]["operation"]["id"])
    finish_image(operation_id, lost)
    scan_deadlines(utcnow() + timedelta(hours=1), source_kind="image_set")
    finish_image(operation_id, lost)
    assert lost.calls == 1 and count_calls() == 2
    assert round_detail(client, root, generation)["items"][1]["composite"]
    assert start(client, current(client, root)).status_code == 409
    assert act(client, root, generation, 0, "retry").status_code == 409
    assert act(client, root, generation, 0, "close-wait").status_code == 200
    assert act(client, root, generation, 0, "retry").status_code == 409
    response = act(client, root, generation, 0, "retry", acknowledge_possible_duplicate_charge=True)
    assert response.status_code == 200, response.text
    retry_id = response.json()["items"][0]["operation"]["id"]
    assert retry_id != operation_id
    finish_image(retry_id)
    assert count_calls() == 3
    with get_session_factory()() as session:
        old = session.scalar(select(ExecutionAttempt).where(ExecutionAttempt.operation_id == operation_id))
        new = session.scalar(select(ExecutionAttempt).where(ExecutionAttempt.operation_id == retry_id))
        assert old.initial_outcome == "unknown" and new.previous_attempt_id == old.id


def test_cancel_after_dispatch_retains_late_base_without_composition_or_draft_change(client, generation_ready):
    root = generation_ready
    generation = start(client, root).json()

    class Cancel:
        def send(self, permit):
            response = client.post(f"/api/image-sets/{root['id']}/generations/{generation['id']}/cancel",
                                   headers=headers(), json={"expected_generation_version": generation["row_version"]})
            assert response.status_code == 200
            return result()

    finish_image(generation["items"][0]["operation"]["id"], Cancel())
    finish_image(generation["items"][1]["operation"]["id"])
    detail = round_detail(client, root, generation)
    assert detail["state"] == "cancelled" and all(item["composite"] is None for item in detail["items"])
    assert count_calls() == 1 and not stages(detail["items"][0]["operation"]["id"], "local_compose")
    with get_session_factory()() as session:
        artifacts = session.scalars(select(ExecutionArtifact)).all()
        assert len(artifacts) == 1 and artifacts[0].is_late and artifacts[0].asset_kind == "base_image"
    assert current(client, root)["draft"] == root["draft"]


@pytest.mark.parametrize("end_before_retry", [False, True])
def test_local_render_failure_resumes_without_second_model_call(
    client, generation_ready, monkeypatch, end_before_retry,
):
    root = generation_ready
    generation = start(client, root).json()
    operation_id = generation["items"][0]["operation"]["id"]
    import productflow_backend.infrastructure.poster.overlay as execution

    original = execution.compose_overlay

    def fail(*args):
        raise OSError("synthetic temporary local failure")

    monkeypatch.setattr(execution, "compose_overlay", fail)
    finish_image(operation_id)
    scan_deadlines(utcnow() + timedelta(hours=1), source_kind="image_set")
    assert round_detail(client, root, generation)["items"][0]["operation"]["state"] == "awaiting_local_decision"
    monkeypatch.setattr(execution, "compose_overlay", original)
    if end_before_retry:
        assert act(client, root, generation, 0, "end-local").status_code == 200
    response = act(client, root, generation, 0, "retry" if end_before_retry else "resume-local")
    assert response.status_code == 200, response.text
    next_id = response.json()["items"][0]["operation"]["id"]
    if end_before_retry:
        assert next_id != operation_id
        with get_session_factory()() as session:
            previous = session.get(ExecutionOperation, operation_id)
            following = session.get(ExecutionOperation, next_id)
            assert following.kind == "local_composition"
            assert following.input_snapshot_json["provider"] == previous.input_snapshot_json["provider"]
    else:
        assert next_id == operation_id
    operation_id = next_id
    for stage in stages(operation_id, "local_compose"):
        execute_compose(stage.id, stage.schedule_generation)
    run_local(operation_id)
    assert round_detail(client, root, generation)["items"][0]["composite"]
    assert count_calls() == 1


def test_received_rejection_keeps_request_id_failed_ledger_and_no_composite(client, generation_ready):
    root = generation_ready
    generation = start(client, root).json()

    class Rejected:
        def send(self, permit):
            return TransportResult("definite-rejection", json.dumps({"http_status": 429, "status": "failed"}).encode(),
                                   "application/json")

    finish_image(generation["items"][0]["operation"]["id"], Rejected())
    item = round_detail(client, root, generation)["items"][0]
    assert item["operation"]["state"] == "failed" and item["composite"] is None
    assert "额度" in item["operation"]["error"]
    with get_session_factory()() as session:
        call = session.scalar(select(ModelCall))
        assert call.outcome == "failed" and call.provider_request_id == "definite-rejection"


def test_missing_original_before_dispatch_never_reserves_a_call(client, generation_ready):
    root = generation_ready
    generation = start(client, root).json()
    with get_session_factory()() as session:
        operation = session.get(ExecutionOperation, generation["items"][0]["operation"]["id"])
        original = operation.input_snapshot_json["assets"][0]
    LocalStorage().resolve(original["normalized_path"]).unlink()
    stage = stages(generation["items"][0]["operation"]["id"], "model_image")[0]
    settings = get_settings()
    execute_stage(stage.id, stage.schedule_generation, settings.execution_environment_id, settings.execution_release_id)
    assert count_calls() == 0
    assert round_detail(client, root, generation)["items"][0]["operation"]["state"] == "dispatch_blocked"
