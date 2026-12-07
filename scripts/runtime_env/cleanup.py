"""Reviewable, ownership-bound task cleanup. Unknown files stop before any deletion."""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

from git_governance.checks import GitHub
from git_governance.install import doctor
from git_governance.operations import operation_lock, require_not_elsewhere
from git_governance.policy import Refused, allowed_remote, require_task
from git_governance.repository import Repository

from . import resources, services
from .state import Registry, contained, digest, git, lock, read_json, system_environment, write_json
from .updates import verify_receipt

REBUILDABLE = {"web/node_modules", "web/dist", "backend/.venv", "backend/.pytest_cache",
               "backend/.ruff_cache", "backend/.mypy_cache", ".ruff_cache"}


def register_artifacts(registry: Registry, value: dict, evidence: list[str], rebuildable: list[str]) -> None:
    if value["kind"] != "task":
        raise Refused("Artifact registration is task-scoped")
    before = {key: value.get(key, []) for key in ("evidence_paths", "rebuildable")}
    value["evidence_paths"] = sorted(set(before["evidence_paths"] + evidence))
    value["rebuildable"] = sorted(set(before["rebuildable"] + rebuildable))
    validate_artifacts(value)
    registry.save(value)


def validate_artifacts(value: dict) -> list[Path]:
    code = Path(value["code_root"]).resolve()
    for relative in value.get("rebuildable", []):
        path = Path(relative)
        python_cache = path.name == "__pycache__" and path.parts[0] in {"backend", "scripts", "tests", ".trellis"}
        if relative not in REBUILDABLE and not python_cache:
            raise Refused("Unrecognized rebuildable artifact registration")
        if python_cache and (code / path).exists():
            if any(p.is_dir() or p.suffix != ".pyc" for p in (code / path).iterdir()):
                raise Refused("Python cache contains unknown files")
    paths = [Path(p) for p in value.get("rebuildable", []) + value.get("evidence_paths", [])]
    tracked = [Path(p) for p in git(code, "ls-files").splitlines()]
    for path in paths:
        contained(code / path, code)
        if ".git" in path.parts or path.is_absolute():
            raise Refused("Artifact cannot include Git metadata or absolute paths")
        if any(p == path or p.is_relative_to(path) for p in tracked):
            raise Refused("Tracked source cannot be registered as an expendable artifact")
    if any(a == b or a.is_relative_to(b) or b.is_relative_to(a)
           for i, a in enumerate(paths) for b in paths[i + 1:]):
        raise Refused("Artifact registrations overlap")
    return paths


def require_no_code_processes(code: Path) -> None:
    if Path(__file__).resolve().is_relative_to(code):
        raise Refused("Use the installed controller outside this task before deleting its worktree")
    if os.name == "nt":
        # Do not return command lines (which may contain credentials), only a count.
        script = ("$p=$env:PF_INSPECT_ROOT; $comparison=[StringComparison]::OrdinalIgnoreCase; "
                  "$n=@(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {"
                  "($_.ExecutablePath -and $_.ExecutablePath.IndexOf($p,$comparison) -ge 0) -or "
                  "($_.CommandLine -and $_.CommandLine.IndexOf($p,$comparison) -ge 0)}).Count; Write-Output $n")
        env = system_environment()
        env["PF_INSPECT_ROOT"] = str(code)
        powershell = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
                                env=env, capture_output=True, text=True, check=False, timeout=30,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode or not result.stdout.strip().isdigit() or int(result.stdout.strip()):
            raise Refused("A process references task code, or process inventory could not be verified")
    else:
        for process in Path("/proc").glob("[0-9]*"):
            try:
                command = (process / "cmdline").read_bytes()
                cwd = (process / "cwd").resolve()
                if str(code).encode() in command or cwd.is_relative_to(code):
                    raise Refused("A process references this task worktree")
            except FileNotFoundError:
                continue
            except PermissionError:
                if process.stat().st_uid == os.getuid():
                    raise Refused("Cannot inspect a same-user process") from None


def file_inventory(root: Path) -> dict[str, str]:
    result = {}
    for directory, directories, files in os.walk(root, followlinks=False):
        for name in [*directories, *files]:
            path = Path(directory) / name
            if path.is_symlink() or path.is_junction():
                raise Refused("Evidence/storage contains a link; inspect it before cleanup")
        for name in files:
            path = Path(directory) / name
            result[str(path.relative_to(root))] = digest(path)
    return result


def verify_clean_worktree(value: dict) -> list[Path]:
    code = Path(value["code_root"]).resolve()
    if git(code, "diff", "--name-only") or git(code, "diff", "--cached", "--name-only"):
        raise Refused("Task contains tracked or staged changes")
    if any(row and (row[0].islower() or row[0] == "S") for row in git(code, "ls-files", "-v").splitlines()):
        raise Refused("Hidden index flags prevent a reliable clean-tree check")
    for marker in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply"):
        gitdir = Path(git(code, "rev-parse", "--path-format=absolute", "--git-path", marker))
        if gitdir.exists():
            raise Refused("Task has an unfinished Git operation")
    evidence = value.get("evidence_paths", [])
    allowed = validate_artifacts(value)
    paths = set()
    for arguments in (("--others", "--exclude-standard"), ("--others", "--ignored", "--exclude-standard")):
        output = Repository(code).run("ls-files", *arguments, "-z").stdout
        paths.update(Path(p.decode("utf-8")) for p in output.split(b"\0") if p)
    # Empty ignored directories are not listed by ls-files; include them without traversing dependency caches.
    registered = [code / path for path in allowed]
    for directory, dirs, _ in os.walk(code, followlinks=False):
        for name in list(dirs):
            path = Path(directory) / name
            if path.name == ".git":
                dirs.remove(name)
                continue
            if path in registered:
                dirs.remove(name)
                continue
            if path.is_symlink() or path.is_junction():
                raise Refused("Unregistered link in task worktree")
            if not any(path.iterdir()):
                paths.add(path.relative_to(code))
    unknown = [p for p in paths if not any(p == owned or p.is_relative_to(owned) for owned in allowed)]
    if unknown:
        raise Refused("Unregistered ignored/untracked content prevents cleanup: " + str(sorted(map(str, unknown))[:5]))
    return [code / path for path in evidence]


def archive_evidence(value: dict, paths: list[Path], destination: Path) -> None:
    code = Path(value["code_root"]).resolve()
    for path in paths:
        contained(path, code)
        if not path.exists():
            continue
        target = destination / path.relative_to(code)
        target.parent.mkdir(parents=True, exist_ok=True)
        if path.is_dir():
            before = file_inventory(path)
            shutil.copytree(path, target)
            if before != file_inventory(target):
                raise Refused("Evidence copy failed verification")
        else:
            shutil.copy2(path, target)
            if digest(path) != digest(target):
                raise Refused("Evidence copy failed verification")


def cleanup(registry: Registry, value: dict, deployment_path: Path, *, api=None,
            git_credential: bool = False) -> dict:
    if value["kind"] != "task":
        raise Refused("Only newly registered task environments can be cleaned automatically")
    require_task(value["branch"])
    deployment = read_json(deployment_path)
    if deployment.get("state") != "healthy":
        raise Refused("A successful containing public deployment is required")
    api = api or GitHub(git_credential=git_credential)
    verify_receipt(registry, deployment["receipt"], api)
    if deployment["source_sha"] != deployment["receipt"]["merged_sha"]:
        raise Refused("Deployment and merge receipt differ")
    public = registry.load(deployment["environment"])
    public_status = services.status(registry, public)
    if (public["kind"] != "develop" or public_status["state"] != "running"
            or public["source_sha"] != deployment["source_sha"] or public_status["run"] != deployment["run"]):
        raise Refused("Containing public deployment is not currently verified running")
    if not value.get("merged_pr"):
        raise Refused("No recorded merged PR belongs to this task")
    pr = api.get(f"/pulls/{value['merged_pr']}")
    code = registry.code(value)
    head = git(code, "rev-parse", "HEAD")
    if (not pr.get("merged") or pr["base"]["ref"] != "develop" or pr["head"]["ref"] != value["branch"]
            or pr["head"]["sha"] != head or value.get("merged_head") != head):
        raise Refused("Task has unmerged/new commits or a different PR identity")
    if git(code, "merge-base", head, deployment["source_sha"]) != head:
        raise Refused("Task commit is not fully contained in the verified deployment")
    for path in (registry.root / "environments").glob("*/environment.json"):
        other = read_json(path)
        if other["id"] != value["id"] and other.get("state") != "deleted":
            if other["code_root"] == value["code_root"] or other.get("branch") == value["branch"]:
                raise Refused("Another environment references this task")
    if resources.busy(registry, value):
        raise Refused("Task has accepted work")
    repo = Repository(code)
    doctor(repo)
    require_not_elsewhere(repo, value["branch"])
    remote = git(code, "remote", "get-url", "origin")
    if not allowed_remote(remote):
        raise Refused("Task remote is not the governed repository")
    remote_ref = "refs/heads/" + value["branch"]
    remote_head = git(code, "ls-remote", "--exit-code", "origin", remote_ref).split()[0]
    if remote_head != head:
        raise Refused("Remote branch advanced or differs from merged task")
    evidence_paths = verify_clean_worktree(value)  # Before stopping or deleting any resource.
    # Public runtime is a separate detached worktree; perform ref operations from there after removal.
    public_repo = Repository(Path(public["code_root"]))
    with lock(Path(value["root"]) / "operation.lock"), operation_lock(repo):
        services.request_stop(registry, value)
        if services.status(registry, value)["state"] not in {"stopped"}:
            raise Refused("Task supervisor did not stop cleanly")
        require_no_code_processes(code)
        verify_clean_worktree(value)
        if git(code, "rev-parse", "HEAD") != head:
            raise Refused("Task moved during cleanup preflight")
        archive = registry.root / "evidence" / value["id"] / ("cleanup-" + str(time.time_ns()))
        archive.mkdir(parents=True)
        archive_evidence(value, evidence_paths, archive / "worktree")
        git(code, "bundle", "create", str(archive / "task.bundle"), "HEAD", remote_ref)
        git(code, "bundle", "verify", str(archive / "task.bundle"))
        shutil.copy2(repo.path("index"), archive / "index")
        write_json(archive / "git.json", {"refs": git(code, "show-ref"),
                                         "reflogs": git(code, "reflog", "show", "--all", "--format=%H %gs"),
                                         "index_sha256": digest(archive / "index")})
        write_json(archive / "before.json", {"environment": value, "deployment": deployment, "head": head})
        # Validate resolved deletion paths before the first irreversible operation.
        owned_root = contained(Path(value["root"]), registry.root)
        file_inventory(Path(value["storage"]))
        for relative in value.get("rebuildable", []):
            contained(code / relative, code)
        value["state"] = "deleting"
        registry.save(value)
        resources.drop_database(registry, value)
        # Database deletion is intentionally not forced; active/unowned clients block it.
        write_json(archive / "progress.json", {"database_deleted": True})
        for path in evidence_paths:
            if not path.exists():
                continue
            if path.is_dir():
                shutil.rmtree(contained(path, code))
            else:
                contained(path, code).unlink()
        for relative in value.get("rebuildable", []):
            path = contained(code / relative, code)
            if path.exists():
                shutil.rmtree(path)
        # Removing a worktree without --force is a final independent Git draft guard.
        git(public_repo.root, "worktree", "remove", str(code))
        # Lease protects against a remote push after the preflight read.
        git(public_repo.root, "push", f"--force-with-lease={remote_ref}:{head}", "origin", ":" + remote_ref)
        if git(public_repo.root, "rev-parse", remote_ref) != head:
            raise Refused("Local task branch changed; preserve it")
        git(public_repo.root, "branch", "-d", value["branch"])
        # State/metadata retained as a tombstone; all task secrets/data are separate from audit/log directories.
        for name in ("storage", "redis", ".venv"):
            path = contained(owned_root / name, owned_root)
            if path.exists():
                shutil.rmtree(path)
        (owned_root / "secrets.json").unlink(missing_ok=True)
        value["state"] = "deleted"
        registry.save(value)
        registry.audit(value, "cleaned", source_sha=head, archive=str(archive))
        return {"environment": value["id"], "state": "deleted", "archive": str(archive)}
