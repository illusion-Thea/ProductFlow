"""ProductFlow local runtime: explicit registered resources, never ambient dotenv."""
# ruff: noqa: E402
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

from git_governance.policy import Refused
from runtime_env import resources, services
from runtime_env.state import Registry, git, lock, read_json


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-root", type=Path, required=True)
    sub = parser.add_subparsers(dest="action", required=True)
    setup = sub.add_parser("init")
    setup.add_argument("--tools", type=Path, required=True)
    sub.add_parser("dependencies")
    create = sub.add_parser("create")
    create.add_argument("environment")
    create.add_argument("--code-root", type=Path, required=True)
    controller = sub.add_parser("install-controller")
    controller.add_argument("--code-root", type=Path, required=True)
    artifacts = sub.add_parser("register-artifacts")
    artifacts.add_argument("environment")
    artifacts.add_argument("--evidence", action="append", default=[])
    artifacts.add_argument("--rebuildable", action="append", default=[])
    for action in ("prepare", "migrate", "status", "stop", "rebind", "_supervise"):
        command = sub.add_parser(action)
        command.add_argument("environment")
    start = sub.add_parser("start")
    start.add_argument("environment")
    start.add_argument("--foreground", action="store_true")
    sub.add_parser("list")
    update = sub.add_parser("update")
    update.add_argument("environment")
    update.add_argument("--receipt", type=Path, required=True)
    update.add_argument("--migration-evidence", type=Path)
    cleanup = sub.add_parser("cleanup")
    cleanup.add_argument("environment")
    cleanup.add_argument("--deployment", type=Path, required=True)
    cleanup.add_argument("--git-credential", action="store_true")
    merge = sub.add_parser("merge-approved")
    merge.add_argument("environment")
    merge.add_argument("--approval", type=Path, required=True)
    merge.add_argument("--bootstrap", action="store_true")
    sync = sub.add_parser("sync-merged")
    sync.add_argument("environment")
    sync.add_argument("--approval", type=Path, required=True)
    adopt = sub.add_parser("adopt-develop")
    adopt.add_argument("--source", type=Path, required=True, help="Private explicit legacy dev config")
    adopt.add_argument("--code-root", type=Path, required=True)
    adopt.add_argument("--source-stopped-evidence", type=Path, required=True)
    adopt.add_argument("--migration-evidence", type=Path)
    args = parser.parse_args()
    registry = Registry(args.state_root)
    try:
        if args.action == "init":
            resources.initialize(registry, read_json(args.tools))
            result = {"initialized": str(registry.root)}
        elif args.action == "dependencies":
            resources.start_cluster(registry)
            result = {"cluster": "ready"}
        elif args.action == "install-controller":
            from runtime_env.controller import install_controller
            result = install_controller(registry, args.code_root)
        elif args.action == "merge-approved":
            from runtime_env.promotion import controlled_merge
            result = controlled_merge(registry, args.environment, args.approval, bootstrap=args.bootstrap)
        elif args.action == "create":
            value = resources.register_task(registry, args.environment, args.code_root)
            result = services.status(registry, value)
        elif args.action == "list":
            result = []
            for path in (registry.root / "environments").glob("*/environment.json"):
                record = read_json(path)
                result.append(services.status(registry, registry.load(path.parent.name))
                              if record.get("state") == "registered" else
                              {"environment": record["id"], "state": record["state"]})
        elif args.action == "adopt-develop":
            from runtime_env.adoption import adopt_develop
            result = adopt_develop(registry, args.source, args.code_root, args.source_stopped_evidence,
                                   args.migration_evidence)
        else:
            value = registry.load(args.environment)
            if args.action == "_supervise":
                result = services.start(registry, value, foreground=True, startup_locked=True)
            elif args.action == "start":
                if args.foreground:
                    # The foreground supervisor owns service.lock; administrative commands still need operation.lock.
                    result = services.start(registry, value, foreground=True)
                else:
                    with lock(Path(value["root"]) / "operation.lock"):
                        result = services.start(registry, value)
            elif args.action == "status":
                result = services.status(registry, value)
            elif args.action == "stop":
                with lock(Path(value["root"]) / "operation.lock"):
                    result = services.request_stop(registry, value)
            elif args.action == "update":
                from runtime_env.updates import update
                result = update(registry, value, args.receipt, args.migration_evidence)
            elif args.action == "cleanup":
                from runtime_env.cleanup import cleanup
                result = cleanup(registry, value, args.deployment, git_credential=args.git_credential)
            elif args.action == "sync-merged":
                from runtime_env.promotion import sync_merged
                result = sync_merged(registry, value, args.approval)
            else:
                with lock(Path(value["root"]) / "operation.lock"):
                    if services.status(registry, value)["state"] != "stopped":
                        raise Refused("Stop this environment before changing its code or schema")
                    if args.action == "prepare":
                        resources.prepare_dependencies(registry, value)
                    elif args.action == "migrate":
                        resources.migrate(registry, value)
                    elif args.action == "rebind":
                        if value["kind"] != "task":
                            raise Refused("Public develop requires a verified merge/update receipt")
                        code = Path(value["code_root"])
                        if git(code, "symbolic-ref", "--short", "HEAD") != value["branch"]:
                            raise Refused("Task branch changed; do not swap environments")
                        value["source_sha"] = git(code, "rev-parse", "HEAD")
                        registry.save(value)
                    elif args.action == "register-artifacts":
                        from runtime_env.cleanup import register_artifacts
                        register_artifacts(registry, value, args.evidence, args.rebuildable)
                    result = services.status(registry, value)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (Refused, OSError, ValueError) as exc:
        from runtime_env.logs import redact
        print("ProductFlow runtime: " + redact(str(exc)), file=sys.stderr)
        return 1
    except Exception as exc:
        # Driver errors can include passwords/SQL payloads. Preserve only the type on the control terminal.
        print("ProductFlow runtime failed: " + type(exc).__name__ + "; inspect environment evidence", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
