"""Small restart helpers for the existing standalone test manager; never touch business work."""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4


def write_json(path: Path, value: dict) -> None:
    temporary = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def validate_manager_manifest(data: dict, code: Path, sha: str) -> None:
    _require(data["source_sha"] == sha and Path(data["code_root"]) == code, "Manager source does not match manifest")


def validate_source(code: Path, sha: str, digest: str | None = None) -> None:
    """Validate the actual loadable tree, including staged changes and extra source files, before stopping."""
    manifest = code / "source-manifest.json"
    if manifest.is_file():
        source = json.loads(manifest.read_text(encoding="utf-8"))
        _require(source["base_source_sha"] == sha, "Unexpected frozen base")
        calculated = hashlib.sha256(json.dumps(source["files"], sort_keys=True).encode()).hexdigest()
        _require(calculated == source["source_tree_sha256"], "Invalid frozen manifest")
        _require(digest is None or calculated == digest, "Unexpected frozen build")
        expected = source["files"]
        actual = {p.relative_to(code).as_posix() for p in code.rglob("*")
                  if p.is_file() and "__pycache__" not in p.relative_to(code).parts and p != manifest}
        _require(actual == set(expected), "Frozen package contains missing or extra files")
        for name, checksum in expected.items():
            path = (code / name).resolve()
            _require(path.is_relative_to(code.resolve()), "Frozen path escapes package")
            _require(hashlib.sha256(path.read_bytes()).hexdigest() == checksum, f"Frozen file changed: {name}")
        return
    _require(digest is None, "Frozen package manifest missing")
    head = subprocess.check_output(["git", "-C", str(code), "rev-parse", "HEAD"], text=True).strip()
    _require(head == sha, "Unexpected Git HEAD")
    subprocess.run(["git", "-C", str(code), "diff", "HEAD", "--exit-code", "--quiet"], check=True)
    tracked = set(subprocess.check_output(["git", "-C", str(code), "ls-files", "-z"], text=True).split("\0"))
    # Scan import/build roots directly so .gitignore cannot hide an added loadable source.
    for folder in ("backend/src", "backend/alembic", "scripts", "web/src"):
        for path in (code / folder).rglob("*"):
            relative = path.relative_to(code)
            if path.is_file() and "__pycache__" not in relative.parts:
                _require(relative.as_posix() in tracked, f"Untracked runtime input: {relative}")


def validate_manager_source(source: str, code: Path, sha: str, build: str) -> None:
    """Check the pending control file without importing it or starting services."""
    assignments = {node.targets[0].id: node.value for node in ast.parse(source).body
                   if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)}
    target = assignments["CODE"]
    _require(isinstance(target, ast.Call) and isinstance(target.func, ast.Name) and target.func.id == "Path",
             "Invalid manager source path")
    _require(Path(ast.literal_eval(target.args[0])).resolve() == code.resolve(), "Manager selects another source")
    _require(ast.literal_eval(assignments["SHA"]) == sha, "Manager selects another base")
    _require(ast.literal_eval(assignments["BUILD"]) == build, "Manager selects another build")


def process_birth(pid: int) -> int:
    """Like the managed-runtime probe, exclude exited Windows handles as well as reused PIDs."""
    if os.name != "nt":
        try:
            return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])
        except (OSError, ValueError, IndexError) as exc:
            raise ProcessLookupError(pid) from exc
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x101000, False, pid)
    if not handle:
        if ctypes.get_last_error() == 87:
            raise ProcessLookupError(pid)
        raise RuntimeError("Cannot verify process identity")
    try:
        if kernel.WaitForSingleObject(handle, 0) == 0:
            raise ProcessLookupError(pid)
        values = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(v) for v in values)):
            raise RuntimeError("Cannot read process creation time")
        return values[0].dwHighDateTime << 32 | values[0].dwLowDateTime
    finally:
        kernel.CloseHandle(handle)


def owned_alive(record: dict, identity: Callable = process_birth) -> bool:
    try:
        return identity(record["pid"]) == record["creation_time"]
    except ProcessLookupError:
        return False


def service_alive(record: dict, identity: Callable = process_birth) -> bool:
    return any(owned_alive(item, identity) for item in [record, *record.get("children", [])])


def wait_stopped(records: list[dict], identity: Callable = process_birth, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while any(owned_alive(record, identity) for record in records):
        if time.monotonic() >= deadline:
            raise RuntimeError("Owned services did not exit")
        time.sleep(0.05)


def start_missing(commands: dict, records: dict, launch: Callable,
                  identity: Callable = process_birth) -> None:
    """Reuse live roles; launch persists each new process before readiness checks."""
    errors = []
    for role, command in commands.items():
        try:
            if role in records and service_alive(records[role], identity):
                continue
            records[role] = launch(role, command)
        except Exception as exc:
            errors.append(exc)
    if errors:
        raise ExceptionGroup("Some services could not start; live services were retained", errors)


def capture_trees(data: dict, inventory: list[dict], identity: Callable = process_birth) -> dict:
    trees = {}
    for role, record in data["processes"].items():
        if role == "redis":
            continue
        members = [dict(pid=p["pid"], creation_time=p["creation_time"])
                   for p in [record, *record.get("children", [])] if owned_alive(p, identity)]
        seen = {p["pid"] for p in members}
        for parent in members:
            if not owned_alive(parent, identity):
                continue
            for child in inventory:
                if child["ParentProcessId"] != parent["pid"] or child["ProcessId"] in seen:
                    continue
                try:
                    birth = identity(child["ProcessId"])
                except ProcessLookupError:
                    continue
                if owned_alive(parent, identity):
                    members.append(dict(pid=child["ProcessId"], creation_time=birth))
                    seen.add(child["ProcessId"])
        record["children"] = [p for p in members if p["pid"] != record["pid"]]
        trees[role] = members
    return trees


def wait_healthy(manager, timeout: float = 40) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data = manager.read(manager.ROOT / "manifest.json")
        try:
            with urlopen(f"http://127.0.0.1:{data['ports']['web']}/api/healthz", timeout=2) as response:
                if (json.load(response).get("status") == "ok"
                        and all(service_alive(record) for record in data["processes"].values())):
                    return
        except (OSError, ValueError):
            pass
        time.sleep(0.2)
    raise RuntimeError("Services not healthy; retained process records support another resume")


def resume_services(manager) -> None:
    # Reload the control file: a completed activation may have selected another frozen build.
    name = "_standalone_recovery_" + uuid4().hex
    spec = importlib.util.spec_from_file_location(name, manager.ROOT / "manage.py")
    current = importlib.util.module_from_spec(spec)
    sys.modules[name] = current
    try:
        spec.loader.exec_module(current)
        current.start()
        wait_healthy(current)
    finally:
        sys.modules.pop(name, None)


class Restart:
    def __init__(self, manager, evidence: Path, recover: Callable, identity: Callable):
        self.manager, self.recover, self.identity = manager, recover, identity
        evidence.mkdir(parents=True, exist_ok=True)
        self.path = evidence / ("restart-" + uuid4().hex + ".json")
        self.state = {"status": "prepared", "stops": []}
        self.record()

    def record(self):
        write_json(self.path, self.state)

    def stop(self, role: str, records: list[dict], stop: Callable):
        entry = {"role": role, "processes": records, "status": "stopping"}
        self.state["stops"].append(entry)
        self.record()
        for record in reversed(records):
            if owned_alive(record, self.identity):
                try:
                    stop(record["pid"], record["creation_time"])
                except ProcessLookupError:
                    pass
        wait_stopped(records, self.identity)
        entry["status"] = "stopped"
        self.record()

    @contextmanager
    def activation(self) -> Iterator[None]:
        # Only control files are compensated. Never roll back a DB or erase accepted work.
        paths = [self.manager.ROOT / name for name in ("manage.py", "web.mjs", "manifest.json")]
        before = {path: path.read_bytes() for path in paths}
        try:
            yield
        except BaseException:
            for path, content in before.items():
                temporary = path.with_name(path.name + ".restore.tmp")
                temporary.write_bytes(content)
                temporary.replace(path)
            raise


@contextmanager
def recovering_restart(manager, evidence: Path, *, recover: Callable = resume_services,
                       identity: Callable = process_birth) -> Iterator[Restart]:
    data = manager.read(manager.ROOT / "manifest.json")
    validate_manager_manifest(data, manager.CODE, manager.SHA)
    validate_source(manager.CODE, manager.SHA, data.get("source_tree_sha256"))
    manager.environment()  # Configuration errors must also precede shutdown.
    restart = Restart(manager, evidence, recover, identity)
    try:
        yield restart
    except BaseException as original:
        restart.state["status"] = "recovering"
        # Recovery must still run if writing the progress record itself failed.
        try:
            recover(manager)
        except BaseException as recovery:
            restart.state["status"] = "recovery_failed"
            restart.record()
            raise BaseExceptionGroup("Restart failed; recovery remains resumable", [original, recovery]) from None
        restart.state["status"] = "recovered"
        restart.record()
        raise
    else:
        restart.state["status"] = "complete"
        restart.record()
