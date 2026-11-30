"""Preflighted task operations and private, byte-preserving recovery evidence."""

import json
import os
import uuid
from contextlib import contextmanager
from pathlib import Path

from .install import doctor
from .policy import Refused, require_task
from .recovery import require_no_ignored, state, write_verified
from .repository import Repository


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
            if parent.is_symlink() or parent.is_junction() or (parent.exists() and not parent.is_dir()):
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


def require_unpublished_range(repo: Repository, target: str, head: str) -> None:
    """Reject any affected original commit reachable from a known remote tip.

    Shared target ancestors are not rewritten. Upstream configuration alone is
    not publication evidence, nor is the absence of a remote ref proof of privacy.
    """
    if repo.text("rev-parse", "--is-shallow-repository") != "false":
        raise Refused("Cannot determine the complete rebase range in a shallow repository")
    affected = set(repo.text("rev-list", f"{target}..{head}").splitlines())
    tips = set(repo.text("for-each-ref", "--format=%(objectname)", "refs/remotes/").splitlines())
    if not affected or not tips:
        return
    history = repo.run("rev-list", "--stdin", input_data=("\n".join([*sorted(tips), "^" + target]) + "\n").encode())
    published = affected.intersection(history.stdout.decode("ascii").splitlines())
    if published:
        raise Refused("Rebase range includes known published commits; separate history-rewrite approval required: "
                      + ", ".join(sorted(published)))


def recorded_run(repo: Repository, arguments: list[str]) -> dict:
    before = state(repo)
    evidence = repo.local / "recovery" / uuid.uuid4().hex
    evidence.mkdir(parents=True)
    write_verified(evidence / "before.json", before)
    # Bundle keeps deleted/rewritten task commits reachable even after ordinary reflog expiry.
    repo.run("bundle", "create", str(evidence / "refs.bundle"), "--all")
    repo.run("bundle", "verify", str(evidence / "refs.bundle"))
    if state(repo) != before:
        raise Refused(f"Repository changed during backup; operation refused. Evidence: {evidence}")
    result = repo.run(*arguments, check=False)
    paused = repo.path("rebase-merge").exists() or repo.path("rebase-apply").exists()
    report = {"arguments": arguments, "returncode": result.returncode, "evidence": str(evidence),
              "status": "paused" if paused else "failed" if result.returncode else "completed"}
    try:
        write_verified(evidence / "after.json", state(repo))
    except (OSError, Refused) as exc:
        report["after_evidence_error"] = str(exc)
        write_verified(evidence / "operation.json", report)
        raise Refused(f"Git ran but after-evidence failed; inspect current state. Evidence: {evidence}") from exc
    write_verified(evidence / "operation.json", report)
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
            require_no_ignored(repo)
            arguments = []  # Build from the same fixed target/range checked under the operation lock.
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
        if repo.branch() != current:
            raise Refused("Current branch changed before execution; repeat the operation")
        if action == "rebase":
            head, commit = repo.commit("HEAD"), repo.commit(target)
            require_unpublished_range(repo, commit, head)
            arguments = ["rebase", "--merge", "--no-fork-point", "--no-update-refs", "--no-rebase-merges",
                         "--no-autostash", *(["-i"] if interactive else []), commit]
        if action in {"reset", "merge", "rebase"}:
            clean(repo, commit)
        if action != "rebase":
            return recorded_run(repo, arguments)
        session = repo.path("productflow-governance-rebase.json")
        if session.exists():
            raise Refused("Previous governed rebase record remains; inspect it before starting another")
        write_verified(session, {"branch": current, "original": head, "onto": commit})
        try:
            return recorded_run(repo, arguments)
        finally:
            if not repo.path("rebase-merge").exists():
                session.unlink()


def resume_rebase(repo: Repository, action: str) -> dict:
    if action not in {"continue", "skip", "abort"}:
        raise Refused("Unsupported rebase continuation")
    doctor(repo)
    with operation_lock(repo):
        session_path = repo.path("productflow-governance-rebase.json")
        try:
            session = json.loads(session_path.read_text(encoding="utf-8"))
            branch, original, onto = (session[key] for key in ("branch", "original", "onto"))
            require_task(branch)
            directory = repo.path("rebase-merge")
            expected = {"head-name": "refs/heads/" + branch, "orig-head": original, "onto": onto}
            if not directory.is_dir() or repo.path("rebase-apply").exists():
                raise Refused("No supported merge-backend rebase is paused")
            if any((directory / name).read_text(encoding="utf-8").strip() != value
                   for name, value in expected.items()) or repo.commit("refs/heads/" + branch) != original:
                raise Refused("Rebase state differs from the recorded original branch/commits")
        except (OSError, KeyError, ValueError, TypeError) as exc:
            raise Refused("Missing/invalid governed rebase session; inspect raw Git state before recovery") from exc
        require_no_ignored(repo)
        if repo.run("ls-files", "--others", "--exclude-standard", "-z").stdout:
            raise Refused("Preserve untracked drafts before continuing, skipping or aborting rebase")
        if any(row and (row[0].islower() or row[0] == "S") for row in repo.text("ls-files", "-v").splitlines()):
            raise Refused("Clear hidden index flags before continuing rebase")
        if action != "abort":
            require_unpublished_range(repo, onto, original)
            require_unpublished_range(repo, onto, repo.commit("HEAD"))
        try:
            return recorded_run(repo, ["-c", "rebase.updateRefs=false", "-c", "rebase.autoStash=false",
                                       "rebase", "--" + action])
        finally:
            if not directory.exists():
                session_path.unlink()


def start_task(repo: Repository, name: str, destination: Path) -> dict:
    require_task(name)
    repo.validate_name(name)
    doctor(repo)
    destination = destination.absolute()
    if destination.exists() or repo.branch_exists(name):
        raise Refused("Task branch and worktree path must both be new")
    with operation_lock(repo):
        repo.run("fetch", "--no-tags", "origin", "refs/heads/main:refs/remotes/origin/main")
        baseline = repo.commit("refs/remotes/origin/main")
        remote = repo.text("ls-remote", "--exit-code", "origin", "refs/heads/main").split()
        if not remote or remote[0] != baseline:
            raise Refused("Remote main moved during verification; retry")
        repo.run("worktree", "add", "--no-track", "-b", name, str(destination), baseline)
    return {"branch": name, "worktree": str(destination), "base": baseline,
            "next": "Read AGENTS.md and .trellis/spec in the new worktree before editing"}
