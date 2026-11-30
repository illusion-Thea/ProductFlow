import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import test_local
from git_governance.operations import operate, resume_rebase, state
from git_governance.policy import Refused


class DraftSafetyTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_local.LocalGovernanceTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.root, self.repo = self.fixture.root, self.fixture.repo
        self.git = self.fixture.git
        self.git("switch", "feat/topic")

    def refuse_preserving(self, call, path, content):
        before = state(self.repo)
        with self.assertRaises(Refused):
            call()
        self.assertEqual(path.read_bytes(), content)  # Independent of snapshot enumeration.
        self.assertEqual(state(self.repo), before)

    def pause(self):
        editor = self.fixture.directory / "edit.sh"
        editor.write_text('#!/bin/sh\nsed -i "1s/^pick /edit /" "$1"\n', encoding="utf-8", newline="\n")
        editor.chmod(0o755)
        os.environ["GIT_SEQUENCE_EDITOR"] = '"' + editor.as_posix() + '"'
        report = operate(self.repo, "rebase", "main", interactive=True)
        self.assertEqual(report["status"], "paused")
        return report

    def test_intermediate_replay_add_delete_preserves_ignored_draft(self):
        path = self.root / "ignored-draft.bin"
        path.write_bytes(b"historical intermediate")
        self.git("add", "-f", path.name)
        self.git("commit", "-m", "add intermediate")
        self.git("rm", path.name)
        self.git("commit", "-m", "delete intermediate")
        content = b"valuable current ignored bytes\x00\xff"
        path.write_bytes(content)
        self.refuse_preserving(lambda: operate(self.repo, "rebase", "main", interactive=True), path, content)

    def test_intermediate_target_add_delete_preserves_ignored_draft(self):
        self.git("switch", "-c", "fix/target", "main")
        path = self.root / "ignored-draft.bin"
        path.write_bytes(b"target intermediate")
        self.git("add", "-f", path.name)
        self.git("commit", "-m", "add target intermediate")
        self.git("rm", path.name)
        self.git("commit", "-m", "remove target intermediate")
        self.git("switch", "feat/topic")
        path.write_bytes(b"target must not remove draft")
        self.refuse_preserving(lambda: operate(self.repo, "rebase", "fix/target"), path, path.read_bytes())

    def test_derived_conflict_paths_and_unrelated_ignored_files_are_refused(self):
        for name in ("new/draft.bin", "node~" + self.fixture.feature, "unrelated/cache.bin"):
            with self.subTest(name=name):
                (self.repo.common / "info/exclude").write_text(name + "\n", encoding="utf-8")
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                content = b"not present in either endpoint tree\x00\xfe"
                path.write_bytes(content)
                self.refuse_preserving(lambda: operate(self.repo, "rebase", "main"), path, content)
                path.unlink()

    def test_empty_ignored_directory_is_preserved(self):
        path = self.root / "ignored-empty"
        path.mkdir()
        before = state(self.repo)
        with self.assertRaises(Refused):
            operate(self.repo, "rebase", "main")
        self.assertTrue(path.is_dir())
        self.assertEqual(list(path.iterdir()), [])
        self.assertEqual(state(self.repo), before)

    def test_dangling_ignored_symlink_is_preserved(self):
        path = self.root / "ignored-link"
        try:
            path.symlink_to("absent-target")
        except OSError:
            self.skipTest("Symlink creation is unavailable for this Windows account")
        before = state(self.repo)
        with self.assertRaises(Refused):
            operate(self.repo, "rebase", "main")
        self.assertEqual(os.readlink(path), "absent-target")
        self.assertEqual(state(self.repo), before)

    @unittest.skipUnless(os.name == "nt", "Windows junction regression")
    def test_ignored_junction_never_reads_or_overwrites_external_bytes(self):
        target = self.fixture.directory / "outside"
        target.mkdir()
        (target / "draft.bin").write_bytes(b"external valuable bytes")
        link = self.root / "ignored-junction"
        result = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                                capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.addCleanup(link.rmdir)
        before = state(self.repo)
        self.assertIn("junction", before["files"][link.name])
        self.assertNotIn("ignored-junction/draft.bin", before["files"])
        with self.assertRaises(Refused):
            operate(self.repo, "rebase", "main")
        self.assertEqual((target / "draft.bin").read_bytes(), b"external valuable bytes")
        self.assertTrue(link.is_junction())

    @unittest.skipUnless(os.name == "nt", "Windows junction regression")
    def test_empty_nonignored_junction_refuses_before_rebase(self):
        target = self.fixture.directory / "outside-empty"
        target.mkdir()
        link = self.root / "ordinary-junction"
        result = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                                capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.addCleanup(link.rmdir)
        with self.assertRaises(Refused):
            operate(self.repo, "rebase", "main")
        self.assertEqual(list(target.iterdir()), [])
        self.assertTrue(link.is_junction())

    @unittest.skipIf(os.name == "nt", "Windows treats .GiT as actual Git metadata")
    def test_case_distinct_git_named_draft_is_not_excluded_from_backup(self):
        directory = self.root / ".GiT"
        directory.mkdir()
        (directory / "draft.bin").write_bytes(b"case-distinct valuable draft")
        report = operate(self.repo, "rename", "fix/case-distinct")
        saved = json.loads((Path(report["evidence"]) / "before.json").read_text())
        self.assertEqual(base64.b64decode(saved["files"][".GiT/draft.bin"]["bytes"]),
                         b"case-distinct valuable draft")

    def test_backup_contains_ignored_bytes_empty_directories_and_index(self):
        content = b"ignored recovery content\x00\xff"
        (self.root / "ignored-draft").write_bytes(content)
        (self.root / "ignored-empty").mkdir()
        self.fixture.drafts()
        index = self.repo.path("index").read_bytes()
        report = operate(self.repo, "rename", "fix/saved")
        saved = json.loads((Path(report["evidence"]) / "before.json").read_text())
        record = saved["files"]["ignored-draft"]
        self.assertEqual(base64.b64decode(record["bytes"]), content)
        self.assertEqual(record["sha256"], hashlib.sha256(content).hexdigest())
        self.assertTrue(saved["files"]["ignored-empty"]["directory"])
        self.assertEqual(base64.b64decode(saved["index"]["bytes"]), index)
        self.assertEqual(base64.b64decode(saved["files"]["tracked.txt"]["bytes"]), b"unstaged draft\x00\xfe")

    def test_unreadable_inventory_refuses_before_mutation(self):
        before = state(self.repo)
        with patch("git_governance.recovery.os.scandir", side_effect=PermissionError("unreadable")):
            with self.assertRaises(PermissionError):
                operate(self.repo, "rebase", "main")
        self.assertEqual(state(self.repo), before)

    def test_backup_write_or_readback_failure_refuses_before_git(self):
        original_read = Path.read_bytes
        before = state(self.repo)

        def broken_read(path):
            if path.name == "before.json":
                return b"corrupt evidence"
            return original_read(path)

        with patch.object(Path, "read_bytes", broken_read), self.assertRaisesRegex(Refused, "readback"):
            operate(self.repo, "reset", "main")
        self.assertEqual(state(self.repo), before)
        with patch("git_governance.operations.write_verified", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                operate(self.repo, "reset", "main")
        self.assertEqual(state(self.repo), before)

    def test_each_resume_action_refuses_new_ignored_draft_before_git(self):
        for action in ("continue", "skip", "abort"):
            with self.subTest(action=action):
                self.pause()
                path = self.root / "ignored-after-pause"
                content = b"created after edit stop\x00\xff"
                path.write_bytes(content)
                self.refuse_preserving(lambda step=action: resume_rebase(self.repo, step), path, content)
                path.unlink()
                result = resume_rebase(self.repo, "abort")
                self.assertEqual(result["status"], "completed")
                self.assertEqual(self.repo.commit("HEAD"), self.fixture.feature)

    def test_abort_records_amended_draft_and_rebase_metadata(self):
        self.pause()
        content = b"edit draft before abort\x00\xff"
        (self.root / "tracked.txt").write_bytes(content)
        result = resume_rebase(self.repo, "abort")
        before = json.loads((Path(result["evidence"]) / "before.json").read_text())
        self.assertEqual(base64.b64decode(before["files"]["tracked.txt"]["bytes"]), content)
        self.assertIn("rebase-merge/git-rebase-todo", before["metadata"])
        self.assertEqual(self.repo.commit("HEAD"), self.fixture.feature)

    def test_abort_preserves_split_index_and_staged_bytes_for_independent_restore(self):
        self.pause()
        staged = b"staged A never committed\x00\xff"
        working = b"unstaged B after staging A\x00\xfe"
        path = self.root / "tracked.txt"
        path.write_bytes(staged)
        self.git("add", path.name)
        self.git("update-index", "--split-index")
        path.write_bytes(working)
        result = resume_rebase(self.repo, "abort")
        saved = json.loads((Path(result["evidence"]) / "before.json").read_text())
        contents = saved["index_contents"]
        self.assertIsNotNone(contents["shared_index"])
        self.assertIn("bytes", contents["shared_index"]["record"])
        record = next(item for item in contents["entries"] if item["path"] == "tracked.txt")
        captured = base64.b64decode(contents["blobs"][record["oid"]]["bytes"])
        self.assertEqual(captured, staged)
        self.assertEqual(base64.b64decode(saved["files"]["tracked.txt"]["bytes"]), working)
        # Restore the staged object into an unrelated object database, without the
        # original checkout, reflog, bundle, unreachable loose objects or alternates.
        restore = self.fixture.directory / "restore"
        self.git("init", "--object-format=" + contents["object_format"], str(restore))
        restored = subprocess.run(["git", "-C", str(restore), "hash-object", "-w", "--stdin"],
                                  input=captured, capture_output=True, check=True)
        self.assertEqual(restored.stdout.decode().strip(), record["oid"])
        restored_content = subprocess.run(["git", "-C", str(restore), "cat-file", "blob", record["oid"]],
                                          capture_output=True, check=True).stdout
        self.assertEqual(restored_content, staged)

    def test_resolved_conflict_continues_and_skip_finishes(self):
        self.git("switch", "-c", "fix/conflicting-target", "main")
        (self.root / "tracked.txt").write_bytes(b"target conflicting content\n")
        self.git("add", ".")
        self.git("commit", "-m", "conflicting target")
        for action in ("continue", "skip"):
            with self.subTest(action=action):
                self.git("switch", "-c", "fix/conflict-" + action, self.fixture.feature)
                with self.assertRaisesRegex(Refused, "Git failed"):
                    operate(self.repo, "rebase", "fix/conflicting-target")
                if action == "continue":
                    (self.root / "tracked.txt").write_bytes(b"resolved content\n")
                    self.git("add", "tracked.txt")
                result = resume_rebase(self.repo, action)
                self.assertEqual(result["status"], "completed")
                if action == "continue":
                    self.assertEqual((self.root / "tracked.txt").read_bytes(), b"resolved content\n")
                self.assertFalse(self.repo.path("productflow-governance-rebase.json").exists())

    def test_resume_rechecks_original_history_publication(self):
        self.pause()
        self.git("update-ref", "refs/remotes/origin/feat/topic", self.fixture.feature)
        before = state(self.repo)
        with self.assertRaisesRegex(Refused, "published"):
            resume_rebase(self.repo, "continue")
        self.assertEqual(state(self.repo), before)
        # Abort restores the original branch and does not rewrite published history.
        resume_rebase(self.repo, "abort")
        self.assertEqual(self.repo.commit("HEAD"), self.fixture.feature)

    def test_cli_preflight_does_not_create_ignored_bytecode(self):
        clone_scripts = self.fixture.directory / "cli-scripts"
        shutil.copytree(test_local.SCRIPTS / "git_governance", clone_scripts / "git_governance",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(test_local.SCRIPTS / "governance.py", clone_scripts / "governance.py")
        command = [sys.executable, str(clone_scripts / "governance.py"), "--repo", str(self.root), "doctor"]
        result = subprocess.run(command,
                                capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((clone_scripts / "git_governance/__pycache__").exists())
