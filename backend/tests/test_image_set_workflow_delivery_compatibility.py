from __future__ import annotations

import pytest
from test_image_set_analysis import count_calls, run_local
from test_image_set_generation import round_detail
from test_image_set_image_revisions import confirm, revision
from test_image_set_reference_generation import confirmed, generate, preflight
from test_image_set_workflow_execution import client as client
from test_image_set_workflow_execution import execution_client as execution_client
from test_image_set_workflow_execution import setup

from productflow_backend.image_set_worker import execute
from productflow_backend.infrastructure import outbox


@pytest.mark.parametrize("protocol", ["image-set-workflow-v1", "image-sets-v1"])
def test_reference_image_and_revision_deliver_with_new_or_already_queued_protocol(client, monkeypatch, protocol):
    root, context, url, draft = setup(client)
    draft = confirmed(client, url, draft)
    payload, _ = preflight(client, context, url, draft)
    receipt = generate(client, url, payload).json()
    messages = []

    class Broker:
        def enqueue(self, message):
            messages.append(message)

    monkeypatch.setattr(outbox, "execution_broker", lambda *_args: Broker())

    def deliver(identifier):
        assert outbox.publish_one(source_kind="image_set")
        message = messages.pop()
        assert message.args[-1] == "image-set-workflow-v1"
        execute(*message.args[:-1], protocol)
        execute(*message.args[:-1], protocol)
        # Local stages must have the same new protocol, and still accept S6-S9 queued messages.
        assert outbox.publish_one(source_kind="image_set")
        local = messages.pop()
        assert local.args[-1] == "image-set-workflow-v1" and local.actor_name == "image_set_execute_local"
        execute(*local.args[:-1], protocol)
        run_local(identifier)

    deliver(receipt["operation_id"])
    generation = round_detail(client, root, receipt["generation"])
    source = generation["items"][0]["composite"]
    assert source["render_mode"] == "native"
    prefix, draft = revision(client, root, source)
    revised = confirm(client, prefix, draft)
    assert revised.status_code == 202, revised.text
    deliver(revised.json()["operation_id"])
    result = round_detail(client, root, generation)["items"][0]
    assert result["composite"]["parent_composite_id"] == source["id"]
    assert result["current_composite"] is None
    assert count_calls() == 2
