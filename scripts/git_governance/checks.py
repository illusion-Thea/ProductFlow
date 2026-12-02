"""Read-only promotion evidence. Passing checks never authorizes a merge."""

import hashlib
import json
import os
import re
import subprocess
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .policy import CHECKS, REPOSITORY, WORKFLOW, Refused, check_source


class GitHub:
    def __init__(self, *, git_credential: bool = False):
        token = os.environ.get("GITHUB_TOKEN", "")
        if git_credential:
            result = subprocess.run(
                ["git", "credential", "fill"], input=f"protocol=https\nhost=github.com\npath={REPOSITORY}.git\n\n",
                text=True, capture_output=True, check=False,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"},
            )
            fields = dict(row.split("=", 1) for row in result.stdout.splitlines() if "=" in row)
            token = fields.get("password", "")
            if result.returncode or not token:
                raise Refused("No available Git credential for the owned repository")
        self.headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                        "User-Agent": "ProductFlow-governance"}
        if token:
            self.headers["Authorization"] = "Bearer " + token

    def get(self, suffix: str):
        request = Request(f"https://api.github.com/repos/{REPOSITORY}{suffix}", headers=self.headers)
        try:
            with urlopen(request, timeout=30) as response:
                return json.load(response)
        except HTTPError as exc:
            raise Refused(f"GitHub read failed with HTTP {exc.code}; no promotion evidence") from None

    def pages(self, suffix: str, key: str) -> list:
        collected = []
        for page in range(1, 101):
            value = self.get(suffix + ("&" if "?" in suffix else "?") + f"per_page=100&page={page}")
            rows = value[key]
            collected.extend(rows)
            if len(rows) < 100:
                return collected
        raise Refused("API pagination exceeded limit; evidence incomplete")


def identity(pr: dict) -> tuple:
    return (pr["number"], pr["head"]["sha"], pr["head"]["ref"], pr["base"]["sha"], pr["base"]["ref"],
            pr.get("merge_commit_sha"), pr["state"], pr.get("draft"))


def event_marker(pr: dict) -> str:
    return (f"PR {pr['number']} | {pr['head']['sha']} | {pr['base']['ref']} | "
            f"{pr['base']['sha']} | {pr.get('merge_commit_sha')}")


def validate_run(pr: dict, run: dict, jobs: list[dict], checks: list[dict]) -> int:
    """Reject missing/skipped/stale/spoofed checks, including a retargeted PR."""
    check_source(pr)
    if pr.get("state") != "open" or pr.get("draft") or pr.get("mergeable") is not True:
        raise Refused("PR must be open, ready and mergeable; refresh if GitHub is still computing")
    if (run.get("path") != WORKFLOW or run.get("event") != "pull_request" or
            run.get("head_sha") != pr["head"]["sha"] or run.get("head_branch") != pr["head"]["ref"] or
            run.get("repository", {}).get("full_name", "").casefold() != REPOSITORY.casefold()):
        raise Refused("Workflow provenance or source SHA does not match PR")
    associated = [item for item in run.get("pull_requests", []) if item.get("number") == pr["number"]]
    if len(associated) != 1 or any(associated[0][side].get("sha") != pr[side]["sha"] for side in ("head", "base")):
        raise Refused("Workflow did not test this PR's current source and target commits")
    if run.get("status") != "completed" or run.get("conclusion") != "success":
        raise Refused("Latest workflow run has not succeeded")
    observed_apps = set()
    for name in CHECKS:
        matching = [job for job in jobs if job.get("name") == name]
        if len(matching) != 1 or matching[0].get("status") != "completed" or matching[0].get("conclusion") != "success":
            raise Refused(f"Missing or unsuccessful job: {name}")
        job = matching[0]
        if name == "Source policy" and not any(
            step.get("name") == event_marker(pr) and step.get("conclusion") == "success"
            for step in job.get("steps", [])
        ):
            raise Refused("Workflow event did not bind this PR/head/base/merge commit")
        matching_checks = [check for check in checks if check.get("id") == job.get("check_run_id")]
        if len(matching_checks) != 1:
            raise Refused(f"Missing check provenance: {name}")
        check = matching_checks[0]
        if (check.get("name") != name or check.get("app", {}).get("slug") != "github-actions" or
                not isinstance(check.get("app", {}).get("id"), int) or
                check.get("check_suite", {}).get("id") != run.get("check_suite_id") or
                check.get("head_sha") != pr["head"]["sha"] or check.get("conclusion") != "success"):
            raise Refused(f"Unexpected check origin: {name}")
        observed_apps.add(check["app"]["id"])
    if len(observed_apps) != 1:
        raise Refused("Checks came from multiple apps")
    return observed_apps.pop()


def governance_tree(api: GitHub, sha: str) -> dict:
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise Refused("Governance verification requires an immutable full commit SHA")
    tree = api.get(f"/git/trees/{sha}?recursive=1")
    if not isinstance(tree, dict) or tree.get("truncated") is not False or not isinstance(tree.get("tree"), list):
        raise Refused("Cannot verify incomplete or truncated governance tree")
    paths = {}
    seen = set()
    for entry in tree["tree"]:
        if not isinstance(entry, dict) or any(
            not isinstance(entry.get(key), str) for key in ("path", "mode", "type", "sha")
        ):
            raise Refused("Incomplete tree entry; no promotion evidence")
        path = entry["path"]
        valid_kinds = {("100644", "blob"), ("100755", "blob"), ("120000", "blob"),
                       ("040000", "tree"), ("160000", "commit")}
        if (not path or path in seen or (entry["mode"], entry["type"]) not in valid_kinds or
                not re.fullmatch(r"[0-9a-f]{40}", entry["sha"])):
            raise Refused("Ambiguous tree entry; no promotion evidence")
        seen.add(path)
        if path in {WORKFLOW, "scripts/governance.py", "scripts/environment.py", "scripts/runtime_service.py",
                    "scripts/verification_process_tree.py", "Run-ProductFlow.ps1"} or path.startswith(
            ("scripts/git_governance/", "tests/governance/", "scripts/runtime_env/", "tests/runtime_env/")
        ):
            paths[path] = (entry["mode"], entry["type"], entry["sha"])
    if WORKFLOW not in paths or "scripts/git_governance/policy.py" not in paths:
        raise Refused("Reviewed commit is missing the governance workflow/policy")
    return paths


def promotion_report(api: GitHub, number: int, trusted_commit: str) -> dict:
    if not re.fullmatch(r"[0-9a-f]{40}", trusted_commit):
        raise Refused("Supply the full SHA of the separately reviewed governance source")
    pr = api.get(f"/pulls/{number}")
    check_source(pr)
    merge_sha = pr.get("merge_commit_sha")
    if not isinstance(merge_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", merge_sha):
        raise Refused("PR has no immutable merge commit to verify")
    trusted = governance_tree(api, trusted_commit)
    if trusted != governance_tree(api, pr["head"]["sha"]):
        raise Refused("PR changes the reviewed governance/CI source; review a new trust anchor explicitly")
    runs = api.pages(f"/actions/runs?event=pull_request&head_sha={pr['head']['sha']}", "workflow_runs")
    candidates = [run for run in runs if run.get("path") == WORKFLOW and
                  any(item.get("number") == number for item in run.get("pull_requests", []))]
    if not candidates:
        raise Refused("No PR-triggered governance workflow exists for the current head")
    # GitHub run.pull_requests can list multiple PRs for one head. Bind the actual
    # event via a step name generated by the reviewed workflow's event expressions.
    for candidate in sorted(candidates, key=lambda item: item["id"], reverse=True):
        run = api.get(f"/actions/runs/{candidate['id']}")
        jobs = api.pages(f"/actions/runs/{run['id']}/jobs?filter=latest", "jobs")
        markers = [step.get("name", "") for job in jobs if job.get("name") == "Source policy"
                   for step in job.get("steps", []) if step.get("name", "").startswith("PR ")]
        if not markers:
            raise Refused("Latest associated run has no event binding yet; wait or rerun")
        if any(marker.startswith(f"PR {number} | ") for marker in markers):
            break
    else:
        raise Refused("No workflow was triggered by this PR")
    checks = []
    for job in jobs:
        # Workflow jobs expose check_run_url, not a portable check_run_id field.
        url = job.get("check_run_url", "")
        prefix = f"https://api.github.com/repos/{REPOSITORY}/check-runs/"
        if not url.startswith(prefix) or not url[len(prefix):].isdigit():
            raise Refused("Unexpected check-run URL")
        job["check_run_id"] = int(url[len(prefix):])
        checks.append(api.get("/check-runs/" + url[len(prefix):]))
    app_id = validate_run(pr, run, jobs, checks)
    # The PR workflow runs from its synthetic merge tree, which can acquire
    # governance changes from the base even when the source matches the anchor.
    # validate_run first binds this SHA to the successful workflow event marker.
    if trusted != governance_tree(api, merge_sha):
        raise Refused("CI merge version changes the reviewed governance/CI source; review and rerun")
    refreshed = api.get(f"/pulls/{number}")
    if identity(pr) != identity(refreshed):
        raise Refused("PR source/target changed during verification; repeat and obtain new approval")
    binding = {"pr": number, "head": pr["head"]["sha"], "source": pr["head"]["ref"],
               "base": pr["base"]["sha"], "target": pr["base"]["ref"], "merge": pr["merge_commit_sha"],
               "run_id": run["id"], "run_attempt": run.get("run_attempt", 1), "trusted_commit": trusted_commit}
    return {"eligible_for_user_review": True, "approval_required": True, "binding": binding,
            "binding_sha256": hashlib.sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest(),
            "checks": list(CHECKS), "integration_id": app_id, "pr_url": pr["html_url"], "run_url": run["html_url"],
            "notice": "No rules changed or merge performed. User must approve this exact PR/source/base/target."}
