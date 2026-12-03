"""Pinned, evidence-bound updates; no database restore and no background polling."""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import time
from pathlib import Path

from git_governance.checks import GitHub
from git_governance.policy import Refused, allowed_remote

from . import resources, services
from .state import Registry, digest, git, lock, read_json, write_json


def verify_receipt(registry: Registry, receipt: dict, api=None) -> dict:
    verify_signature(registry, receipt)
    api = api or GitHub(git_credential=True)
    binding = receipt.get("binding", {})
    if receipt.get("format") != 1 or receipt.get("rules_restored") is not True or binding.get("target") != "develop":
        raise Refused("Controlled merge receipt for develop is required")
    pr = api.get(f"/pulls/{binding.get('pr')}")
    if (not pr.get("merged") or pr["base"]["ref"] != "develop"
            or pr["head"]["sha"] != binding.get("head")
            or pr["head"]["ref"] != binding.get("source")
            or pr["merge_commit_sha"] != receipt.get("merged_sha")):
        raise Refused("Merge receipt no longer matches the actual PR")
    commit = api.get("/git/commits/" + receipt["merged_sha"])
    if [item["sha"] for item in commit["parents"]] != [binding["base"], binding["head"]]:
        raise Refused("Actual merge parents differ from the approved source/base")
    tested = api.get("/git/commits/" + binding["merge"])
    if commit["tree"]["sha"] != tested["tree"]["sha"]:
        raise Refused("Actual merge tree differs from the CI-tested tree")
    # Receipts are created only by the controlled merge command, after current promotion_report passed.
    # This is local operator evidence, not protection from a malicious same-account editor.
    if not receipt.get("promotion_report", {}).get("eligible_for_user_review"):
        raise Refused("Merge receipt lacks verified promotion evidence")
    return receipt


def sign_receipt(registry: Registry, receipt: dict) -> dict:
    value = {key: val for key, val in receipt.items() if key != "signature"}
    key = bytes.fromhex(read_json(registry.root / "cluster-secret.json")["receipt_key"])
    value["signature"] = hmac.new(key, json.dumps(value, sort_keys=True).encode(), hashlib.sha256).hexdigest()
    return value


def verify_signature(registry: Registry, receipt: dict) -> None:
    expected = sign_receipt(registry, receipt)["signature"]
    if not hmac.compare_digest(expected, receipt.get("signature", "")):
        raise Refused("Receipt was not recorded by this controlled runtime")


def enqueue(registry: Registry, value: dict, receipt: dict, evidence_path: Path | None = None) -> Path:
    if value["kind"] != "develop":
        raise Refused("Automatic updates target only registered public develop")
    path = Path(value["root"]) / "pending-update.json"
    with lock(Path(value["root"]) / "pending.lock"):
        if path.exists():
            previous = read_json(path)["receipt"]
            code = Path(value["code_root"])
            git(code, "fetch", "origin", receipt["merged_sha"])
            if git(code, "merge-base", previous["merged_sha"], receipt["merged_sha"]) != previous["merged_sha"]:
                raise Refused("Pending updates must be an approved fast-forward chain")
        write_json(path, {"receipt": receipt, "migration_evidence": str(evidence_path) if evidence_path else None})
    return path


def migration_approval(registry: Registry, old: dict, new: dict, evidence_path: Path | None) -> bool:
    before, after = resources.verify_database(registry, old), resources.migration_head(Path(new["code_root"]))
    if before == after:
        return True
    if evidence_path is None:
        raise Refused("Schema changes need reviewed, isolated migration/old-code compatibility evidence")
    evidence = read_json(evidence_path)
    expected = {
        "from_sha": old["source_sha"], "to_sha": new["source_sha"], "from_revision": before,
        "to_revision": after, "isolated_test_passed": True, "compatible": True, "deletes_business_data": False,
    }
    if any(evidence.get(key) != value for key, value in expected.items()):
        raise Refused("Migration evidence is incomplete, incompatible, destructive or bound to other commits")
    report = Path(evidence.get("test_report", ""))
    if not report.is_file() or digest(report) != evidence.get("test_report_sha256"):
        raise Refused("Migration test evidence is missing or changed")
    # Require a separately reviewed declaration, never infer compatibility from SQL names alone.
    if evidence.get("reviewed") is not True:
        raise Refused("Migration classification requires review")
    return True


def checkout_target(registry: Registry, old: dict, sha: str) -> dict:
    source = Path(old["code_root"])
    if not allowed_remote(git(source, "remote", "get-url", "origin")):
        raise Refused("Unexpected repository remote")
    git(source, "fetch", "origin", "develop")
    remote = git(source, "rev-parse", "origin/develop")
    if git(source, "merge-base", sha, remote) != sha:
        raise Refused("Target is not contained in current remote develop")
    if git(source, "merge-base", old["source_sha"], sha) != old["source_sha"]:
        raise Refused("Runtime update is not a forward develop update")
    target = registry.root / "code" / sha
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        git(source, "worktree", "add", "--detach", str(target), sha)
    new = copy.deepcopy(old)
    new.update(code_root=str(target), source_sha=sha, rebuildable=[])
    registry.code(new, clean=True)
    if "PF_RUNTIME_CONTRACT" not in (target / "backend/src/productflow_backend/config.py").read_text(encoding="utf-8"):
        raise Refused("Target source does not support explicit managed environment injection")
    new["image_sets"] = (target / "backend/src/productflow_backend/image_set_worker.py").is_file()
    return new


def record_deployment(registry: Registry, value: dict, running: dict, receipt: dict) -> Path:
    if (running.get("state") != "running" or running.get("source_sha") != value["source_sha"]
            or receipt["merged_sha"] != value["source_sha"]):
        raise Refused("Healthy runtime and controlled merge must identify the same public version")
    deployment = registry.root / "deployments" / (value["source_sha"] + ".json")
    write_json(deployment, {
        "format": 1, "environment": value["id"], "state": "healthy", "source_sha": value["source_sha"],
        "receipt": receipt, "run": running["run"],
        "database_revision": resources.verify_database(registry, value), "time": time.time(),
    })
    registry.audit(value, "updated", source_sha=value["source_sha"], deployment=str(deployment))
    return deployment


def update(registry: Registry, value: dict, receipt_path: Path, evidence_path: Path | None = None,
           *, api=None, wait_seconds: float = 600) -> dict:
    receipt = verify_receipt(registry, read_json(receipt_path), api)
    pending = enqueue(registry, value, receipt, evidence_path)
    try:
        with lock(Path(value["root"]) / "update.lock"), lock(Path(value["root"]) / "operation.lock"):
            value = registry.load(value["id"])
            result = None
            while pending.exists():
                deadline = time.monotonic() + wait_seconds
                while resources.busy(registry, value):
                    if time.monotonic() >= deadline:
                        registry.audit(value, "update_deferred", reason="busy", wait_seconds=wait_seconds)
                        return {"state": "deferred", "reason": "busy", "old_sha": value["source_sha"]}
                    time.sleep(min(1, max(0, deadline - time.monotonic())))
                # Final pending selection is locked. Requests arriving after this remain queued.
                with lock(Path(value["root"]) / "pending.lock"):
                    queued = read_json(pending)
                    chosen = verify_receipt(registry, queued["receipt"], api)
                    target = checkout_target(registry, value, chosen["merged_sha"])
                    compatible = migration_approval(registry, value, target, Path(queued["migration_evidence"])
                                                     if queued.get("migration_evidence") else None)
                    pinned = Path(value["root"]) / "active-update.json"
                    write_json(pinned, {"receipt": chosen, "old": value, "target": target, "phase": "preparing"})
                    pending.unlink()
                old = copy.deepcopy(value)
                old_revision = resources.verify_database(registry, old)
                # Install outside the live runtime; this must not change the old interpreter.
                target["python_root"] = str(registry.root / "interpreters" / target["source_sha"])
                try:
                    resources.prepare_dependencies(registry, target, persist=False)
                    # Coalesce again before backup/migration begins; subsequent updates remain queued.
                    with lock(Path(value["root"]) / "pending.lock"):
                        if pending.exists():
                            pinned.unlink()
                            continue
                    services.request_stop(registry, old)
                    if resources.busy(registry, old):
                        raise Refused("Accepted work appeared during graceful stop")
                    saved = resources.backup(registry, old)
                    write_json(pinned, {"receipt": chosen, "old": old, "target": target,
                                        "phase": "migrating", "backup": str(saved)})
                    resources.migrate(registry, target, approved=True)
                    registry.save(target)
                    running = services.start(registry, target)
                    deployment = record_deployment(registry, target, running, chosen)
                    result = read_json(deployment)
                    pinned.unlink()
                    value = target
                    auto_cleanup(registry, deployment, api=api)
                except Exception as exc:
                    try:
                        revision = resources.verify_database(registry, old)
                    except Exception:
                        revision = None
                    current = services.status(registry, old)
                    restored = current["state"] == "running" and current.get("source_sha") == old["source_sha"]
                    safe = revision == old_revision or (compatible and revision == resources.migration_head(
                        Path(target["code_root"])))
                    if not restored and revision is not None and safe:
                        try:
                            services.request_stop(registry, target)
                            registry.save(old)
                            # An explicit compatibility receipt can authorize old code on a newer schema.
                            old["compatible_revision"] = revision
                            registry.save(old)
                            restored = services.start(registry, old)["state"] == "running"
                        except Exception:
                            restored = False
                    registry.audit(old, "update_failed", error=type(exc).__name__, old_service_restored=restored)
                    raise
            return result or services.status(registry, value)
    except Refused as exc:
        if "holds this lock" in str(exc):
            return {"state": "queued", "target": receipt["merged_sha"]}
        raise


def auto_cleanup(registry: Registry, deployment: Path, *, api=None) -> None:
    from .cleanup import cleanup
    for path in (registry.root / "environments").glob("*/environment.json"):
        task = read_json(path)
        if task.get("kind") != "task" or task.get("state") != "registered" or not task.get("merged_pr"):
            continue
        try:
            cleanup(registry, task, deployment, api=api, git_credential=True)
        except Exception as exc:
            registry.audit(task, "cleanup_needs_attention", error=type(exc).__name__)
