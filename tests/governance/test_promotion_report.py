"""Exercise the complete report, including every immutable tree GET and refresh."""

import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from git_governance.checks import event_marker, promotion_report  # noqa: E402
from git_governance.policy import CHECKS, REPOSITORY, WORKFLOW, Refused  # noqa: E402

ANCHOR, HEAD, BASE, MERGE = (character * 40 for character in "dabc")


class ReportAPI:
    def __init__(self):
        self.calls = []
        self.pr = {"number": 7, "state": "open", "draft": False, "mergeable": True, "merge_commit_sha": MERGE,
                   "html_url": f"https://github.com/{REPOSITORY}/pull/7",
                   "head": {"ref": "chore/governance", "sha": HEAD, "repo": {"full_name": REPOSITORY}},
                   "base": {"ref": "develop", "sha": BASE, "repo": {"full_name": REPOSITORY}}}
        self.refresh = None
        self.reads = 0
        self.run = {"id": 9, "run_attempt": 1, "path": WORKFLOW, "event": "pull_request", "head_sha": HEAD,
                    "head_branch": "chore/governance", "repository": {"full_name": REPOSITORY},
                    "status": "completed", "conclusion": "success", "check_suite_id": 81,
                    "pull_requests": [{"number": 7, "head": {"sha": HEAD}, "base": {"sha": BASE}}],
                    "html_url": f"https://github.com/{REPOSITORY}/actions/runs/9"}
        self.jobs = [{"name": name, "status": "completed", "conclusion": "success",
                      "check_run_url": f"https://api.github.com/repos/{REPOSITORY}/check-runs/{index}"}
                     for index, name in enumerate(CHECKS)]
        self.jobs[0]["steps"] = [{"name": event_marker(self.pr), "conclusion": "success"}]
        self.checks = [{"id": index, "name": name, "app": {"slug": "github-actions", "id": 123},
                        "head_sha": HEAD, "check_suite": {"id": 81}, "conclusion": "success"}
                       for index, name in enumerate(CHECKS)]
        tree = {"truncated": False, "tree": [
            {"path": path, "mode": "100644", "type": "blob", "sha": str(index) * 40}
            for index, path in enumerate((WORKFLOW, "scripts/governance.py", "scripts/git_governance/policy.py",
                                          "scripts/git_governance/checks.py", "tests/governance/test_checks.py"), 1)]}
        self.trees = {sha: copy.deepcopy(tree) for sha in (ANCHOR, HEAD, MERGE)}
        self.tree_error = False

    def get(self, suffix):
        self.calls.append(suffix)
        if suffix == "/pulls/7":
            self.reads += 1
            return copy.deepcopy(self.refresh if self.reads > 1 and self.refresh else self.pr)
        if suffix == "/actions/runs/9":
            return copy.deepcopy(self.run)
        if suffix.startswith("/git/trees/"):
            sha = suffix.removeprefix("/git/trees/").removesuffix("?recursive=1")
            if self.tree_error and sha == MERGE:
                raise Refused("GitHub read failed with HTTP 404; no promotion evidence")
            return copy.deepcopy(self.trees[sha])
        if suffix.startswith("/check-runs/"):
            return copy.deepcopy(self.checks[int(suffix.rsplit("/", 1)[1])])
        raise AssertionError(suffix)

    def pages(self, suffix, key):
        self.calls.append(suffix)
        if suffix == f"/actions/runs?event=pull_request&head_sha={HEAD}":
            return [copy.deepcopy(self.run)]
        if suffix == "/actions/runs/9/jobs?filter=latest":
            return copy.deepcopy(self.jobs)
        raise AssertionError((suffix, key))


class PromotionReportTests(unittest.TestCase):
    def test_success_fetches_anchor_source_and_actual_ci_merge(self):
        api = ReportAPI()
        report = promotion_report(api, 7, ANCHOR)
        self.assertTrue(report["eligible_for_user_review"])
        self.assertTrue(report["approval_required"])
        self.assertEqual(report["binding"]["merge"], MERGE)
        self.assertEqual([call for call in api.calls if call.startswith("/git/trees/")],
                         [f"/git/trees/{sha}?recursive=1" for sha in (ANCHOR, HEAD, MERGE)])
        self.assertEqual(api.reads, 2)

    def test_head_matches_but_each_governance_merge_file_drift_is_rejected(self):
        for index in range(5):
            api = ReportAPI()
            api.trees[MERGE]["tree"][index]["sha"] = "9" * 40
            with self.subTest(index=index), self.assertRaisesRegex(Refused, "CI merge"):
                promotion_report(api, 7, ANCHOR)

    def test_runtime_control_files_remain_in_the_reviewed_tree(self):
        paths = ("scripts/environment.py", "scripts/runtime_service.py", "scripts/verification_process_tree.py",
                 "Run-ProductFlow.ps1", "scripts/runtime_env/services.py", "tests/runtime_env/test_contracts.py")
        for path in paths:
            api = ReportAPI()
            api.trees[MERGE]["tree"].append({"path": path, "mode": "100644", "type": "blob", "sha": "9" * 40})
            with self.subTest(path=path), self.assertRaisesRegex(Refused, "CI merge"):
                promotion_report(api, 7, ANCHOR)

    def test_merge_mode_type_added_and_deleted_files_are_rejected(self):
        for mutation in ("mode", "type", "added", "deleted"):
            api = ReportAPI()
            entries = api.trees[MERGE]["tree"]
            if mutation == "mode":
                entries[3]["mode"] = "120000"
            elif mutation == "type":
                entries[3]["type"] = "commit"
            elif mutation == "added":
                entries.append({"path": "scripts/git_governance/new.py", "mode": "100644",
                                "type": "blob", "sha": "9" * 40})
            else:
                entries.pop()
            with self.subTest(mutation=mutation), self.assertRaises(Refused):
                promotion_report(api, 7, ANCHOR)

    def test_unreadable_or_truncated_merge_tree_is_not_eligible(self):
        for unavailable in (True, False):
            api = ReportAPI()
            api.tree_error = unavailable
            api.trees[MERGE]["truncated"] = not unavailable
            with self.subTest(unavailable=unavailable), self.assertRaises(Refused):
                promotion_report(api, 7, ANCHOR)

    def test_incomplete_merge_tree_data_is_explicitly_refused(self):
        for malformed in ({}, {"truncated": False}, {"truncated": False, "tree": None},
                          {"truncated": False, "tree": [{"path": WORKFLOW}]},
                          {"truncated": False, "tree": [None]}):
            api = ReportAPI()
            api.trees[MERGE] = malformed
            with self.subTest(malformed=malformed), self.assertRaises(Refused):
                promotion_report(api, 7, ANCHOR)
        for entry in ({"path": "web/src/unrelated.ts", "mode": "", "type": "", "sha": "9" * 40},
                      {"path": "", "mode": "100644", "type": "blob", "sha": "9" * 40}):
            api = ReportAPI()
            api.trees[MERGE]["tree"].append(entry)
            with self.subTest(entry=entry), self.assertRaises(Refused):
                promotion_report(api, 7, ANCHOR)

    def test_missing_or_invalid_merge_sha_never_becomes_tree_url(self):
        for value in (None, "", "HEAD", "a" * 39):
            api = ReportAPI()
            api.pr["merge_commit_sha"] = value
            with self.subTest(value=value), self.assertRaisesRegex(Refused, "immutable merge"):
                promotion_report(api, 7, ANCHOR)
            self.assertFalse(any(call.startswith("/git/trees/") for call in api.calls))
        api = ReportAPI()
        del api.pr["merge_commit_sha"]
        with self.assertRaisesRegex(Refused, "immutable merge"):
            promotion_report(api, 7, ANCHOR)

    def test_unrelated_business_merge_changes_do_not_change_governance_anchor(self):
        api = ReportAPI()
        api.trees[MERGE]["tree"].append({"path": "web/src/business.ts", "mode": "100644",
                                       "type": "blob", "sha": "9" * 40})
        self.assertTrue(promotion_report(api, 7, ANCHOR)["eligible_for_user_review"])

    def test_head_and_final_pr_refresh_still_fail_closed(self):
        api = ReportAPI()
        api.trees[HEAD]["tree"][0]["sha"] = "9" * 40
        with self.assertRaisesRegex(Refused, "PR changes"):
            promotion_report(api, 7, ANCHOR)
        for side in ("head", "base", "merge"):
            api = ReportAPI()
            api.refresh = copy.deepcopy(api.pr)
            if side == "merge":
                api.refresh["merge_commit_sha"] = "e" * 40
            else:
                api.refresh[side]["sha"] = "e" * 40
            with self.subTest(side=side), self.assertRaisesRegex(Refused, "changed during verification"):
                promotion_report(api, 7, ANCHOR)

    def test_old_ci_merge_marker_cannot_certify_current_merge_tree(self):
        api = ReportAPI()
        old = copy.deepcopy(api.pr)
        old["merge_commit_sha"] = "e" * 40
        api.jobs[0]["steps"][0]["name"] = event_marker(old)
        with self.assertRaisesRegex(Refused, "event did not bind"):
            promotion_report(api, 7, ANCHOR)


if __name__ == "__main__":
    unittest.main()
