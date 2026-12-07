"""Run product-workflow actors for a local standalone real-model test run.

The run directory supplies the machine-specific ``manage.py`` and secrets.  The
worker implementation stays in the repository so a new machine can reproduce
the same startup behavior without versioning runtime state.
"""
from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path
import signal
import sys
import threading
from urllib.parse import urlsplit


logger = logging.getLogger(__name__)


def _run_root_from_args() -> Path:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        default=os.environ.get("PF_REAL_MODEL_TEST_ROOT"),
        help="standalone test run directory containing manage.py and manifest.json",
    )
    args = parser.parse_args()
    if not args.root:
        parser.error("--root or PF_REAL_MODEL_TEST_ROOT is required")
    root = Path(args.root).expanduser().resolve()
    if not (root / "manage.py").is_file():
        parser.error(f"standalone test run does not contain manage.py: {root}")
    return root


def main() -> None:
    run_root = _run_root_from_args()
    sys.path.insert(0, str(run_root))

    import manage

    environment = manage.environment()
    os.environ.clear()
    os.environ.update(environment)

    import dramatiq

    import productflow_backend.workers  # noqa: F401 -- registers the actors
    from productflow_backend.config import get_settings
    from productflow_backend.infrastructure.logging import cleanup_old_logs
    from productflow_backend.infrastructure.managed_runtime import queue_namespace
    from productflow_backend.infrastructure.queue import (
        get_broker,
        recover_unfinished_image_session_generation_tasks,
        recover_unfinished_workflow_runs,
    )

    cleanup_old_logs()
    broker = get_broker()
    broker.emit_after("process_boot")
    workflow_recovery = recover_unfinished_workflow_runs(reset_stale_running=True)
    image_session_recovery = recover_unfinished_image_session_generation_tasks(reset_stale_running=True)

    settings = get_settings()
    redis_url = urlsplit(settings.redis_url)
    logger.info(
        "workflow_worker broker ready: redis=%s:%s namespace=%s queue=%s threads=%s",
        redis_url.hostname,
        redis_url.port,
        queue_namespace(),
        settings.execution_queue_name,
        4,
    )
    logger.info(
        "workflow_worker recovery complete: workflows=%s image_sessions=%s",
        workflow_recovery,
        image_session_recovery,
    )

    stopped = threading.Event()
    for signal_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        signal_value = getattr(signal, signal_name, None)
        if signal_value is not None:
            signal.signal(signal_value, lambda *_: stopped.set())

    worker = dramatiq.Worker(broker, worker_threads=4)
    worker.start()
    logger.info("workflow_worker started consuming product workflow and image session actors")
    try:
        while not stopped.wait(0.2):
            pass
    finally:
        logger.info("workflow_worker stopping")
        worker.stop(timeout=600_000)
        broker.close()
        logger.info("workflow_worker stopped")


if __name__ == "__main__":
    main()
