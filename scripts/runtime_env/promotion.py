"""One explicitly approved PR merge followed by runtime update, with freeze restoration."""
from __future__ import annotations

import copy
import hashlib
import json
import time
from pathlib import Path
from urllib.request import Request, urlopen

from git_governance.checks import GitHub, governance_tree, promotion_report, validate_run
from git_governance.policy import CHECKS, REPOSITORY, Refused

from .state import Registry, lock, read_json, write_json
from .updates import sign_receipt, update, verify_receipt


class WriteGitHub(GitHub):
    def write(self, method: str, suffix: str, payload: dict) -> dict:
        request = Request(f"https://api.github.com/repos/{REPOSITORY}{suffix}",
                          headers={**self.headers, "Content-Type": "application/json"},
                          data=json.dumps(payload).encode(), method=method)
        with urlopen(request, timeout=30) as response:
            return json.load(response)


def editable_ruleset(value: dict) -> dict:
    return {key: copy.deepcopy(value[key]) for key in
            ("name", "target", "enforcement", "conditions", "rules", "bypass_actors") if key in value}


def unlock_payload(original: dict, target: str, app_id: int, *, separate_freeze: bool = False) -> dict:
    value = editable_ruleset(original)
    names = value.get("conditions", {}).get("ref_name", {})
    if (value.get("target") != "branch" or value.get("enforcement") != "active"
            or names.get("include") != ["refs/heads/" + target] or names.get("exclude")):
        raise Refused("Ruleset must apply exclusively to the approved target")
    kinds = {rule["type"] for rule in value["rules"]}
    required = {"deletion", "non_fast_forward", "pull_request", "required_status_checks"}
    if not separate_freeze:
        required.add("update")
    if not required <= kinds:
        raise Refused("Required branch protections/freeze are missing")
    status = next(rule["parameters"] for rule in value["rules"] if rule["type"] == "required_status_checks")
    checks = {check["context"]: check.get("integration_id") for check in status["required_status_checks"]}
    if any(checks.get(name) != app_id for name in CHECKS):
        raise Refused("Required checks are not bound to the verified GitHub Actions integration")
    value["rules"] = [rule for rule in value["rules"] if rule["type"] != "update"]
    for rule in value["rules"]:
        if rule["type"] == "pull_request":
            rule["parameters"]["required_approving_review_count"] = 0
            rule["parameters"]["require_last_push_approval"] = False
    return value


def unlock_freeze_payload(original: dict, target: str) -> dict:
    value = editable_ruleset(original)
    names = value.get("conditions", {}).get("ref_name", {})
    ref = "refs/heads/" + target
    supported = {"refs/heads/" + name for name in ("main", "release", "develop")}
    if (value.get("target") != "branch" or value.get("enforcement") != "active"
            or value.get("rules") != [{"type": "update"}]
            or not set(names.get("include", [])) <= supported or ref not in names.get("include", [])
            or not set(names.get("exclude", [])) <= supported or ref in names.get("exclude", [])):
        raise Refused("Separate freeze must explicitly cover the approved target and remain active")
    remaining = [name for name in names["include"] if name != ref]
    if not remaining:
        raise Refused("Separate freeze must retain at least one other explicit branch")
    # GitHub rejects an identical pattern in include and exclude. Narrow only the explicit include list.
    names["include"] = remaining
    return value


def promotion_rules(api, approval: dict, app_id: int) -> list[tuple[dict, dict]]:
    rules = api.get(f"/rulesets/{approval['ruleset_id']}")
    separate = approval.get("freeze_ruleset_id")
    changes = [(rules, unlock_payload(rules, "develop", app_id, separate_freeze=bool(separate)))]
    if separate:
        if separate == rules["id"]:
            raise Refused("Separate freeze and protection must be different rulesets")
        freeze = api.get(f"/rulesets/{separate}")
        changes.append((freeze, unlock_freeze_payload(freeze, "develop")))
    return changes


def restore_rules(api, changes: list[tuple[dict, dict]], evidence: Path) -> None:
    errors = []
    # Restore the separate freeze first; attempt all restorations even after a network failure.
    for original, _ in reversed(changes):
        try:
            api.write("PUT", f"/rulesets/{original['id']}", editable_ruleset(original))
            restored = api.get(f"/rulesets/{original['id']}")
            write_json(evidence / f"after-rules-{original['id']}.json", restored)
            if editable_ruleset(restored) != editable_ruleset(original):
                raise Refused("Restored rules differ")
        except Exception as exc:
            errors.append({"ruleset": original["id"], "error": type(exc).__name__})
    if errors:
        write_json(evidence / "restoration-errors.json", {"errors": errors})
        raise Refused("Branch protection/freeze restoration could not be verified; operator attention required")


def controlled_merge(registry: Registry, environment: str, approval_path: Path, *, api=None,
                     bootstrap: bool = False) -> dict:
    """The approval artifact is supplied only AFTER the user approves its exact binding."""
    api = api or WriteGitHub(git_credential=True)
    value = None if bootstrap and environment == "dev" and not registry.manifest_path("dev").exists() else (
        registry.load(environment))
    if value and value["kind"] != "develop":
        raise Refused("Controlled runtime promotion supports only develop")
    approval = read_json(approval_path)
    if approval.get("user_approved") is not True:
        raise Refused("Explicit approval of this exact PR/source/base is required")
    binding = approval.get("binding", {})
    if binding.get("target") != "develop":
        raise Refused("release/main promotions retain their separate approval procedure")
    with lock(registry.root / "promotion.lock"):
        report = promotion_report(api, binding["pr"], binding["trusted_commit"])
        if report["binding"] != binding or report["binding_sha256"] != approval.get("binding_sha256"):
            raise Refused("PR/check/source/base changed since approval; obtain approval for a fresh report")
        changes = promotion_rules(api, approval, report["integration_id"])
        evidence = registry.root / "promotions" / str(time.time_ns())
        write_json(evidence / "approval.json", approval)
        for original, payload in changes:
            write_json(evidence / f"before-rules-{original['id']}.json", original)
            write_json(evidence / f"proposed-rules-{original['id']}.json", payload)
        merge = None
        try:
            if api.get("/git/ref/heads/develop")["object"]["sha"] != binding["base"]:
                raise Refused("Target advanced after approval")
            for original, payload in changes:
                api.write("PUT", f"/rulesets/{original['id']}", payload)
            # Revalidate after unlock; restoration runs on every failure, including ambiguous HTTP timeouts.
            if api.get("/git/ref/heads/develop")["object"]["sha"] != binding["base"]:
                raise Refused("Target advanced during the unlock window")
            merge = api.write("PUT", f"/pulls/{binding['pr']}/merge",
                              {"sha": binding["head"], "merge_method": "merge"})
            write_json(evidence / "merge-result.json", merge)
            if merge.get("merged") is not True:
                raise Refused("Merge did not complete")
        finally:
            # A failed restoration is surfaced; never continue to deployment under an open freeze.
            restore_rules(api, changes, evidence)
        if api.get("/git/ref/heads/develop")["object"]["sha"] != merge["sha"]:
            raise Refused("Actual target differs from this merge")
        receipt = sign_receipt(registry, {
            "format": 1, "binding": binding, "merged_sha": merge["sha"], "rules_restored": True,
            "promotion_report": report, "time": time.time(),
        })
        path = registry.root / "receipts" / (merge["sha"] + ".json")
        write_json(path, receipt)
        for manifest in (registry.root / "environments").glob("*/environment.json"):
            task = read_json(manifest)
            if (task.get("kind") == "task" and task.get("state") != "deleted"
                    and task["branch"] == binding["source"]):
                task["merged_pr"], task["merged_head"] = binding["pr"], binding["head"]
                registry.save(task)
        if value is None:
            return {"state": "merged_first_cutover_required", "receipt": str(path), "source_sha": merge["sha"]}
    # The freeze is restored and the receipt persisted. Allow later approved merges while this update waits.
    return update(registry, value, path, Path(approval["migration_evidence"])
                  if approval.get("migration_evidence") else None, api=api)


def sync_merged(registry: Registry, value: dict, approval_path: Path, *, api=None) -> dict:
    """Explicit sync for a web merge; replay the approved CI evidence against actual merge parents/tree."""
    api = api or WriteGitHub(git_credential=True)
    approval = read_json(approval_path)
    if approval.get("user_approved") is not True:
        raise Refused("The exact approved PR/source/base binding is required")
    binding = approval["binding"]
    if hashlib.sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest() != approval.get("binding_sha256"):
        raise Refused("Approval binding changed since review")
    pr = api.get(f"/pulls/{binding['pr']}")
    if not pr.get("merged") or binding["target"] != "develop":
        raise Refused("Explicit sync requires an already merged develop PR")
    # Reconstruct the pre-merge event identity, then validate its real workflow and check runs.
    historical = copy.deepcopy(pr)
    historical.update(state="open", draft=False, mergeable=True, merge_commit_sha=binding["merge"])
    historical["base"]["sha"] = binding["base"]
    run = api.get(f"/actions/runs/{binding['run_id']}")
    if run.get("run_attempt", 1) != binding["run_attempt"]:
        raise Refused("Workflow attempt changed since approval")
    jobs = api.pages(f"/actions/runs/{binding['run_id']}/jobs?filter=latest", "jobs")
    checks = []
    for job in jobs:
        prefix = f"https://api.github.com/repos/{REPOSITORY}/check-runs/"
        url = job.get("check_run_url", "")
        if not url.startswith(prefix) or not url[len(prefix):].isdigit():
            raise Refused("Unexpected check-run source")
        job["check_run_id"] = int(url[len(prefix):])
        checks.append(api.get("/check-runs/" + url[len(prefix):]))
    app = validate_run(historical, run, jobs, checks)
    trusted = governance_tree(api, binding["trusted_commit"])
    if any(governance_tree(api, sha) != trusted for sha in (binding["head"], binding["merge"])):
        raise Refused("Reviewed governance tree changed")
    promotion_rules(api, approval, app)  # Read-only validation: the freeze must already be restored.
    receipt = sign_receipt(registry, {"format": 1, "binding": binding, "merged_sha": pr["merge_commit_sha"],
                                     "rules_restored": True, "promotion_report": {"eligible_for_user_review": True},
                                     "origin": "explicit_sync", "time": time.time()})
    verify_receipt(registry, receipt, api)
    path = registry.root / "receipts" / (receipt["merged_sha"] + ".json")
    write_json(path, receipt)
    for manifest in (registry.root / "environments").glob("*/environment.json"):
        task = read_json(manifest)
        if task.get("kind") == "task" and task.get("state") == "registered" and task["branch"] == binding["source"]:
            task["merged_pr"], task["merged_head"] = binding["pr"], binding["head"]
            registry.save(task)
    return update(registry, value, path, Path(approval["migration_evidence"])
                  if approval.get("migration_evidence") else None, api=api)
