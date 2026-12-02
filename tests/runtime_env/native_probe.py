"""Opt-in PostgreSQL/Redis/API/worker isolation acceptance on brand-new disposable fixtures.

python tests/runtime_env/native_probe.py --code-root <task> --state-root <unused-dir> --tools <tools.json>
Never reads, stops or copies an existing application environment. Evidence and fixture code are retained.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from http.cookiejar import CookieJar
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from runtime_env import resources, services  # noqa: E402
from runtime_env.cleanup import file_inventory  # noqa: E402
from runtime_env.configuration import child_environment  # noqa: E402
from runtime_env.state import Registry, available_port, git, read_json, system_environment, write_json  # noqa: E402


def source_fixture(source: Path, target: Path, branch: str) -> None:
    git(source, "clone", "--no-hardlinks", "--single-branch", str(source), str(target))
    git(target, "checkout", "-b", branch)
    git(target, "config", "user.name", "Runtime Acceptance")
    git(target, "config", "user.email", "runtime@example.invalid")
    paths = set(git(source, "ls-files", "--modified").splitlines())
    paths.update(git(source, "ls-files", "--others", "--exclude-standard").splitlines())
    for relative in paths:
        before, after = source / relative, target / relative
        if before.is_file():
            after.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(before, after)
        elif after.is_file():
            after.unlink()
    git(target, "add", ".")
    git(target, "commit", "--allow-empty", "-m", "test: isolated runtime source fixture")


def exercise_image_sets(registry: Registry, value: dict) -> None:
    import requests
    from PIL import Image
    base = f"http://127.0.0.1:{value['ports']['api']}/api"
    with requests.Session() as client:
        client.trust_env = False

        def post(path: str, **kwargs) -> dict:
            response = client.post(base + path, headers={"Idempotency-Key": str(uuid.uuid4())}, timeout=10, **kwargs)
            response.raise_for_status()
            return response.json()

        post("/auth/verified-session", json={"admin_key": registry.secrets(value)["admin_access"]})
        root = post("/image-sets", json={"draft": {"info": {"name": "Synthetic runtime acceptance"}}})
        picture = BytesIO()
        Image.new("RGB", (32, 48), "red").save(picture, format="PNG")
        root = post(f"/image-sets/{root['id']}/assets", data={"expected_row_version": root["row_version"]},
                    files={"images": ("synthetic.png", picture.getvalue(), "image/png")})
        post(f"/image-sets/{root['id']}/analyses", json={"expected_row_version": root["row_version"]})
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            response = client.get(base + f"/image-sets/{root['id']}/status", timeout=10)
            response.raise_for_status()
            operation = response.json()["operation"]
            if operation["state"] == "succeeded":
                assert operation["is_mock"] is True and operation["cost_state"] == "not_applicable"
                return
            assert operation["state"] not in {"failed", "unknown", "cancelled"}, "Image-set execution failed"
            time.sleep(0.2)
        raise AssertionError("Image-set outbox/worker did not complete its mock analysis")


def main() -> None:
    import psycopg
    import redis
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--code-root", required=True, type=Path)
    parser.add_argument("--state-root", required=True, type=Path)
    parser.add_argument("--tools", required=True, type=Path)
    args = parser.parse_args()
    if args.state_root.exists():
        raise RuntimeError("Acceptance state directory must not exist; prior evidence is never replaced")
    registry = Registry(args.state_root)
    tools = read_json(args.tools)
    tools["postgres_port"] = available_port(set())
    resources.initialize(registry, tools)
    values, owners = [], []
    report = {"state": "running", "checks": [], "source_sha": git(args.code_root, "rev-parse", "HEAD")}
    try:
        for name in ("alpha", "beta"):
            source = registry.root / (name + "-code")
            source_fixture(args.code_root, source, "feat/runtime-" + name)
            value = resources.register_task(registry, name, source)
            values.append(value)
            resources.prepare_dependencies(registry, value)
            resources.migrate(registry, value)
        report["fixture_source_shas"] = {v["id"]: v["source_sha"] for v in values}
        for value in values:
            other = next(v for v in values if v is not value)
            for role in ("app", "migrator"):
                try:
                    psycopg.connect(host="127.0.0.1", port=tools["postgres_port"],
                                     user=value["database"][role], password=registry.secrets(value)[role],
                                     dbname=other["database"]["name"], connect_timeout=3).close()
                except psycopg.OperationalError:
                    pass
                else:
                    raise AssertionError("Cross-database access unexpectedly succeeded")
            with resources.connect(registry, value, role="app") as conn:
                try:
                    conn.execute("CREATE TABLE forbidden_schema_change(id integer)")
                except psycopg.errors.InsufficientPrivilege:
                    pass
                else:
                    raise AssertionError("Application role unexpectedly has DDL rights")
            env = child_environment(registry, value, "check", registry.root / "checks" / value["id"])
            env["DATABASE_URL"] = env["DATABASE_URL"].replace(value["database"]["name"], other["database"]["name"])
            result = subprocess.run([str(resources.python_for(value)), "-c",
                                     "from productflow_backend.config import get_settings;get_settings()"],
                                    env=env, capture_output=True, check=False)
            assert result.returncode != 0, "Mismatched injection was accepted"
        report["checks"] += ["distinct_database_credentials", "cross_database_connect_denied", "app_ddl_denied",
                             "mismatched_injection_rejected"]
        env = system_environment()
        env["PATH"] = str(Path(registry.tools()["git"]).parent) + os.pathsep + env["PATH"]
        for value in values:
            owner = subprocess.Popen([sys.executable, str(args.code_root / "scripts/environment.py"),
                                      "--state-root", str(registry.root), "_supervise", value["id"]],
                                     env=env, cwd=registry.root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            owners.append(owner)
        deadline = time.monotonic() + services.STARTUP_TIMEOUT + 30
        while any(services.status(registry, v)["state"] != "running" for v in values):
            if time.monotonic() > deadline or any(p.poll() is not None for p in owners):
                raise AssertionError("Native service readiness failed; inspect retained per-environment logs")
            time.sleep(0.2)
        clients = []
        for value in values:
            other = next(v for v in values if v is not value)
            client = resources.redis_client(registry, value)
            try:
                client.get(other["queue_namespace"] + ":identity")
            except redis.exceptions.NoPermissionError:
                pass
            else:
                raise AssertionError("Redis namespace boundary failed")
            client.close()
            opener = build_opener(HTTPCookieProcessor(CookieJar()))

            def request(path, payload=None, *, opener=opener, value=value):
                data = json.dumps(payload).encode() if payload is not None else None
                req = Request(f"http://127.0.0.1:{value['ports']['api']}" + path, data=data,
                              headers={"Content-Type": "application/json"})
                with opener.open(req, timeout=10) as response:
                    return json.load(response)

            request("/api/auth/session", {"admin_key": registry.secrets(value)["admin_access"]})
            session = request("/api/image-sessions", {"title": "runtime acceptance " + value["id"]})
            request(f"/api/image-sessions/{session['id']}/generate",
                    {"prompt": "native-probe-private-prompt", "size": "1024x1024"})
            clients.append((request, session["id"]))
        deadline = time.monotonic() + 60
        for request, session_id in clients:
            while True:
                state = request(f"/api/image-sessions/{session_id}/status")
                tasks = state["generation_tasks"]
                if tasks and all(t["status"] == "succeeded" for t in tasks):
                    break
                if time.monotonic() > deadline or any(t["status"] in {"failed", "unknown"} for t in tasks):
                    raise AssertionError("Real Redis mock workflow failed")
                time.sleep(0.2)
            other_id = next(s for _, s in clients if s != session_id)
            try:
                request(f"/api/image-sessions/{other_id}")
            except HTTPError as exc:
                assert exc.code == 404
            else:
                raise AssertionError("Other environment business record was visible")
        report["checks"] += ["two_concurrent_stacks", "redis_acl_namespace_denied", "real_queue_mock_completion",
                             "other_environment_records_invisible"]
        if all(value.get("image_sets") for value in values):
            for value in values:
                exercise_image_sets(registry, value)
            report["checks"].append("image_set_outbox_mock_completion")
        for value in values:
            with resources.connect(registry, value, role="migrator") as conn:
                conn.execute("CREATE TABLE runtime_busy_probe (status text)")
                conn.execute("INSERT INTO runtime_busy_probe VALUES ('running')")
            try:
                services.request_stop(registry, value)
            except RuntimeError:
                assert services.status(registry, value)["state"] == "running"
            else:
                raise AssertionError("Busy runtime was stopped")
            with resources.connect(registry, value, role="migrator") as conn:
                conn.execute("DROP TABLE runtime_busy_probe")
            saved = resources.backup(registry, value)
            assert saved.is_file()
            for path in (registry.root / "runs" / value["id"]).glob("*/streams/*.log*"):
                content = path.read_text(encoding="utf-8")
                assert "native-probe-private-prompt" not in content
                assert not any(secret in content for secret in registry.secrets(value).values())
        report["checks"] += ["busy_stop_refused", "backup_verified", "logs_exclude_credentials_and_prompt"]
        original = values[0]
        saved = resources.backup(registry, original)
        restored_code = registry.root / "restore-code"
        source_fixture(args.code_root, restored_code, "feat/runtime-restore")
        restored = resources.register_task(registry, "restore", restored_code)
        values.append(restored)
        resources.restore_empty_database(registry, restored, saved, read_json(saved.with_suffix(".json"))["sha256"])
        assert resources.verify_database(registry, restored) == resources.verify_database(registry, original)
        with resources.connect(registry, original, role="app") as source, \
                resources.connect(registry, restored, role="app") as target:
            tables = source.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'").fetchall()
            for (table,) in tables:
                query = psycopg.sql.SQL("SELECT count(*) FROM {}").format(psycopg.sql.Identifier(table))
                assert source.execute(query).fetchone() == target.execute(query).fetchone()
        shutil.copytree(original["storage"], restored["storage"], dirs_exist_ok=True)
        assert file_inventory(Path(original["storage"])) == file_inventory(Path(restored["storage"]))
        try:
            resources.restore_empty_database(registry, restored, saved,
                                             read_json(saved.with_suffix(".json"))["sha256"])
        except RuntimeError:
            pass
        else:
            raise AssertionError("Restore unexpectedly overwrote a nonempty database")
        report["checks"] += ["backup_restored_with_all_row_counts", "storage_copy_hashes_match",
                             "nonempty_restore_refused"]
        report["state"] = "passed"
    except Exception as exc:
        report.update(state="failed", error=type(exc).__name__)
        raise
    finally:
        # These databases are newly created synthetic acceptance fixtures, never imported/user environments.
        for value in values:
            services.request_stop(registry, value)
        for owner in owners:
            owner.wait(timeout=15)
        report["supervisor_exit_codes"] = [owner.returncode for owner in owners]
        for value in values:
            resources.drop_database(registry, value)
            value["state"] = "deleted"
            registry.save(value)
            (Path(value["root"]) / "secrets.json").unlink()
        resources.execute([str(resources.binary(registry.tools(), "pg_ctl")), "-D", str(registry.root / "postgres"),
                           "-m", "fast", "-w", "stop"])
        report["fixture_processes_stopped"] = True
        write_json(registry.root / "acceptance.json", report)
    assert all(code == 0 for code in report["supervisor_exit_codes"]), "Supervisor did not close cleanly"
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
