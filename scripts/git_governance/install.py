"""Install generated hooks in the common Git directory, with a local manifest."""

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from .policy import EVENTS, Refused, allowed_remote
from .repository import Repository

SOURCE = Path(__file__).resolve().parent


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def runtime_ok(python: Path) -> bool:
    try:
        return subprocess.run(
            [str(python), "-I", "-c", "import sys; sys.exit(sys.version_info < (3,12))"],
            capture_output=True, timeout=15, check=False,
        ).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def install(repo: Repository, python: Path) -> dict:
    python = python.absolute()
    if not runtime_ok(python):
        raise Refused("Use an available Python >=3.12; the application virtualenv is not required")
    if not allowed_remote(repo.text("remote", "get-url", "origin")):
        raise Refused("origin must be the owned repository before installation")
    # Versioned directories avoid replacing a running hook. Preserve previous installs/config.
    destination = repo.local / "installs" / uuid.uuid4().hex
    hooks, lib = destination / "hooks", destination / "git_governance"
    hooks.mkdir(parents=True)
    lib.mkdir()
    for source in SOURCE.glob("*.py"):
        shutil.copyfile(source, lib / source.name)
    runner = destination / "hook.py"
    runner.write_text("from git_governance.hooks import main\nimport sys\nraise SystemExit(main(sys.argv[1:]))\n",
                      encoding="utf-8", newline="\n")
    hashes = {}
    for event in EVENTS:
        path = hooks / event
        path.write_text(
            f'#!/bin/sh\nexec {shlex.quote(python.as_posix())} {shlex.quote(runner.as_posix())} {event} "$@"\n',
            encoding="utf-8", newline="\n",
        )
        path.chmod(0o755)
    for path in destination.rglob("*"):
        if path.is_file():
            hashes[path.relative_to(destination).as_posix()] = digest(path)
    manifest = {
        "install": str(destination), "python": str(python), "hooks": str(hooks), "hashes": hashes,
        "previous_hooks": repo.text("config", "--get", "core.hooksPath", check=False),
        "previous_push_default": repo.text("config", "--get", "push.default", check=False),
        "previous_maintenance_pack_refs": repo.text("config", "--get", "maintenance.pack-refs.enabled", check=False),
        "previous_gc_pack_refs": repo.text("config", "--get", "gc.packRefs", check=False),
        "source_hashes": {p.name: digest(p) for p in SOURCE.glob("*.py")},
    }
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    repo.run("config", "--local", "core.hooksPath", hooks.as_posix())
    repo.run("config", "--local", "push.default", "nothing")
    # Loose-ref pruning can look like a protected deletion to reference-transaction.
    # Keep object maintenance available; don't infer permission to delete refs from
    # the existence of an identical packed ref (real deletes have that state too).
    repo.run("config", "--local", "maintenance.pack-refs.enabled", "false")
    repo.run("config", "--local", "gc.packRefs", "false")
    temporary = repo.local / "installed.new.json"
    temporary.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    os.replace(temporary, repo.local / "installed.json")
    doctor(repo)
    return manifest


def doctor(repo: Repository) -> dict:
    try:
        manifest = json.loads((repo.local / "installed.json").read_text(encoding="utf-8"))
        destination = Path(manifest["install"])
        if not destination.is_relative_to(repo.local):
            raise Refused("Installation belongs to an old checkout path; reinstall")
        if repo.text("config", "--get", "core.hooksPath") != Path(manifest["hooks"]).as_posix():
            raise Refused("core.hooksPath changed; reinstall")
        for relative, expected in manifest["hashes"].items():
            path = destination / relative
            if not path.is_file() or digest(path) != expected:
                raise Refused(f"Missing or changed installed file: {relative}; reinstall")
        for event in EVENTS:
            if not os.access(destination / "hooks" / event, os.X_OK):
                raise Refused(f"Hook is not executable: {event}")
        if not runtime_ok(Path(manifest["python"])):
            raise Refused("Installed Python is missing/broken; reinstall with a stable Python >=3.12")
        if manifest["source_hashes"] != {p.name: digest(p) for p in SOURCE.glob("*.py")}:
            raise Refused("Checked-out governance source differs from installation; review and reinstall")
        if repo.text("config", "--get", "push.default") != "nothing":
            raise Refused("push.default must be nothing")
        for key in ("maintenance.pack-refs.enabled", "gc.packRefs"):
            if repo.text("config", "--bool", "--get", key) != "false":
                raise Refused(f"{key} must be false while protected-reference hooks are installed")
        if not allowed_remote(repo.text("remote", "get-url", "origin")):
            raise Refused("origin is not the owned repository")
        if not allowed_remote(repo.text("remote", "get-url", "--push", "origin")):
            raise Refused("origin push URL is not the owned repository")
        return {"healthy": True, "root": str(repo.root), "branch": repo.branch(), "python": manifest["python"]}
    except (OSError, ValueError, KeyError) as exc:
        raise Refused("Governance installation is missing/invalid; run install from reviewed source") from exc


def default_python() -> Path:
    return Path(sys.executable)
