"""Desktop UI checks in the existing registered mock task environment; retained evidence only."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from runtime_env.configuration import child_environment
from runtime_env.resources import connect, ensure_redis_worker_acl, python_for, verify_database
from runtime_env.services import Child, process_birth, status
from runtime_env.state import Registry, lock
from verification_process_tree import BrowserProcessTree


def frontend_hashes(code):
    files = [p for p in (code / "web/src").rglob("*") if p.is_file()]
    files += [p for p in (code / "web").iterdir() if p.is_file()]
    return {str(p.relative_to(code)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)}


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--workflow-disabled", action="store_true")
    args = parser.parse_args()
    registry = Registry(args.state_root)
    value = registry.load(args.name)
    code = registry.code(value)
    if value["kind"] != "task" or code != Path(__file__).resolve().parents[1]:
        raise RuntimeError("Use this checkout's isolated task environment")
    with lock(Path(value["root"]) / "operation.lock"), lock(Path(value["root"]) / "service.lock"):
        if status(registry, value)["state"] != "stopped" or verify_database(registry, value) != "20261211_0047":
            raise RuntimeError("Requires stopped services and migrated 0047 task database")
        run = Path(value["root"]) / "workflow-ui-evidence" / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        run.mkdir(parents=True)
        ensure_redis_worker_acl(registry, value)
        frozen_frontend = frontend_hashes(code)
        (run / "frontend-source-hashes.json").write_text(json.dumps(frozen_frontend, indent=2), encoding="utf-8")
        for name, color in (("product", "red"), ("target", "blue")):
            Image.new("RGB", (320, 480), color).save(run / f"{name}.png")
        for index in range(10):
            image = Image.new("RGB", (320 + index, 480), (index * 23, 120, 255 - index * 21))
            image.save(run / f"slot-{index + 1}.png")

        def environment(registry, value, role, run):
            env = child_environment(registry, value, role, run)
            if role != "web":
                env["IMAGE_SET_REFERENCE_WORKFLOW_ENABLED"] = "false" if args.workflow_disabled else "true"
                env["IMAGE_SET_EXECUTION_ENABLED"] = "true"
            return env

        children = []
        tree = BrowserProcessTree(process_birth)
        fixture_env = environment(registry, value, "check", run)
        fixture_env["IMAGE_SET_REFERENCE_WORKFLOW_ENABLED"] = "true"
        fixture_env["PYTHONPATH"] += os.pathsep + str(code / "backend/tests")
        fixture_process = subprocess.run([str(python_for(value)), "-c",
            "import runpy, sys; runpy.run_path(sys.argv[1], run_name='__main__')",
            str(code / "backend/integration_tests/workflow_ui_fixtures.py")], cwd=code, env=fixture_env,
            capture_output=True, text=True, encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        if fixture_process.returncode:
            diagnostic = fixture_process.stderr
            for secret in registry.secrets(value).values():
                diagnostic = diagnostic.replace(secret, "[redacted]")
            (run / "fixtures.log").write_text(diagnostic, encoding="utf-8")
            raise RuntimeError(f"Fixture setup failed; see {run / 'fixtures.log'}")
        fixtures = json.loads(fixture_process.stdout.splitlines()[-1])
        (run / "fixtures.json").write_text(json.dumps(fixtures), encoding="utf-8")
        with connect(registry, value, role="app") as conn:
            calls_before = conn.execute("SELECT count(*) FROM model_calls WHERE transport_kind='real'").fetchone()[0]
        try:
            with patch("runtime_env.services.child_environment", environment):
                for role in ("redis", "api", "web", "image-worker", "publisher", "scanner"):
                    children.append(Child(registry, value, role, run))
            env = environment(registry, value, "check", run)
            env["PF_WORKFLOW_UI"] = json.dumps({"root": str(run), "ports": value["ports"], "environment": value["id"],
                                               "fixtures": fixtures, "disabled": args.workflow_disabled})
            process = tree.start([registry.tools()["node"], str(code / "scripts/image_set_workflow_ui.mjs")],
                                 code, env, subprocess.PIPE)
            output, _ = process.communicate(timeout=420)
            text = output.decode("utf-8", "replace")
            for secret in registry.secrets(value).values():
                text = text.replace(secret, "[redacted]")
            (run / "tests.log").write_text(text, encoding="utf-8")
            print(text)
            print(json.dumps({"evidence": str(run), "exit_code": process.returncode}))
            result = process.returncode
            with connect(registry, value, role="app") as conn:
                calls_after = conn.execute("SELECT count(*) FROM model_calls WHERE transport_kind='real'").fetchone()[0]
                recovery_counts = {}
                for fixture in [*fixtures["image_recovery"], fixtures["image_risk"], fixtures["revision_restoration"]]:
                    recovery_counts[fixture["root"]] = conn.execute("""SELECT count(*) FROM model_calls c
                        JOIN execution_stages s ON s.id=c.stage_id JOIN execution_attempts a ON a.id=s.attempt_id
                        JOIN execution_operations o ON o.id=a.operation_id WHERE o.image_set_id=%s""",
                        (fixture["root"],)).fetchone()[0]
                if result == 0:
                    for fixture in fixtures["image_recovery"]:
                        assert recovery_counts[fixture["root"]] == 2, "Operation management added a model request"
                        for operation_id, snapshot in fixture["snapshots"].items():
                            frozen = conn.execute("SELECT input_snapshot_json FROM execution_operations WHERE id=%s",
                                                  (operation_id,)).fetchone()[0]
                            assert frozen == snapshot, "Draft edits changed accepted execution inputs"
                    assert recovery_counts[fixtures["image_risk"]["root"]] == (1 if args.workflow_disabled else 2)
                    restored = fixtures["revision_restoration"]
                    assert recovery_counts[restored["root"]] == 2, "Draft restoration added a model request"
                    counts = conn.execute("""SELECT
                        (SELECT count(*) FROM execution_operations WHERE image_set_id=%s),
                        (SELECT count(*) FROM image_set_image_revision_drafts WHERE image_set_id=%s),
                        (SELECT count(*) FROM composite_versions WHERE image_set_id=%s)""",
                        (restored["root"], restored["root"], restored["root"])).fetchone()
                    assert counts == (2, 3, 2), f"Draft restoration created duplicate work: {counts}"
                scoped_calls = dict(conn.execute("""SELECT o.image_set_id, count(*) FROM model_calls c
                    JOIN execution_stages s
                    ON s.id=c.stage_id JOIN execution_attempts a ON a.id=s.attempt_id
                    JOIN execution_operations o ON o.id=a.operation_id WHERE o.image_set_id IN (%s, %s)
                    GROUP BY o.image_set_id""", (fixtures["root"], fixtures["history"]["root"])).fetchall())
                fixture_calls = scoped_calls.get(fixtures["root"], 0)
                history_calls = scoped_calls.get(fixtures["history"]["root"], 0)
                image_calls = None
                if result == 0 and not args.workflow_disabled:
                    regression = json.loads((run / "s9-ten-slots.json").read_text(encoding="utf-8"))
                    regression_calls = conn.execute("""SELECT count(*) FROM model_calls c JOIN execution_stages s
                        ON s.id=c.stage_id JOIN execution_attempts a ON a.id=s.attempt_id
                        JOIN execution_operations o ON o.id=a.operation_id WHERE o.image_set_id=%s""",
                        (regression["root"],)).fetchone()[0]
                    assert regression_calls == 1, "Two tabs must share exactly one stub analysis call"
                    (run / "s9-model-calls.json").write_text(json.dumps({"root": regression["root"],
                        "actual_calls": regression_calls, "expected_calls": 1}), encoding="utf-8")
                    accepted = json.loads((run / "acceptance.json").read_text(encoding="utf-8"))
                    image_calls = conn.execute("""SELECT count(*) FROM model_calls c JOIN execution_stages s
                        ON s.id=c.stage_id JOIN execution_attempts a ON a.id=s.attempt_id
                        JOIN execution_operations o ON o.id=a.operation_id
                        WHERE o.image_set_id=%s AND o.kind='image'""",
                        (accepted["rootId"],)).fetchone()[0]
            (run / "model-calls.json").write_text(json.dumps({"before": calls_before, "after": calls_after,
                "real_call_delta": calls_after - calls_before, "fixture_calls": fixture_calls,
                "history_calls": history_calls, "image_calls": image_calls, "recovery_calls": recovery_counts}))
            if calls_after != calls_before:
                raise RuntimeError("Mock UI verification unexpectedly changed real-call accounting")
            if result == 0 and fixture_calls != (3 if args.workflow_disabled else 4):
                raise RuntimeError("Recovery/submission created an unexpected number of requests")
            if history_calls:
                raise RuntimeError("History inspection unexpectedly created model requests")
            if image_calls is not None and image_calls != 4:
                raise RuntimeError("Two initial slots and two revisions must create exactly four mock image calls")
            assert frontend_hashes(code) == frozen_frontend, "Frontend source changed during browser verification"
        finally:
            tree.close()
            for child in reversed(children):
                if child.role != "redis":
                    (run / f"{child.role}.stop").touch()
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and any(not c.exited() for c in children if c.role != "redis"):
                time.sleep(0.1)
            for child in reversed(children):
                child.close(terminate=True)
        raise SystemExit(result)


if __name__ == "__main__":
    main()
