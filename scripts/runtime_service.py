"""Backend child entry: the parent supplies a complete environment, never a dotenv."""
from __future__ import annotations

import json
import os
import signal
import threading
import time
from pathlib import Path


def main() -> None:
    from productflow_backend.config import get_settings
    from productflow_backend.infrastructure.logging import configure_logging
    from productflow_backend.infrastructure.managed_runtime import contract

    get_settings()
    identity = contract()
    if identity is None:
        raise RuntimeError("Explicit runtime contract required")
    configure_logging(get_settings())
    role, stopped = identity["role"], threading.Event()
    stop_path = Path(os.environ["PF_RUNTIME_STOP"])
    ready_path = Path(identity["run_root"]) / f"{role}.ready.json"
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if getattr(signal, name, None) is not None:
            signal.signal(getattr(signal, name), lambda *_: stopped.set())
    if role == "api":
        import uvicorn
        server = uvicorn.Server(uvicorn.Config("productflow_backend.main:app", host="127.0.0.1",
                                               port=identity["ports"]["api"], log_level="info"))

        def monitor() -> None:
            while not stopped.wait(0.2):
                if stop_path.exists():
                    server.should_exit = True
                    return
            server.should_exit = True

        threading.Thread(target=monitor, daemon=True).start()
        server.run()
        stopped.set()
    elif role == "worker":
        import dramatiq

        import productflow_backend.workers  # noqa: F401
        from productflow_backend.infrastructure.queue import get_broker
        broker = get_broker()
        broker.emit_after("process_boot")
        worker = dramatiq.Worker(broker, worker_threads=4)
        worker.start()
        ready_path.write_text(json.dumps({"pid": os.getpid(), "environment": identity["id"]}), encoding="utf-8")
        try:
            while not stopped.wait(0.2) and not stop_path.exists():
                pass
        finally:
            worker.stop(timeout=600_000)
            broker.close()
    else:
        import dramatiq

        from productflow_backend import image_set_worker
        from productflow_backend.application.execution.recovery import scan_deadlines
        from productflow_backend.infrastructure.outbox import execution_broker, publish_one
        workers = []
        if role == "image-worker":
            if start_workers := getattr(image_set_worker, "start_workers", None):
                workers = start_workers()
            else:
                # Older registered snapshots still expose their single delivery queue.
                broker = execution_broker("image_set")
                dramatiq.actor(broker=broker, actor_name="image_set_execute_stage",
                               queue_name=get_settings().execution_queue_name + ".image_sets",
                               max_retries=0)(image_set_worker.execute)
                worker = dramatiq.Worker(broker, worker_threads=1)
                worker.start()
                workers = [worker]
        ready_path.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
        try:
            while not stopped.is_set() and not stop_path.exists():
                if role == "publisher":
                    publish_one(source_kind="image_set")
                elif role == "scanner":
                    scan_deadlines(source_kind="image_set")
                time.sleep(0.2)
        finally:
            for worker in workers:
                worker.stop(timeout=600_000)


if __name__ == "__main__":
    main()
