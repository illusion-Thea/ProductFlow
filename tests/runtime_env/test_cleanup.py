import copy
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from git_governance.policy import Refused  # noqa: E402
from runtime_env.cleanup import cleanup  # noqa: E402
from runtime_env.state import git, read_json, write_json  # noqa: E402
from support import fixture  # noqa: E402


class Cleanup(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.registry, self.value, self.public_code = fixture(self.root)
        self.code = self.root / "task-worktree"
        git(self.public_code, "checkout", "--detach")
        git(self.public_code, "worktree", "add", str(self.code), "feat/task")
        remote = self.root / "remote.git"
        remote.mkdir()
        git(remote, "init", "--bare")
        git(self.public_code, "remote", "add", "origin", str(remote))
        git(self.public_code, "push", "origin", "feat/task")
        self.value.update(code_root=str(self.code), merged_pr=7, merged_head=self.value["source_sha"],
                          evidence_paths=["reports"])
        Path(self.value["storage"]).mkdir()
        self.registry.save(self.value)
        report = self.code / "reports/acceptance.txt"
        report.parent.mkdir()
        report.write_text("acceptance preserved")
        self.public = copy.deepcopy(self.value)
        owner = self.registry.manifest_path("dev").parent
        token = "b" * 12
        self.public.update(id="dev", kind="develop", token=token, branch="develop", root=str(owner),
                           code_root=str(self.public_code), storage=str(owner / "storage"),
                           redis_dir=str(owner / "redis"), ports={"api": 39201, "web": 39202, "redis": 39203},
                           database={"name": "pf_" + token, "app": "pf_" + token + "_app",
                                     "migrator": "pf_" + token + "_migrator"}, queue_namespace="pf_" + token)
        self.registry.save(self.public)
        self.deployment = self.registry.root / "deployment.json"
        write_json(self.deployment, {"state": "healthy", "environment": "dev", "run": "verified",
                                     "source_sha": self.value["source_sha"],
                                     "receipt": {"merged_sha": self.value["source_sha"]}})
        pr = {"merged": True, "base": {"ref": "develop"}, "head": {"sha": self.value["source_sha"],
                                                                 "ref": "feat/task"}}
        self.api = type("Api", (), {"get": lambda _, path: pr})()

    def boundaries(self, stack):
        for name, replacement in {
            "verify_receipt": lambda *args: {}, "doctor": lambda *args: None,
            "allowed_remote": lambda *args: True,
            "require_no_code_processes": lambda *args: None,
            "resources.busy": lambda *args: 0,
            "services.request_stop": lambda *args: None,
            "services.status": lambda _, v: {"state": "running" if v["kind"] == "develop" else "stopped",
                                               "run": "verified"},
        }.items():
            stack.enter_context(patch("runtime_env.cleanup." + name, replacement))
        return stack.enter_context(patch("runtime_env.cleanup.resources.drop_database"))

    def test_clean_merged_task_deletes_only_owned_worktree_branch_and_credentials(self):
        with ExitStack() as stack:
            dropped = self.boundaries(stack)
            result = cleanup(self.registry, self.value, self.deployment, api=self.api)
        dropped.assert_called_once()
        self.assertEqual(result["state"], "deleted")
        self.assertFalse(self.code.exists())
        self.assertFalse((Path(self.value["root"]) / "secrets.json").exists())
        self.assertEqual(git(self.public_code, "ls-remote", "origin", "refs/heads/feat/task"), "")
        self.assertEqual(git(self.public_code, "branch", "--list", "feat/task"), "")
        archived = Path(result["archive"]) / "worktree/reports/acceptance.txt"
        self.assertEqual(archived.read_text(), "acceptance preserved")
        self.assertTrue((self.public_code / "backend/uv.lock").exists())
        self.assertEqual(read_json(self.registry.manifest_path("task"))["state"], "deleted")

    def test_unverifiable_process_inventory_preserves_task_resources(self):
        with ExitStack() as stack:
            dropped = self.boundaries(stack)
            stack.enter_context(patch("runtime_env.cleanup.require_no_code_processes",
                                      side_effect=Refused("Cannot inspect a same-user process")))
            with self.assertRaisesRegex(Refused, "Cannot inspect"):
                cleanup(self.registry, self.value, self.deployment, api=self.api)
        dropped.assert_not_called()
        self.assertTrue(self.code.exists())
        self.assertTrue((Path(self.value["root"]) / "secrets.json").exists())

    def test_unknown_ignored_content_stops_before_resource_deletion(self):
        draft = self.code / "ignored/draft.txt"
        draft.parent.mkdir()
        draft.write_text("keep this")
        with ExitStack() as stack:
            dropped = self.boundaries(stack)
            with self.assertRaisesRegex(Refused, "Unregistered"):
                cleanup(self.registry, self.value, self.deployment, api=self.api)
        dropped.assert_not_called()
        self.assertEqual(draft.read_text(), "keep this")
        self.assertTrue((Path(self.value["root"]) / "secrets.json").exists())

    def test_new_task_commit_is_never_deleted(self):
        (self.code / "later.txt").write_text("new work after the merge")
        git(self.code, "add", ".")
        git(self.code, "commit", "-m", "test: later work")
        with ExitStack() as stack:
            dropped = self.boundaries(stack)
            with self.assertRaises(Refused):
                cleanup(self.registry, self.value, self.deployment, api=self.api)
        dropped.assert_not_called()
        self.assertTrue((self.code / "later.txt").exists())


if __name__ == "__main__":
    unittest.main()
