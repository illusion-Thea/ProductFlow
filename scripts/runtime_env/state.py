"""Small, private JSON registry and fail-closed ownership checks."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import socket
import subprocess
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from git_governance.policy import Refused

IDENTIFIER = re.compile(r"^[a-z][a-z0-9_-]{0,47}$")
SHA = re.compile(r"^[0-9a-f]{40}$")
SYSTEM_KEYS = frozenset({
    "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "HOME", "USERPROFILE",
    "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
    "SYSTEMDRIVE", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "LANG", "LC_ALL",
})
REPLACE_RETRY_SECONDS = 3.0
REPLACE_RETRY_INTERVAL = 0.05


def system_environment() -> dict[str, str]:
    """Never inherit PATH, PYTHONPATH, DB/provider/VITE variables or dotenv interpolation."""
    env = {key: value for key, value in os.environ.items() if key.upper() in SYSTEM_KEYS}
    if os.name == "nt":
        system = Path(env.get("SystemRoot", env.get("SYSTEMROOT", "C:/Windows")))
        env["PATH"] = str(system / "System32") + os.pathsep + str(system)
    else:
        env["PATH"] = "/usr/local/bin:/usr/bin:/bin"
    env.update(PYTHONUTF8="1", PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1")
    return env


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        # Windows readers can briefly omit FILE_SHARE_DELETE. Keep the complete
        # old JSON available until the atomic replacement succeeds; retry only
        # local file sharing/access failures, never model or queue operations.
        deadline = time.monotonic() + REPLACE_RETRY_SECONDS
        while True:
            try:
                os.replace(temporary, path)
                break
            except PermissionError as exc:
                remaining = deadline - time.monotonic()
                if getattr(exc, "winerror", None) not in {5, 32, 33} or remaining <= 0:
                    raise
                time.sleep(min(REPLACE_RETRY_INTERVAL, remaining))
    finally:
        temporary.unlink(missing_ok=True)


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (OSError, ValueError) as exc:
        raise Refused(f"Missing or invalid registry file: {path.name}") from exc


def contained(path: Path, root: Path, *, allow_root: bool = False) -> Path:
    """Reject escaping paths and every symlink/junction, even if its target is inside."""
    path, root = path.absolute(), root.absolute()
    if not path.is_relative_to(root) or (path == root and not allow_root):
        raise Refused("Resource path leaves its registered owner directory")
    for candidate in (root, *root.parents):
        if candidate.is_symlink() or candidate.is_junction():
            raise Refused("Resource owner cannot be a link")
    current = root
    for component in path.relative_to(root).parts:
        current /= component
        if current.is_symlink() or current.is_junction():
            raise Refused("Resource contains a symlink or junction")
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise Refused("Resolved resource path leaves its owner")
    return resolved


@contextmanager
def lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise Refused("Another operation holds this lock; inspect stale locks explicitly") from exc
    try:
        os.write(descriptor, str(os.getpid()).encode())
        os.close(descriptor)
        yield
    finally:
        path.unlink(missing_ok=True)


def git(root: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False,
                            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"})
    if check and result.returncode:
        raise Refused("Git verification/operation failed: " + result.stderr.strip()[:500])
    return result.stdout.strip()


def available_port(excluded: set[int]) -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    if port in excluded:
        return available_port(excluded)
    excluded.add(port)
    return port


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


class Registry:
    def __init__(self, root: Path):
        self.root = root.absolute()
        self.root = contained(self.root, self.root, allow_root=True)

    def tools(self) -> dict:
        return read_json(self.root / "tools.json")

    def manifest_path(self, name: str) -> Path:
        if not IDENTIFIER.fullmatch(name):
            raise Refused("Invalid environment ID")
        return contained(self.root / "environments" / name / "environment.json", self.root)

    def load(self, name: str) -> dict:
        value = read_json(self.manifest_path(name))
        if value.get("id") != name or value.get("format") != 1 or value.get("kind") not in {"task", "develop"}:
            raise Refused("Invalid environment identity")
        owner = self.manifest_path(name).parent
        if Path(value["root"]).resolve() != owner.resolve():
            raise Refused("Environment root differs from registry")
        if value.get("state") != "registered":
            raise Refused("Environment is not available; inspect its recovery record")
        for key, directory in (("storage", "storage"), ("redis_dir", "redis")):
            if contained(Path(value[key]), owner) != (owner / directory).resolve():
                raise Refused("Storage/Redis path differs from its registered resource directory")
        if not SHA.fullmatch(value["source_sha"]):
            raise Refused("Invalid pinned code SHA")
        for role in ("app", "migrator"):
            if not re.fullmatch(r"pf_[a-f0-9]{12}_(app|migrator)", value["database"][role]):
                raise Refused("Unexpected database role")
        if not re.fullmatch(r"pf_[a-f0-9]{12}", value["database"]["name"]):
            raise Refused("Unexpected managed database name")
        if (value["database"] != {"name": "pf_" + value["token"],
                                  "app": "pf_" + value["token"] + "_app",
                                  "migrator": "pf_" + value["token"] + "_migrator"}
                or value["queue_namespace"] != "pf_" + value["token"]):
            raise Refused("Resource names do not belong to this environment token")
        ports = list(value["ports"].values())
        if len(ports) != len(set(ports)) or any(not isinstance(p, int) or not 1024 <= p <= 65535 for p in ports):
            raise Refused("Invalid or overlapping ports")
        for other in (self.root / "environments").glob("*/environment.json"):
            record = read_json(other)
            if record["id"] == name or record.get("state") == "deleted":
                continue
            if set(ports).intersection(record["ports"].values()):
                raise Refused("Another environment owns one of these ports")
            if record["database"]["name"] == value["database"]["name"]:
                raise Refused("Another environment owns this database")
        return value

    def save(self, value: dict) -> None:
        write_json(self.manifest_path(value["id"]), value)

    def secrets(self, value: dict) -> dict:
        return read_json(contained(Path(value["root"]) / "secrets.json", self.root))

    def access_defaults(self) -> dict[str, str]:
        """Optional private access defaults; never replace infrastructure/session secrets."""
        path = contained(self.root / "access-defaults.json", self.root)
        if not path.exists():
            return {}
        value = read_json(path)
        if set(value) != {"admin_access", "settings_access"} or any(
            not isinstance(item, str) or len(item) < 8 or item != item.strip() for item in value.values()
        ):
            raise Refused("Access defaults require exactly two nonblank access credentials of at least 8 characters")
        return value

    def new_secrets(self) -> dict[str, str]:
        defaults = self.access_defaults()
        private = {key: secrets.token_urlsafe(40) for key in
                   ("app", "migrator", "redis_app", "redis_admin", "admin_access", "settings_access", "session")}
        return {**private, **defaults}

    def code(self, value: dict, *, clean: bool | None = None) -> Path:
        root = Path(value["code_root"]).resolve()
        if not (root / "backend/src/productflow_backend/config.py").is_file():
            raise Refused("Registered code root is incomplete")
        if git(root, "rev-parse", "HEAD") != value["source_sha"]:
            raise Refused("Code SHA changed; explicitly rebind/update the environment")
        branch = git(root, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
        if value["kind"] == "task" and branch != value["branch"]:
            raise Refused("Registered task branch changed; do not reuse another task's resources")
        if value["kind"] == "develop" and branch:
            raise Refused("Public runtime requires a detached immutable code snapshot")
        if git(root, "rev-parse", "--path-format=absolute", "--git-common-dir") != value["git_common"]:
            raise Refused("Code belongs to a different repository")
        if clean is True or (clean is None and value["kind"] == "develop"):
            if git(root, "status", "--porcelain", "--untracked-files=all"):
                raise Refused("Public runtime code must be clean")
        return root

    def audit(self, value: dict, event: str, **fields: Any) -> None:
        # Callers supply only operational IDs/counts; never configuration or subprocess output.
        write_json(self.root / "evidence" / value["id"] / f"{time.time_ns()}-{event}.json",
                   {"event": event, "environment": value["id"], "time": time.time(), **fields})
