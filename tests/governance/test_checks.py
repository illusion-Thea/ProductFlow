import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from git_governance.checks import event_marker, validate_run  # noqa: E402
from git_governance.policy import CHECKS, REPOSITORY, WORKFLOW, Refused, allowed_remote, check_source  # noqa: E402


def pull_request(source="chore/governance", target="develop"):
    return {"number": 7, "state": "open", "draft": False, "mergeable": True, "merge_commit_sha": "c" * 40,
            "head": {"ref": source, "sha": "a" * 40, "repo": {"full_name": REPOSITORY}},
            "base": {"ref": target, "sha": "b" * 40, "repo": {"full_name": REPOSITORY}}}


class SourceTests(unittest.TestCase):
    def test_all_allowed_sources(self):
        tasks = [(prefix + "example", "develop") for prefix in ("feat/", "fix/", "chore/", "docs/", "wip/")]
        for source, target in tasks + [
            ("develop", "test"), ("test", "main"), ("main", "production")
        ]:
            with self.subTest(source=source, target=target):
                check_source(pull_request(source, target))

    def test_all_protected_targets_reject_wrong_sources(self):
        for target in ("develop", "test", "main", "production"):
            for source in ("main", "test", "develop", "production", "feat/new", "unknown", "feat/"):
                if (source == "feat/new" and target == "develop") or (source, target) in {
                    ("develop", "test"), ("test", "main"), ("main", "production")
                }:
                    continue
                with self.subTest(source=source, target=target), self.assertRaises(Refused):
                    check_source(pull_request(source, target))

    def test_fork_and_incomplete_identity_rejected(self):
        for side in ("head", "base"):
            pr = pull_request()
            pr[side]["repo"]["full_name"] = "other/ProductFlow"
            with self.assertRaises(Refused):
                check_source(pr)
            pr[side]["repo"] = None
            with self.assertRaises(Refused):
                check_source(pr)

    def test_remote_identity(self):
        for url in ("https://github.com/illusion-Thea/ProductFlow.git", "git@github.com:illusion-Thea/ProductFlow.git",
                    "ssh://git@github.com/illusion-Thea/ProductFlow.git"):
            self.assertTrue(allowed_remote(url))
        for url in ("https://github.com/yuqie6/ProductFlow.git", "https://github.com.evil.invalid/illusion-Thea/ProductFlow",
                    "https://secret@github.com/illusion-Thea/ProductFlow", "file:///tmp/repo", "https://github.com:bad/x"):
            self.assertFalse(allowed_remote(url))


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.pr = pull_request()
        self.run = {"id": 9, "path": WORKFLOW, "event": "pull_request", "head_sha": "a" * 40,
                    "head_branch": "chore/governance", "repository": {"full_name": REPOSITORY},
                    "status": "completed", "conclusion": "success", "check_suite_id": 81,
                    "pull_requests": [{"number": 7, "head": {"sha": "a" * 40}, "base": {"sha": "b" * 40}}]}
        self.jobs = [{"name": name, "check_run_id": i, "status": "completed", "conclusion": "success"}
                     for i, name in enumerate(CHECKS)]
        self.jobs[0]["steps"] = [{"name": event_marker(self.pr), "conclusion": "success"}]
        self.checks = [{"id": i, "name": name, "app": {"slug": "github-actions", "id": 123},
                       "head_sha": "a" * 40, "check_suite": {"id": 81}, "conclusion": "success"}
                      for i, name in enumerate(CHECKS)]

    def test_success_still_only_returns_observed_app(self):
        self.assertEqual(validate_run(self.pr, self.run, self.jobs, self.checks), 123)

    def test_missing_failed_skipped_or_duplicate_jobs_rejected(self):
        for name in CHECKS:
            for outcome in ("failure", "skipped", "cancelled", "neutral", None):
                jobs = copy.deepcopy(self.jobs)
                next(job for job in jobs if job["name"] == name)["conclusion"] = outcome
                with self.subTest(name=name, outcome=outcome), self.assertRaises(Refused):
                    validate_run(self.pr, self.run, jobs, self.checks)
        for jobs in (self.jobs[1:], self.jobs + [self.jobs[0]]):
            with self.assertRaises(Refused):
                validate_run(self.pr, self.run, jobs, self.checks)

    def test_changed_head_base_target_and_pending_run_rejected(self):
        for side in ("head", "base"):
            pr = copy.deepcopy(self.pr)
            pr[side]["sha"] = "c" * 40
            with self.assertRaises(Refused):
                validate_run(pr, self.run, self.jobs, self.checks)
        for field, value in (("event", "push"), ("path", ".github/workflows/fake.yml"),
                             ("status", "in_progress"), ("conclusion", "failure"), ("pull_requests", [])):
            run = copy.deepcopy(self.run)
            run[field] = value
            with self.assertRaises(Refused):
                validate_run(self.pr, run, self.jobs, self.checks)
        self.pr["base"]["ref"] = "test"
        with self.assertRaises(Refused):
            validate_run(self.pr, self.run, self.jobs, self.checks)

    def test_check_spoof_or_stale_suite_rejected(self):
        for field, value in (("app", {"slug": "other", "id": 123}), ("check_suite", {"id": 82}),
                             ("head_sha", "c" * 40), ("name", "forged"), ("conclusion", "failure")):
            checks = copy.deepcopy(self.checks)
            checks[0][field] = value
            with self.assertRaises(Refused):
                validate_run(self.pr, self.run, self.jobs, checks)
        with self.assertRaises(Refused):
            validate_run(self.pr, self.run, self.jobs, self.checks[1:])

    def test_same_head_different_pr_or_merge_event_cannot_be_reused(self):
        for key, value in (("number", 8), ("merge_commit_sha", "d" * 40)):
            pr = copy.deepcopy(self.pr)
            pr[key] = value
            run = copy.deepcopy(self.run)
            run["pull_requests"].append({"number": 8, "head": {"sha": "a" * 40}, "base": {"sha": "b" * 40}})
            with self.assertRaisesRegex(Refused, "event did not bind"):
                validate_run(pr, run, self.jobs, self.checks)


if __name__ == "__main__":
    unittest.main()
