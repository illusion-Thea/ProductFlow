import copy
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

# ruff: noqa: E402
from git_governance.policy import CHECKS, Refused
from runtime_env.promotion import controlled_merge, unlock_payload
from runtime_env.state import digest, lock, read_json, write_json
from runtime_env.updates import enqueue, migration_approval, record_deployment, sign_receipt, update, verify_receipt
from support import fixture


def ruleset():
    return {"id": 1, "target": "branch", "name": "develop", "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/develop"], "exclude": []}},
            "rules": [{"type": kind} for kind in ("update", "deletion", "non_fast_forward")] + [
                {"type": "pull_request", "parameters": {"required_approving_review_count": 1,
                                                          "require_last_push_approval": True}},
                {"type": "required_status_checks", "parameters": {
                    "required_status_checks": [{"context": name, "integration_id": 42} for name in CHECKS]}}]}


class Updates(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.registry, self.value, self.code = fixture(Path(self.temp.name))
        self.value["kind"] = "develop"
        self.registry.save(self.value)
        self.binding = {"pr": 7, "source": "feat/task", "head": "a" * 40, "base": "b" * 40,
                        "target": "develop", "merge": "c" * 40, "trusted_commit": "a" * 40,
                        "run_id": 10, "run_attempt": 1}
        self.report = {"binding": self.binding, "binding_sha256": "reviewed-binding", "integration_id": 42,
                       "eligible_for_user_review": True}
        self.receipt = sign_receipt(self.registry, {"format": 1, "binding": self.binding, "merged_sha": "d" * 40,
                                                    "rules_restored": True, "promotion_report": self.report})
        self.path = self.registry.root / "receipt.json"
        write_json(self.path, self.receipt)

    def receipt_api(self, *, tree="tree", parents=None):
        binding = self.binding
        values = {
            "/pulls/7": {"merged": True, "base": {"ref": "develop"},
                         "head": {"sha": binding["head"], "ref": binding["source"]},
                         "merge_commit_sha": self.receipt["merged_sha"]},
            "/git/commits/" + self.receipt["merged_sha"]: {
                "parents": [{"sha": sha} for sha in (parents or [binding["base"], binding["head"]])],
                "tree": {"sha": tree}},
            "/git/commits/" + binding["merge"]: {"tree": {"sha": "tree"}},
        }
        return type("Api", (), {"get": lambda _, path: values[path]})()

    def test_real_merge_must_match_approved_parents_and_tested_tree(self):
        verify_receipt(self.registry, self.receipt, self.receipt_api())
        for api in (self.receipt_api(tree="other"), self.receipt_api(parents=["e" * 40, "a" * 40])):
            with self.assertRaises(Refused):
                verify_receipt(self.registry, self.receipt, api)

    def test_altered_receipt_is_rejected_before_network(self):
        self.receipt["merged_sha"] = "e" * 40
        with self.assertRaisesRegex(Refused, "Receipt"):
            verify_receipt(self.registry, self.receipt, object())

    def test_deployment_binds_health_and_receipt_to_the_running_code(self):
        value = {**self.value, "source_sha": self.receipt["merged_sha"]}
        running = {"state": "running", "source_sha": value["source_sha"], "run": "healthy-run"}
        with patch("runtime_env.updates.resources.verify_database", return_value="verified-revision"):
            path = record_deployment(self.registry, value, running, self.receipt)
            self.assertEqual(read_json(path)["run"], "healthy-run")
            self.assertEqual(read_json(path)["database_revision"], "verified-revision")
            for changed in ({**running, "source_sha": "e" * 40}, {**running, "state": "needs_attention"}):
                with self.assertRaises(Refused):
                    record_deployment(self.registry, value, changed, self.receipt)
            with self.assertRaises(Refused):
                record_deployment(self.registry, value, running, {**self.receipt, "merged_sha": "f" * 40})

    def test_migration_requires_bound_non_destructive_evidence(self):
        report = self.registry.root / "migration-test.txt"
        report.write_text("validated old-code compatibility and row preservation")
        new = {**self.value, "source_sha": "d" * 40}
        evidence = {"from_sha": self.value["source_sha"], "to_sha": new["source_sha"],
                    "from_revision": "old", "to_revision": "new", "isolated_test_passed": True,
                    "compatible": True, "deletes_business_data": False, "reviewed": True,
                    "test_report": str(report), "test_report_sha256": digest(report)}
        path = self.registry.root / "migration.json"
        with patch("runtime_env.updates.resources.verify_database", return_value="old"), \
                patch("runtime_env.updates.resources.migration_head", return_value="new"):
            with self.assertRaises(Refused):
                migration_approval(self.registry, self.value, new, None)
            write_json(path, evidence)
            self.assertTrue(migration_approval(self.registry, self.value, new, path))
            for key, bad in (("compatible", False), ("deletes_business_data", True),
                             ("reviewed", False), ("to_sha", "e" * 40), ("test_report_sha256", "altered")):
                write_json(path, {**evidence, key: bad})
                with self.subTest(key=key), self.assertRaises(Refused):
                    migration_approval(self.registry, self.value, new, path)

    def test_busy_update_times_out_without_stopping_old_services(self):
        with patch("runtime_env.updates.verify_receipt", return_value=self.receipt), \
                patch("runtime_env.updates.resources.busy", return_value=1), \
                patch("runtime_env.updates.services.request_stop") as stop:
            result = update(self.registry, self.value, self.path, wait_seconds=0)
        self.assertEqual(result["state"], "deferred")
        stop.assert_not_called()
        self.assertEqual(read_json(Path(self.value["root"]) / "pending-update.json")["receipt"], self.receipt)

    def test_waiting_update_reloads_the_current_public_version(self):
        self.registry.save({**self.value, "source_sha": "e" * 40})
        with patch("runtime_env.updates.verify_receipt", return_value=self.receipt), \
                patch("runtime_env.updates.resources.busy", return_value=1):
            result = update(self.registry, self.value, self.path, wait_seconds=0)
        self.assertEqual(result["old_sha"], "e" * 40)

    def test_pending_updates_coalesce_and_keep_their_own_migration_evidence(self):
        path = enqueue(self.registry, self.value, self.receipt, Path("first-evidence.json"))
        later = {**self.receipt, "merged_sha": "e" * 40}
        with patch("runtime_env.updates.git", return_value=self.receipt["merged_sha"]):
            enqueue(self.registry, self.value, later, Path("second-evidence.json"))
        queued = read_json(path)
        self.assertEqual(queued["receipt"]["merged_sha"], "e" * 40)
        self.assertEqual(queued["migration_evidence"], "second-evidence.json")
        with patch("runtime_env.updates.git", return_value="f" * 40), self.assertRaises(Refused):
            enqueue(self.registry, self.value, self.receipt)
        self.assertEqual(read_json(path), queued)

    def test_backup_precedes_migration_and_compatible_failure_restores_only_code(self):
        events = []
        new = {**self.value, "source_sha": "d" * 40}
        with ExitStack() as stack:
            for name, replacement in {
                "verify_receipt": lambda *args: self.receipt,
                "checkout_target": lambda *args: new,
                "migration_approval": lambda *args: True,
                "resources.busy": lambda *args: 0,
                "resources.verify_database": lambda *args: "old",
                "resources.prepare_dependencies": lambda *args, **kwargs: events.append("prepare"),
                "resources.backup": lambda *args: events.append("backup") or self.registry.root / "backup.dump",
                "services.request_stop": lambda *args: events.append("stop"),
                "services.status": lambda *args: {"state": "stopped"},
                "services.start": lambda *args: events.append("restore_code") or {"state": "running"},
            }.items():
                stack.enter_context(patch("runtime_env.updates." + name, replacement))

            def fail_migration(*args, **kwargs):
                events.append("migration")
                raise Refused("injected migration failure")

            stack.enter_context(patch("runtime_env.updates.resources.migrate", fail_migration))
            with self.assertRaises(Refused):
                update(self.registry, self.value, self.path)
        self.assertLess(events.index("backup"), events.index("migration"))
        self.assertIn("restore_code", events)
        self.assertEqual(self.registry.load("task")["source_sha"], self.value["source_sha"])

    def test_rules_cannot_unlock_multiple_targets_or_untrusted_checks(self):
        for change in ("target", "app"):
            rules = ruleset()
            if change == "target":
                rules["conditions"]["ref_name"]["include"].append("refs/heads/main")
            else:
                rules["rules"][-1]["parameters"]["required_status_checks"][0]["integration_id"] = 1
            with self.assertRaises(Refused):
                unlock_payload(rules, "develop", 42)

    def test_merge_failure_always_restores_target_freeze(self):
        rules, writes = ruleset(), []
        base = self.binding["base"]

        class Api:
            def get(self, path):
                return {"object": {"sha": base}} if path.startswith("/git/ref/") else rules

            def write(self, method, path, payload):
                writes.append(copy.deepcopy(payload))
                if path.endswith("/merge"):
                    raise Refused("injected ambiguous merge failure")
                return payload

        approval = self.registry.root / "approval.json"
        write_json(approval, {"user_approved": True, "binding": self.binding,
                              "binding_sha256": "reviewed-binding", "ruleset_id": 1})
        with patch("runtime_env.promotion.promotion_report", return_value=self.report), self.assertRaises(Refused):
            controlled_merge(self.registry, "task", approval, api=Api())
        self.assertNotIn("update", [rule["type"] for rule in writes[0]["rules"]])
        self.assertIn("update", [rule["type"] for rule in writes[-1]["rules"]])
        self.assertFalse((self.registry.root / "receipts").exists())

    def test_promotion_lock_is_released_before_waiting_for_runtime_update(self):
        rules, base, merged = ruleset(), self.binding["base"], self.receipt["merged_sha"]

        class Api:
            target = base

            def get(self, path):
                return {"object": {"sha": self.target}} if path.startswith("/git/ref/") else rules

            def write(self, method, path, payload):
                if path.endswith("/merge"):
                    self.target = merged
                    return {"merged": True, "sha": merged}
                return payload

        def delayed_update(*args, **kwargs):
            with lock(self.registry.root / "promotion.lock"):
                return {"state": "queued"}

        approval = self.registry.root / "approval.json"
        write_json(approval, {"user_approved": True, "binding": self.binding,
                              "binding_sha256": "reviewed-binding", "ruleset_id": 1})
        with patch("runtime_env.promotion.promotion_report", return_value=self.report), \
                patch("runtime_env.promotion.update", delayed_update):
            self.assertEqual(controlled_merge(self.registry, "task", approval, api=Api()), {"state": "queued"})


if __name__ == "__main__":
    unittest.main()
