"""Owned service trees, finite graceful stops and per-process output capture."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
import uuid
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.request import urlopen

from git_governance.policy import Refused

from .configuration import child_environment
from .logs import ProcessLog, expire_cluster_logs, expire_logs
from .resources import (
    busy,
    migration_head,
    python_for,
    redis_client,
    start_cluster,
    verify_database,
)
from .state import Registry, lock, read_json, system_environment, write_json

# Cold imports on a memory-constrained Windows host can exceed two minutes.
STARTUP_TIMEOUT = 240


def process_birth(pid: int) -> int:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        from verification_process_tree import windows_api
        kernel = windows_api()
        handle = kernel.OpenProcess(0x101000, False, pid)
        if not handle:
            raise ProcessLookupError(pid)
        try:
            if kernel.WaitForSingleObject(handle, 0) == 0:
                raise ProcessLookupError(pid)
            values = [wintypes.FILETIME() for _ in range(4)]
            if not kernel.GetProcessTimes(handle, *(ctypes.byref(v) for v in values)):
                raise ProcessLookupError(pid)
            return values[0].dwHighDateTime << 32 | values[0].dwLowDateTime
        finally:
            kernel.CloseHandle(handle)
    try:
        return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError) as exc:
        raise ProcessLookupError(pid) from exc


def alive(record: dict) -> bool:
    try:
        return process_birth(record["pid"]) == record["birth"]
    except (ProcessLookupError, KeyError):
        return False


class Child:
    def __init__(self, registry: Registry, value: dict, role: str, run: Path):
        self.role, self.tree, self.closed = role, None, False
        tools = registry.tools()
        if role == "redis":
            # Redis for Windows/MSYS accepts its local config name without drive/backslash reinterpretation.
            command = [tools["redis"], "redis.conf"]
            env, cwd = system_environment(), Path(value["redis_dir"])
        else:
            env = child_environment(registry, value, role, run)
            if role == "web":
                command = [tools["node"], str(Path(value["code_root"]) / "web/node_modules/vite/bin/vite.js"),
                           "--host", "127.0.0.1", "--port", str(value["ports"]["web"]), "--strictPort"]
                cwd = Path(value["code_root"]) / "web"
            else:
                command = [str(python_for(value)), str(Path(__file__).resolve().parents[1] / "runtime_service.py")]
                cwd = Path(value["code_root"]) / "backend"
        self.log = ProcessLog(run / "streams" / f"{role}.log",
                              f"environment={value['id']} service={role} run={run.name} sha={value['source_sha']}",
                              list(registry.secrets(value).values()))
        if os.name == "nt":
            from verification_process_tree import BrowserProcessTree
            self.tree = BrowserProcessTree(process_birth)
            self.process = self.tree.start(command, cwd, env, subprocess.PIPE)
        else:
            self.process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        self.record = {"pid": self.process.pid, "birth": process_birth(self.process.pid), "role": role}
        self.log.identity += f" pid={self.process.pid}"
        self.thread = threading.Thread(target=self._copy, daemon=True)
        self.thread.start()

    def _copy(self) -> None:
        assert self.process.stdout is not None
        while block := self.process.stdout.readline(65536):
            if len(block) == 65536 and not block.endswith(b"\n"):
                while block and not block.endswith(b"\n"):
                    block = self.process.stdout.readline(65536)
                self.log.write("[redacted overlong diagnostic]")
                continue
            self.log.write(block.decode("utf-8", "replace"))

    def exited(self) -> bool:
        if self.closed:
            return True
        if self.process.poll() is None:
            return False
        return self.tree is None or self.tree.accounting()["active_processes"] == 0

    def close(self, *, terminate: bool = False) -> None:
        if self.closed:
            return
        if not terminate and not self.exited():
            raise Refused("Owned service still running; refusing forced termination")
        if self.tree:
            self.tree.close()
        elif terminate and self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGTERM)
            self.process.wait(timeout=10)
        self.thread.join(timeout=3)
        self.log.close()
        self.closed = True


def runtime_record(registry: Registry, value: dict) -> dict | None:
    path = Path(value["root"]) / "active.json"
    if not path.exists():
        return None
    return read_json(path)


def status(registry: Registry, value: dict) -> dict:
    record = runtime_record(registry, value)
    result = {"environment": value["id"], "kind": value["kind"], "source_sha": value["source_sha"],
              "code_root": value["code_root"], "ports": value["ports"],
              "database": value["database"]["name"], "state": "stopped"}
    if record and alive(record):
        result.update(state=record["state"], run=record["run"], services=record.get("services", {}),
                      source_sha=record["source_sha"], error=record.get("error"),
                      logs=str(registry.root / "runs" / value["id"] / record["run"]))
    elif record and record.get("state") != "stopped":
        result["state"] = "failed" if record.get("state") == "failed" else "owner_exited"
    return result


def request_stop(registry: Registry, value: dict, *, timeout: float = 40) -> dict:
    record = runtime_record(registry, value)
    if not record or not alive(record):
        return status(registry, value)
    if busy(registry, value):
        raise Refused("Environment has accepted work; keep services running")
    run = registry.root / "runs" / value["id"] / record["run"]
    (run / "stop-refused.json").unlink(missing_ok=True)
    write_json(run / "stop.json", {"pid": record["pid"], "birth": record["birth"]})
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not alive(record):
            return status(registry, value)
        if (run / "stop-refused.json").exists():
            raise Refused("Graceful stop could not drain; services retained, inspect status")
        time.sleep(0.2)
    raise Refused("Graceful stop still in progress; no process was force-killed")


def start(registry: Registry, value: dict, *, foreground: bool = False, startup_locked: bool = False) -> dict:
    # Reusing a live supervisor must not hide a moved checkout or edits to public code.
    registry.code(value)
    current = runtime_record(registry, value)
    if current and alive(current):
        if current["source_sha"] != value["source_sha"]:
            raise Refused("A different registered version is still running; finish its update/stop first")
        return status(registry, value)
    start_cluster(registry)
    expected_revision = value.get("compatible_revision") or migration_head(registry.code(value))
    if verify_database(registry, value) != expected_revision:
        raise Refused("Schema differs from code; startup never migrates")
    from .state import digest
    if value.get("lockfiles") != {key: digest(Path(value["code_root"]) / key)
                                  for key in ("backend/uv.lock", "web/pnpm-lock.yaml")}:
        raise Refused("Dependencies do not match source lockfiles; prepare this environment")
    if not python_for(value).is_file():
        raise Refused("Install this environment's locked dependencies first")
    if foreground:
        supervise(registry, value, startup_locked=startup_locked)
        return status(registry, value)
    tools = registry.tools()
    entry = tools.get("controller_entry")
    if not entry or not Path(entry).is_file():
        raise Refused("Install the committed controller outside task worktrees before background startup")
    env = system_environment()
    env["PATH"] = str(Path(tools["git"]).parent) + os.pathsep + env["PATH"]
    subprocess.Popen([tools["controller_python"], entry, "--state-root", str(registry.root),
                          "_supervise", value["id"]], env=env, cwd=registry.root, stdout=subprocess.DEVNULL,
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                         start_new_session=os.name != "nt")
    deadline = time.monotonic() + STARTUP_TIMEOUT + 20
    while time.monotonic() < deadline:
        current = status(registry, value)
        if current["state"] == "running":
            return current
        if current["state"] == "failed":
            raise Refused("Environment failed to start; inspect its own logs")
        time.sleep(0.25)
    raise Refused("Startup not ready; inspect status before retrying")


def http_ok(url: str, *, json_health: bool = False) -> bool:
    try:
        with urlopen(url, timeout=2) as response:
            return response.status == 200 and (not json_health or json.load(response).get("status") == "ok")
    except (OSError, ValueError):
        return False


def wait_for_redis(registry: Registry, value: dict) -> None:
    """Wait for local persistence loading without retrying auth or ownership failures."""
    deadline = time.monotonic() + 60
    while True:
        try:
            with redis_client(registry, value, admin=True) as client:
                client.ping()
                key = value["queue_namespace"] + ":identity"
                prior = client.get(key)
                if prior not in {None, value["token"]}:
                    raise Refused("Redis ownership marker mismatch")
                client.set(key, value["token"])
            return
        except Exception as exc:
            if not (isinstance(exc, (ConnectionError, OSError)) or type(exc).__name__ in {
                "ConnectionError", "TimeoutError", "BusyLoadingError",
            }):
                raise
            if time.monotonic() >= deadline:
                raise Refused("Redis did not become ready") from None
            time.sleep(0.2)


@contextmanager
def stop_signals():
    """A terminal interrupt requests the same guarded stop; it must not close live worker jobs."""
    requested = threading.Event()
    previous = {}
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        code = getattr(signal, name, None)
        if code is not None:
            previous[code] = signal.signal(code, lambda *_: requested.set())
    try:
        yield requested
    finally:
        for code, handler in previous.items():
            signal.signal(code, handler)


def supervise(registry: Registry, value: dict, *, startup_locked: bool = False) -> None:
    # Held for the lifetime of this supervisor, including a refused/busy stop.
    with ExitStack() as startup, lock(Path(value["root"]) / "service.lock"), stop_signals() as interrupted:
        if not startup_locked:
            startup.enter_context(lock(Path(value["root"]) / "operation.lock"))
        registry.code(value)
        expected = value.get("compatible_revision") or migration_head(registry.code(value))
        if verify_database(registry, value) != expected:
            raise Refused("Schema changed during startup")
        run = registry.root / "runs" / value["id"] / uuid.uuid4().hex
        (run / "streams").mkdir(parents=True)
        record = {"pid": os.getpid(), "birth": process_birth(os.getpid()), "run": run.name,
                  "state": "starting", "services": {}, "source_sha": value["source_sha"]}
        active = Path(value["root"]) / "active.json"
        write_json(active, record)
        children: dict[str, Child] = {}
        started = False
        try:
            # A foreign listener is never adopted, even if it speaks Redis or HTTP.
            import socket
            for port in value["ports"].values():
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1", port))
            children["redis"] = Child(registry, value, "redis", run)
            wait_for_redis(registry, value)
            roles = ["worker"]
            if value.get("image_sets"):
                roles += ["image-worker", "publisher", "scanner"]
            # Start API last; workers and the frontend must be alive before admitting HTTP work.
            roles += ["web", "api"]
            for role in roles:
                children[role] = Child(registry, value, role, run)
                if role == "api":
                    started = True  # Never force-kill workers after HTTP admission could open.
            record["services"] = {key: child.record for key, child in children.items()}
            write_json(active, record)
            deadline = time.monotonic() + STARTUP_TIMEOUT
            while not (http_ok(f"http://127.0.0.1:{value['ports']['api']}/healthz", json_health=True)
                       and http_ok(f"http://127.0.0.1:{value['ports']['web']}/")
                       and all((run / f"{role}.ready.json").exists() for role in roles
                               if role not in {"api", "web"})):
                if any(child.exited() for child in children.values()) or time.monotonic() >= deadline:
                    raise Refused("Service health/worker readiness failed")
                time.sleep(0.25)
            record["state"] = "running"
            write_json(active, record)
            registry.audit(value, "started", run=run.name, source_sha=value["source_sha"])
            startup.close()
            last_prune = 0.0
            while True:
                if interrupted.is_set():
                    interrupted.clear()
                    write_json(run / "stop.json", {"pid": record["pid"], "birth": record["birth"]})
                if (run / "stop.json").exists():
                    if _graceful_stop(registry, value, run, children):
                        record["state"] = "stopped"
                        break
                    write_json(run / "stop-refused.json", {"reason": "accepted_work_or_process_still_active"})
                    (run / "stop.json").unlink()
                    record["state"] = "needs_attention"
                if any(child.exited() for child in children.values()):
                    record["state"] = "needs_attention"
                    record["error"] = "service_exited"
                record["heartbeat"] = time.time()
                record["services"] = {key: child.record for key, child in children.items()}
                write_json(active, record)
                if time.monotonic() - last_prune > 60:
                    for child in children.values():
                        child.log.expire(time.time())
                    # Active writers rotate their own expired files; historical stream files can be removed.
                    active_runs = {read_json(p).get("run", "") for p in
                                   (registry.root / "environments").glob("*/active.json")
                                   if alive(read_json(p))}
                    expire_logs(registry.root / "runs", active_runs)
                    expire_cluster_logs(registry.root)
                    last_prune = time.monotonic()
                time.sleep(0.5)
        except Exception as exc:
            record.update(state="failed", error=type(exc).__name__)
            if started:
                # Keep owned work alive rather than implicitly cancelling it after a controller failure.
                record["state"] = "needs_attention"
                write_json(active, record)
                while True:
                    try:
                        if _graceful_stop(registry, value, run, children):
                            break
                    except Exception:
                        pass  # Retain job ownership while DB/Redis is unavailable.
                    time.sleep(1)
            raise
        finally:
            for child in children.values():
                if child.exited() or not started:
                    child.close(terminate=not started)
            write_json(active, record)


def _graceful_stop(registry: Registry, value: dict, run: Path, children: dict[str, Child]) -> bool:
    if busy(registry, value):
        return False
    # First close HTTP admission using Uvicorn's graceful shutdown, then recheck accepted work.
    (run / "api.stop").touch()
    deadline = time.monotonic() + 30
    while not children["api"].exited() and time.monotonic() < deadline:
        time.sleep(0.1)
    if not children["api"].exited():
        return False
    if busy(registry, value):
        # A submission raced shutdown: restore API and keep all accepted workers running.
        children["api"].close()
        (run / "api.stop").unlink()
        children["api"] = Child(registry, value, "api", run)
        return False
    for role in children:
        if role not in {"redis", "web", "api"}:
            (run / f"{role}.stop").touch()
    deadline = time.monotonic() + 30
    while any(not child.exited() for role, child in children.items() if role not in {"web", "redis"}):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)
    children["web"].close(terminate=True)
    with redis_client(registry, value, admin=True) as client:
        client.shutdown(save=True)
    deadline = time.monotonic() + 10
    while not children["redis"].exited() and time.monotonic() < deadline:
        time.sleep(0.1)
    return children["redis"].exited()
