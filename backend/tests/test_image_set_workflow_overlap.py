from __future__ import annotations

from sqlalchemy import select
from test_image_set_analysis import count_calls, run_local, run_model
from test_image_set_generation import finish_image, start
from test_image_set_native import native_ready as native_ready
from test_image_set_workflow_execution import client as client
from test_image_set_workflow_execution import execution_client as execution_client
from test_image_set_workflow_execution import submit
from test_image_set_workflow_persistence import context, draft_url, patch, ref

from productflow_backend.infrastructure.db.execution_models import ModelCall
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.image.image_set_provider import ImageSetImageTransport


def test_generation_and_other_slot_analysis_accept_independently(client, native_ready):
    root = native_ready
    ctx = context(client, root)
    url = draft_url(root, ctx, 1)
    reference = ref(client, root).json()
    draft = patch(client, url, client.get(url).json(), reference_asset_id=reference["id"]).json()
    text_id = submit(client, url, draft).json()["operation_id"]
    response = start(client, root)
    assert response.status_code == 202, response.text
    generation = response.json()
    baseline = count_calls()

    class WhileImageRunning:
        def send(self, permit):
            # A claimed image has already reserved actual capacity. Text remains queued, then runs normally.
            run_model(text_id)
            return ImageSetImageTransport(permit.snapshot).send(permit)

    finish_image(generation["items"][0]["operation"]["id"], WhileImageRunning())
    run_model(text_id)
    run_local(text_id)
    assert count_calls() == baseline + 2
    with get_session_factory()() as session:
        assert sorted(session.scalars(select(ModelCall.modality))) == ["image", "text", "text"]
    status = client.get(f"/api/image-sets/{root['id']}/workflow-contexts/{ctx['id']}/status").json()
    assert status["items"][1]["preparation"]["state"] == "succeeded"
