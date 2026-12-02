import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from git_governance.policy import Refused  # noqa: E402
from runtime_env.promotion import controlled_merge, editable_ruleset, unlock_freeze_payload  # noqa: E402
from runtime_env.state import write_json  # noqa: E402
from support import fixture  # noqa: E402
from test_updates import ruleset  # noqa: E402


def shared_freeze():
    return {"id": 2, "name": "shared-freeze", "target": "branch", "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/develop", "refs/heads/release", "refs/heads/main"],
                                         "exclude": []}}, "rules": [{"type": "update"}]}


class SplitPromotionRules(unittest.TestCase):
    def test_only_approved_target_is_removed_from_active_shared_freeze(self):
        original = shared_freeze()
        payload = unlock_freeze_payload(original, "develop")
        expected = editable_ruleset(original)
        expected["conditions"]["ref_name"]["include"] = ["refs/heads/release", "refs/heads/main"]
        self.assertEqual(payload, expected)
        self.assertEqual(original["conditions"]["ref_name"]["include"],
                         ["refs/heads/develop", "refs/heads/release", "refs/heads/main"])
        self.assertEqual(original["conditions"]["ref_name"]["exclude"], [])

    def test_missing_inactive_or_already_unfrozen_target_is_rejected(self):
        changes = [
            {"enforcement": "disabled"},
            {"rules": [{"type": "deletion"}]},
            {"conditions": {"ref_name": {"include": ["~ALL"], "exclude": []}}},
            {"conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}}},
            {"conditions": {"ref_name": {"include": ["refs/heads/develop"], "exclude": []}}},
            {"conditions": {"ref_name": {"include": ["refs/heads/develop"], "exclude": ["refs/heads/develop"]}}},
        ]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(Refused):
                unlock_freeze_payload({**shared_freeze(), **change}, "develop")

    def test_failed_merge_restores_freeze_first_and_always_attempts_both_rulesets(self):
        for fail_restore in (False, True):
            with self.subTest(fail_restore=fail_restore), tempfile.TemporaryDirectory() as directory:
                registry, _, _ = fixture(Path(directory))
                policy = ruleset()
                policy["rules"] = [rule for rule in policy["rules"] if rule["type"] != "update"]
                original = {1: policy, 2: shared_freeze()}
                states, writes = copy.deepcopy(original), []
                binding = {"pr": 7, "head": "a" * 40, "base": "b" * 40, "target": "develop",
                           "trusted_commit": "a" * 40}
                report = {"binding": binding, "binding_sha256": "reviewed", "integration_id": 42}

                class Api:
                    current_states, recorded_writes = states, writes
                    original_states, base = original, binding["base"]
                    restore_fails = fail_restore

                    def get(self, path):
                        if path.startswith("/git/ref/"):
                            return {"object": {"sha": self.base}}
                        return copy.deepcopy(self.current_states[int(path.rsplit("/", 1)[1])])

                    def write(self, method, path, payload):
                        if path.endswith("/merge"):
                            names = self.current_states[2]["conditions"]["ref_name"]
                            if (set(names["include"]) != {"refs/heads/main", "refs/heads/release"}
                                    or self.current_states[2]["rules"] != [{"type": "update"}]
                                    or self.current_states[2]["enforcement"] != "active"):
                                raise AssertionError("Only develop may be unfrozen during merge")
                            raise Refused("merge response failed")
                        names = payload["conditions"]["ref_name"]
                        if set(names["include"]) & set(names["exclude"]):
                            raise AssertionError("GitHub rejects overlapping include/exclude patterns")
                        identifier = int(path.rsplit("/", 1)[1])
                        self.recorded_writes.append((identifier, copy.deepcopy(payload)))
                        if (self.restore_fails and identifier == 2
                                and payload == editable_ruleset(self.original_states[2])):
                            raise OSError("restore response failed")
                        self.current_states[identifier] = {"id": identifier, **copy.deepcopy(payload)}
                        return self.current_states[identifier]

                approval = registry.root / "approval.json"
                write_json(approval, {"user_approved": True, "binding": binding, "binding_sha256": "reviewed",
                                      "ruleset_id": 1, "freeze_ruleset_id": 2})
                with patch("runtime_env.promotion.promotion_report", return_value=report), self.assertRaises(Refused):
                    controlled_merge(registry, "dev", approval, api=Api(), bootstrap=True)
                self.assertEqual([identifier for identifier, _ in writes], [1, 2, 2, 1])
                self.assertEqual(states[1], original[1])
                if not fail_restore:
                    self.assertEqual(states[2], original[2])
                self.assertFalse((registry.root / "receipts").exists())


if __name__ == "__main__":
    unittest.main()
