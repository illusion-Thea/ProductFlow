"""Process-only fault injection for the registered, zero-quota workflow verification."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from productflow_backend.config import get_settings
from productflow_backend.infrastructure.outbox import execution_broker
from productflow_backend.infrastructure.verification_process import process_identity


def main():
    contract = json.loads(Path(os.environ["PF_RUNTIME_CONTRACT"]).read_text())
    settings = get_settings()
    assert contract["mock_only"] and contract["role"] == "check"
    assert settings.execution_stub_only and settings.image_set_real_request_limit == 0
    assert settings.execution_environment_id == contract["id"]
    marker, phase = Path(sys.argv[1]), sys.argv[2]
    evidence = Path(os.environ["PF_WORKFLOW_EXECUTION_EVIDENCE"]).resolve()
    assert marker.resolve().is_relative_to(evidence)

    def mark(state):
        destination = marker if state == "starting" else marker.with_suffix(f".{state}.json")
        temporary = destination.with_suffix(".tmp")
        temporary.write_text(json.dumps({"pid": os.getpid(), "creation_time": process_identity(os.getpid()),
                                        "environment": contract["id"], "state": state,
                                        "broker": execution_broker("image_set").broker_id}), encoding="utf-8")
        temporary.replace(destination)

    def hold():
        mark(phase)
        while True:
            time.sleep(0.1)

    if phase == "before_dispatch":
        from productflow_backend.application.execution import dispatch

        dispatch.authorize_dispatch = lambda *_args, **_kwargs: hold()
    elif phase == "after_dispatch":
        from productflow_backend.infrastructure.text.image_set_workflow import ImageSetWorkflowTransport

        ImageSetWorkflowTransport.send = lambda *_args, **_kwargs: hold()
    else:
        assert phase == "normal"
    from productflow_backend.image_set_worker import start_workers

    mark("starting")
    workers = start_workers()
    if phase == "normal":
        mark("ready")
    try:
        while True:
            time.sleep(0.1)
    finally:
        for worker in workers:
            worker.stop(timeout=5000)


if __name__ == "__main__":
    main()
