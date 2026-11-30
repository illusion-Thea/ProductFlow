"""Usage: python scripts/governance.py --help (Python >=3.12, no third-party modules)."""

# ruff: noqa: E402 -- disable bytecode before importing repository-local modules.

import argparse
import json
import sys
from pathlib import Path

# Read-only preflight must not create ignored __pycache__ in the worktree.
sys.dont_write_bytecode = True

from git_governance.checks import GitHub, promotion_report
from git_governance.hooks import main as hook_main
from git_governance.install import default_python, doctor, install
from git_governance.operations import operate, resume_rebase, start_task
from git_governance.policy import Refused, check_source
from git_governance.repository import Repository


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    sub = parser.add_subparsers(dest="action", required=True)
    setup = sub.add_parser("install", help="Install reviewed hooks; preserve prior configuration")
    setup.add_argument("--python", type=Path, default=default_python())
    sub.add_parser("doctor", help="Fail closed if installation, paths, Python or policy differ")
    for step in ("continue", "skip", "abort"):
        sub.add_parser("rebase-" + step, help="Recheck drafts and record evidence before the next rebase step")
    for action in ("reset", "merge", "rebase", "rename", "delete"):
        command = sub.add_parser(action)
        command.add_argument("target")
        if action == "rename":
            command.add_argument("--source")
        if action == "rebase":
            command.add_argument("--interactive", action="store_true")
    start = sub.add_parser("start-task")
    start.add_argument("branch")
    start.add_argument("worktree", type=Path)
    source = sub.add_parser("source-check")
    source.add_argument("event", type=Path, help="GitHub pull_request event JSON")
    evidence = sub.add_parser("promotion-report", help="Read-only latest PR/check provenance; never merges")
    evidence.add_argument("number", type=int)
    evidence.add_argument("--trusted-commit", required=True)
    evidence.add_argument("--git-credential", action="store_true")
    evidence.add_argument("--output", type=Path, required=True, help="Private local JSON evidence path")
    hook = sub.add_parser("hook")
    hook.add_argument("args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        if args.action == "hook":
            return hook_main(args.args)
        if args.action == "source-check":
            event = json.loads(args.event.read_text(encoding="utf-8"))
            check_source(event.get("pull_request", {}))
            print("PR source policy passed")
            return 0
        if args.action == "promotion-report":
            report = promotion_report(GitHub(git_credential=args.git_credential), args.number, args.trusted_commit)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
            print(json.dumps(report, indent=2))
            return 0
        repo = Repository(args.repo)
        if args.action == "install":
            result = install(repo, args.python)
            result = {"installed": result["install"], "python": result["python"]}
        elif args.action == "doctor":
            result = doctor(repo)
        elif args.action == "start-task":
            result = start_task(repo, args.branch, args.worktree)
        elif args.action.startswith("rebase-"):
            result = resume_rebase(repo, args.action.removeprefix("rebase-"))
        else:
            result = operate(repo, args.action, args.target, source=getattr(args, "source", None),
                             interactive=getattr(args, "interactive", False))
        print(json.dumps(result, indent=2))
        return 0
    except (Refused, OSError, ValueError) as exc:
        print(f"ProductFlow governance: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
