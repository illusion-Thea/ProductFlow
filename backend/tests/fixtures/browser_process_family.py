"""Real subprocess fixture: parent/child/grandchild deliberately ignore abort."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from productflow_backend.infrastructure.verification_process import process_identity

root, role, mode = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
root.mkdir(exist_ok=True)


def record(name: str, pid: int) -> None:
    path = root / f"{name}.json"
    temporary = path.with_suffix(".part")
    temporary.write_text(json.dumps({"pid": pid, "creation_time": process_identity(pid)}), encoding="utf-8")
    temporary.replace(path)


record(role, os.getpid())
if role in {"root", "child"}:
    next_role = "child" if role == "root" else "grandchild"
    child = subprocess.Popen(
        [sys.executable, "-B", __file__, str(root), next_role, mode],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    record(next_role + "-launcher", child.pid)
if role == "root":
    deadline = time.monotonic() + 20
    while not (root / "grandchild.json").exists():
        if time.monotonic() >= deadline:
            raise RuntimeError("family fixture did not become ready")
        time.sleep(0.01)
    (root / "ready").write_text("ready", encoding="utf-8")
    if mode != "timeout":
        raise SystemExit(0 if mode == "normal" else 7)
time.sleep(60)  # A bounded safety net; the supervisor must clean up long before this.
