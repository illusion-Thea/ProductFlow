"""Retained workflow migration or persistence checks in a registered mock task database."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from runtime_env.configuration import child_environment
from runtime_env.resources import ensure_redis_worker_acl, python_for, redis_client, verify_database
from runtime_env.services import Child, status
from runtime_env.state import Registry, lock


def main() -> None:
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--mode", choices=("schema", "revision-schema", "persistence", "execution"), default="schema")
    args = parser.parse_args()
    registry = Registry(args.state_root)
    value = registry.load(args.name)
    code = registry.code(value)
    if value["kind"] != "task" or code != Path(__file__).resolve().parents[1]:
        raise RuntimeError("Use this checkout's registered isolated task environment")
    with lock(Path(value["root"]) / "operation.lock"), lock(Path(value["root"]) / "service.lock"):
        if status(registry, value)["state"] != "stopped":
            raise RuntimeError("Schema checks require stopped task services")
        run_check(registry, value, code, args.mode)


def run_check(registry: Registry, value: dict, code: Path, mode: str) -> None:
    head = verify_database(registry, value)
    if head not in {None, "20261204_0045", "20261210_0046", "20261211_0047"}:
        raise RuntimeError("Unexpected schema; no migration performed")
    if mode not in {"schema", "revision-schema"} and head != "20261211_0047":
        raise RuntimeError("Persistence checks require the migrated 0047 schema")
    run = Path(value["root"]) / f"workflow-{mode}-evidence"
    run.mkdir(parents=True, exist_ok=True)
    env = child_environment(registry, value, "migrate" if mode in {"schema", "revision-schema"} else "check", run)
    env[f"PF_WORKFLOW_{mode.upper().replace("-", "_")}_EVIDENCE"] = str(run)
    if mode in {"persistence", "execution"}:
        env["IMAGE_SET_REFERENCE_WORKFLOW_ENABLED"] = "true"
    output = run / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    output.mkdir()
    redis = None
    try:
        if mode == "execution":
            ensure_redis_worker_acl(registry, value)
            # Only this registered task's Redis. Test workers use the same app role and namespace.
            env["IMAGE_SET_EXECUTION_ENABLED"] = "true"
            env["PYTHONPATH"] += os.pathsep + str(code / "backend/tests")
            redis = Child(registry, value, "redis", output)
            deadline = time.monotonic() + 15
            while True:
                try:
                    assert redis_client(registry, value).ping()
                    break
                except Exception:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.2)
        test_name = "delivery" if mode == "execution" else mode.replace("-", "_")
        result = subprocess.run(
            [str(python_for(value)), "-m", "pytest", f"integration_tests/test_image_set_workflow_{test_name}.py", "-q",
             "--tb=short", *( ["--import-mode=importlib"] if mode == "execution" else []),
             "--junitxml", str(output / "tests.xml")], cwd=code / "backend", env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    finally:
        if redis:
            redis.close(terminate=True)
    (output / "tests.log").write_text(result.stdout, encoding="utf-8")
    print(result.stdout)
    sys.exit(result.returncode)


if __name__ == "__main__":
    main()
