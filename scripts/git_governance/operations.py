"""Preflighted task operations and private, byte-preserving recovery evidence."""

import base64
import json
import os
import stat
import uuid
from contextlib import contextmanager
from pathlib import Path

from .install import doctor
from .policy import Refused, require_task
from .repository import Repository


def file_record(path: Path) -> dict:
    if path.is_symlink():
        return {"symlink": os.readlink(path)}
    if not path.exists():
        return {"missing": True}
    if not path.is_file():
        raise Refused(f"Cannot snapshot non-file {path}")
    return {"bytes": base64.b64encode(path.read_bytes()).decode("ascii"), "mode": stat.S_IMODE(path.stat().st_mode)}


def state(repo: Repository) -> dict:
    paths = repo.run("ls-files", "--cached", "--others", "--exclude-standard", "-z").stdout.split(b"\0")
    files = {}
    for raw in paths:
        if raw:
            name = raw.decode("utf-8", errors="surrogateescape")
            path = repo.root / name
            # Do not follow directory links into another checkout or storage directory.
            if not path.parent.resolve().is_relative_to(repo.root):
                raise Refused("Snapshot path escapes worktree")
            files[name] = file_record(path)
    logs = {}
    for label, directory in (("common", repo.common / "logs"), ("worktree", repo.path("logs"))):
        if directory.exists():
            for path in directory.rglob("*"):
                if path.is_file():
                    logs[label + "/" + path.relative_to(directory).as_posix()] = file_record(path)
    return {
        "root": str(repo.root), "files": files, "index": file_record(repo.path("index")),
        "head_file": file_record(repo.path("HEAD")), "head": repo.text("rev-parse", "HEAD"),
        "refs": repo.text("for-each-ref", "--format=%(refname) %(objectname) %(symref)"), "reflogs": logs,
    }


@contextmanager
def operation_lock(repo: Repository):
    repo.local.mkdir(parents=True, exist_ok=True)
    path = repo.local / "operation.lock"
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise Refused("Another governed operation is active; inspect stale lock before removing it") from exc
    try:
        os.write(descriptor, str(os.getpid()).encode())
        os.close(descriptor)
        yield
    finally:
        path.unlink()


def clean(repo: Repository, target: str) -> None:
    if repo.run("status", "--porcelain=v1", "--untracked-files=all").stdout:
        raise Refused("Save or commit drafts first: this operation requires a clean index and worktree")
    flags = repo.text("ls-files", "-v").splitlines()
    if any(row and (row[0].islower() or row[0] == "S") for row in flags):
        raise Refused("Clear assume-unchanged/skip-worktree flags before changing the tree")
    tracked = set(repo.run("ls-files", "-z").stdout.split(b"\0"))
    target_paths = repo.run("ls-tree", "-rz", "--name-only", target).stdout.split(b"\0")
    for raw in target_paths:
        if not raw or raw in tracked:
            continue
        path = repo.root / raw.decode("utf-8", errors="surrogateescape")
        if path.exists() or path.is_symlink():
            raise Refused("Target would overwrite an untracked/ignored path; preserve it first")
        for parent in path.parents:
            if parent == repo.root:
                break
            if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
                raise Refused("Target collides with an untracked/ignored parent path")
    for marker in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply"):
        if repo.path(marker).exists():
            raise Refused("Finish the current Git operation first")


def require_not_elsewhere(repo: Repository, branch: str) -> None:
    worktree = None
    for raw in repo.run("worktree", "list", "--porcelain", "-z").stdout.split(b"\0"):
        line = raw.decode("utf-8", errors="surrogateescape")
        if line.startswith("worktree "):
            worktree = Path(line[9:]).resolve()
        if line == "branch refs/heads/" + branch and worktree != repo.root:
            raise Refused("Task branch is checked out elsewhere; run the operation in that worktree")


def recorded_run(repo: Repository, arguments: list[str]) -> dict:
    before = state(repo)
    evidence = repo.local / "recovery" / uuid.uuid4().hex
    evidence.mkdir(parents=True)
    (evidence / "before.json").write_text(json.dumps(before, indent=2), encoding="utf-8")
    # Bundle keeps deleted/rewritten task commits reachable even after ordinary reflog expiry.
    repo.run("bundle", "create", str(evidence / "refs.bundle"), "--all")
    result = repo.run(*arguments, check=False)
    (evidence / "after.json").write_text(json.dumps(state(repo), indent=2), encoding="utf-8")
    report = {"arguments": arguments, "returncode": result.returncode, "evidence": str(evidence)}
    (evidence / "operation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    if result.returncode:
        raise Refused(f"Git failed; inspect state before recovery. Evidence: {evidence}\n"
                      + result.stderr.decode("utf-8", errors="replace"))
    return report


def operate(repo: Repository, action: str, target: str, *, source: str | None = None,
            interactive: bool = False) -> dict:
    """No arbitrary argument passthrough, force rename/delete or protected-ref sync."""
    current = repo.branch()
    if action in {"reset", "merge", "rebase"}:
        require_task(current)  # BEFORE invoking any mutating Git command or updating recovery refs.
        commit = repo.commit(target)
        if action == "rebase":
            # Published histories need a separately approved, supervised procedure.
            published = repo.text("for-each-ref", "--contains", repo.commit("HEAD"), "refs/remotes/")
            if published or repo.text("for-each-ref", "--format=%(upstream)", "refs/heads/" + current):
                raise Refused("Published/tracking task rebase requires separate history-rewrite approval")
            arguments = ["rebase", *( ["-i"] if interactive else [] ), commit]
        elif action == "reset":
            arguments = ["reset", "--hard", commit]
        else:
            arguments = ["merge", "--ff-only", commit]
    elif action == "rename":
        source = source or current
        require_task(source)
        require_task(target)
        repo.validate_name(source)
        repo.validate_name(target)
        if not repo.branch_exists(source) or repo.branch_exists(target):
            raise Refused("Rename requires an existing task source and an unused task target")
        require_not_elsewhere(repo, source)
        arguments = ["branch", "-m", source, target]
    elif action == "delete":
        require_task(target)
        repo.validate_name(target)
        if current == target or not repo.branch_exists(target):
            raise Refused("Cannot delete the checked-out or missing task branch")
        require_not_elsewhere(repo, target)
        arguments = ["branch", "-d", target]
    else:
        raise Refused("Unsupported operation")
    doctor(repo)
    with operation_lock(repo):
        if action in {"reset", "merge", "rebase"}:
            clean(repo, commit)
        return recorded_run(repo, arguments)


def start_task(repo: Repository, name: str, destination: Path) -> dict:
    require_task(name)
    repo.validate_name(name)
    doctor(repo)
    destination = destination.absolute()
    if destination.exists() or repo.branch_exists(name):
        raise Refused("Task branch and worktree path must both be new")
    with operation_lock(repo):
        repo.run("fetch", "--no-tags", "origin", "refs/heads/develop:refs/remotes/origin/develop")
        baseline = repo.commit("refs/remotes/origin/develop")
        remote = repo.text("ls-remote", "--exit-code", "origin", "refs/heads/develop").split()
        if not remote or remote[0] != baseline:
            raise Refused("Remote develop moved during verification; retry")
        repo.run("worktree", "add", "--no-track", "-b", name, str(destination), baseline)
    return {"branch": name, "worktree": str(destination), "base": baseline,
            "next": "Read AGENTS.md and .trellis/spec in the new worktree before editing"}
