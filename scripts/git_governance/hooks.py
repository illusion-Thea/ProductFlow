"""Defence in depth only: Git hooks cannot make a whole Git command atomic."""

import re
import sys
from pathlib import Path

from .policy import Refused, allowed_remote, protected_ref, require_task
from .repository import Repository


def rebase_task(repo: Repository) -> str:
    """Recognize Git's interactive edit stop, scoped to the current worktree."""
    state = repo.path("rebase-merge")
    if not state.is_dir() or not (state / "interactive").is_file():
        raise Refused("Detached HEAD is not an interactive rebase edit")
    try:
        def read(name: str) -> str:
            return (state / name).read_text(encoding="utf-8").strip()
        ref, original, stopped = read("head-name"), read("orig-head"), read("stopped-sha")
        if not ref.startswith("refs/heads/"):
            raise Refused("Rebase has no original task branch")
        branch = ref[11:]
        require_task(branch)
        if repo.commit(ref) != original or repo.commit("REBASE_HEAD") != stopped:
            raise Refused("Rebase provenance no longer matches original task ref")
        repo.commit(read("onto"))
        done = [row for row in read("done").splitlines() if row and not row.startswith("#")]
        if not done or not re.match(r"^(edit|e) " + re.escape(stopped) + r"(?: |$)", done[-1]):
            raise Refused("Rebase is not paused at an edit instruction")
        if repo.run("diff", "--name-only", "--diff-filter=U").stdout:
            raise Refused("Resolve rebase conflicts before committing")
        return branch
    except (OSError, UnicodeError) as exc:
        raise Refused("Incomplete rebase edit state") from exc


def run_hook(event: str, arguments: list[str], rows: str) -> None:
    if event == "reference-transaction":
        if arguments != ["prepared"]:
            return
        for row in rows.splitlines():
            fields = row.split()
            if len(fields) != 3:
                raise Refused("Malformed reference transaction")
            old, new, ref = fields
            if protected_ref(ref) and (old != new or set(new) == {"0"}):
                raise Refused(f"Frozen reference: {ref}")
        return
    if event == "pre-push":
        if len(arguments) != 2 or not allowed_remote(arguments[1]):
            raise Refused("Push destination is not the owned repository")
        for row in rows.splitlines():
            fields = row.split()
            if len(fields) != 4 or not fields[2].startswith("refs/heads/"):
                raise Refused("Only task branch pushes are supported")
            require_task(fields[2][11:])
        return
    if event not in {"pre-commit", "pre-merge-commit", "pre-applypatch", "pre-rebase"}:
        raise Refused("Unknown hook event")
    repo = Repository(Path.cwd())
    branch = arguments[1] if event == "pre-rebase" and len(arguments) > 1 else repo.branch()
    if not branch and event == "pre-commit":
        branch = rebase_task(repo)
    require_task(branch.removeprefix("refs/heads/"))


def main(arguments: list[str]) -> int:
    try:
        if not arguments:
            raise Refused("Missing hook event")
        rows = sys.stdin.read() if arguments[0] in {"pre-push", "reference-transaction"} else ""
        run_hook(arguments[0], arguments[1:], rows)
        return 0
    except Refused as exc:
        print(f"ProductFlow governance: {exc}", file=sys.stderr)
        return 1
