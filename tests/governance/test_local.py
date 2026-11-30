from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from git_governance.hooks import run_hook  # noqa: E402
from git_governance.install import doctor, install  # noqa: E402
from git_governance.operations import operate, resume_rebase, start_task, state  # noqa: E402
from git_governance.policy import Refused  # noqa: E402
from git_governance.repository import Repository  # noqa: E402


class LocalGovernanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="productflow-governance-")
        self.directory = Path(self.temporary.name).resolve()
        self.addCleanup(self.temporary.cleanup)
        self.original_env = os.environ.copy()
        self.addCleanup(self.restore_env)
        for key in list(os.environ):
            if key.startswith("GIT_"):
                del os.environ[key]
        os.environ.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(self.directory / "global.config"),
                          GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="Never", GIT_EDITOR="true")
        self.root = self.directory / "repo"
        self.root.mkdir()
        self.git("init", "--initial-branch=main")
        self.git("config", "user.name", "Governance tests")
        self.git("config", "user.email", "governance@example.invalid")
        self.git("config", "core.autocrlf", "false")
        (self.root / "tracked.txt").write_bytes(b"baseline\n")
        (self.root / ".gitignore").write_text("ignored*\n", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-m", "baseline")
        for branch in ("develop", "release", "test", "production"):
            self.git("branch", branch)
        self.baseline = self.git("rev-parse", "HEAD").stdout.strip()
        self.git("switch", "-c", "feat/topic")
        (self.root / "tracked.txt").write_bytes(b"feature\n")
        (self.root / "collision.txt").write_bytes(b"feature asset\x00\xff")
        self.git("add", ".")
        self.git("commit", "-m", "feature")
        self.feature = self.git("rev-parse", "HEAD").stdout.strip()
        self.git("switch", "develop")
        self.git("commit", "--allow-empty", "-m", "develop differs from main")
        self.git("switch", "main")
        self.git("remote", "add", "origin", "https://github.com/illusion-Thea/ProductFlow.git")
        self.repo = Repository(self.root)
        install(self.repo, Path(sys.executable))

    def restore_env(self) -> None:
        os.environ.clear()
        os.environ.update(self.original_env)

    def git(self, *args: str, ok: bool = True, cwd: Path | None = None) -> subprocess.CompletedProcess:
        result = subprocess.run(["git", "-C", str(cwd or self.root), *args],
                                capture_output=True, text=True, check=False)
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def drafts(self) -> None:
        (self.root / "tracked.txt").write_bytes(b"staged draft\r\n")
        self.git("add", "tracked.txt")
        (self.root / "tracked.txt").write_bytes(b"unstaged draft\x00\xfe")
        (self.root / "collision.txt").write_bytes(b"untracked draft\xff")

    def assert_refused_unchanged(self, action: str, target: str, **kwargs) -> None:
        before = state(self.repo)
        with self.assertRaises(Refused):
            operate(self.repo, action, target, **kwargs)
        self.assertEqual(state(self.repo), before)

    def test_protected_reset_merge_rebase_preserve_real_drafts(self) -> None:
        for branch in ("main", "develop", "release", "test", "production"):
            self.git("switch", branch)
            self.drafts()
            for action in ("reset", "merge", "rebase"):
                with self.subTest(branch=branch, action=action):
                    self.assert_refused_unchanged(action, "feat/topic")
            # Restore fixtures without advancing protected refs.
            self.git("restore", "--source=HEAD", "--staged", "--worktree", "tracked.txt")
            (self.root / "collision.txt").unlink()

    def test_protected_rename_source_target_and_delete_preserve_reflogs(self) -> None:
        self.git("switch", "feat/topic")
        self.drafts()
        for target in ("main", "release", "test", "production", "develop"):
            self.assert_refused_unchanged("rename", target)
            self.assert_refused_unchanged("delete", target)
            self.assert_refused_unchanged("rename", "fix/new", source=target)

    def test_dirty_task_reset_is_rejected_before_mutation(self) -> None:
        self.git("switch", "feat/topic")
        self.drafts()
        self.assert_refused_unchanged("reset", "main")

    def test_ignored_collision_is_rejected(self) -> None:
        self.git("switch", "feat/topic")
        (self.root / "ignored.txt").write_bytes(b"committed target")
        self.git("add", "-f", "ignored.txt")
        self.git("commit", "-m", "ignored target")
        self.git("switch", "-c", "fix/clean", "main")
        (self.root / "ignored.txt").write_bytes(b"valuable ignored draft")
        self.assert_refused_unchanged("merge", "feat/topic")
        self.assertEqual((self.root / "ignored.txt").read_bytes(), b"valuable ignored draft")

    def test_skip_worktree_draft_is_rejected(self) -> None:
        self.git("switch", "feat/topic")
        self.git("update-index", "--skip-worktree", "tracked.txt")
        (self.root / "tracked.txt").write_bytes(b"hidden draft")
        self.assert_refused_unchanged("reset", "main")

    def test_successful_reset_records_bytes_index_refs_and_bundle(self) -> None:
        self.git("switch", "feat/topic")
        before = state(self.repo)
        report = operate(self.repo, "reset", "main")
        evidence = Path(report["evidence"])
        self.assertEqual(json.loads((evidence / "before.json").read_text()), before)
        self.assertEqual(json.loads((evidence / "after.json").read_text()), state(self.repo))
        self.git("bundle", "verify", str(evidence / "refs.bundle"))
        self.assertEqual(self.repo.commit("HEAD"), self.baseline)
        self.assertEqual((self.root / "tracked.txt").read_bytes(), b"baseline\n")
        self.assertFalse((self.root / "collision.txt").exists())
        self.assertEqual(self.repo.commit("main"), self.baseline)

    def test_task_rename_delete_work_and_preserve_worktree(self) -> None:
        self.git("switch", "feat/topic")
        self.drafts()
        before = state(self.repo)
        report = operate(self.repo, "rename", "fix/renamed")
        after = state(self.repo)
        self.assertEqual(after["files"], before["files"])
        self.assertEqual(after["index"], before["index"])
        self.assertEqual(after["head"], self.feature)
        self.assertEqual(self.repo.branch(), "fix/renamed")
        self.assertFalse(self.repo.branch_exists("feat/topic"))
        self.assertTrue(self.repo.path("logs/refs/heads/fix/renamed").is_file())
        self.assertTrue(Path(report["evidence"]).is_dir())
        self.git("branch", "chore/deletable", "HEAD")
        report = operate(self.repo, "delete", "chore/deletable")
        self.assertFalse(self.repo.branch_exists("chore/deletable"))
        self.assertEqual(state(self.repo)["files"], before["files"])
        self.git("bundle", "verify", str(Path(report["evidence"]) / "refs.bundle"))

    def test_failed_fast_forward_has_before_after_recovery_evidence(self) -> None:
        self.git("switch", "-c", "fix/diverged", "main")
        (self.root / "other.txt").write_bytes(b"other branch\n")
        self.git("add", ".")
        self.git("commit", "-m", "divergence")
        before = state(self.repo)
        with self.assertRaisesRegex(Refused, "Evidence:"):
            operate(self.repo, "merge", "feat/topic")
        evidence = list((self.repo.local / "recovery").iterdir())[0]
        self.assertEqual(json.loads((evidence / "before.json").read_text()), before)
        after = state(self.repo)
        self.assertEqual(json.loads((evidence / "after.json").read_text()), after)
        # Failed raw Git may update ORIG_HEAD; evidence must include that change.
        for key in ("files", "index", "head", "refs", "reflogs"):
            self.assertEqual(after[key], before[key], key)

    def test_raw_reset_demonstrates_documented_hook_limit(self) -> None:
        self.drafts()
        result = self.git("reset", "--hard", "feat/topic", ok=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.repo.commit("main"), self.baseline)
        # A failed raw Git command is NOT an atomic worktree rollback.
        self.assertNotEqual((self.root / "tracked.txt").read_bytes(), b"unstaged draft\x00\xfe")

    def test_detached_and_protected_commits_blocked(self) -> None:
        for branch in ("main", "release", "test", "production", "develop"):
            self.git("switch", branch)
            self.assertNotEqual(self.git("commit", "--allow-empty", "-m", "denied", ok=False).returncode, 0)
        self.git("switch", "--detach", "feat/topic")
        self.assertNotEqual(self.git("commit", "--allow-empty", "-m", "denied", ok=False).returncode, 0)
        state_dir = self.repo.path("rebase-merge")
        state_dir.mkdir()
        (state_dir / "head-name").write_text("refs/heads/feat/topic\n")
        self.assertNotEqual(self.git("commit", "--allow-empty", "-m", "forged", ok=False).returncode, 0)

    def test_real_interactive_edit_amend_continue(self) -> None:
        self.git("switch", "feat/topic")
        editor = self.directory / "edit.sh"
        editor.write_text('#!/bin/sh\nsed -i "1s/^pick /edit /" "$1"\n', encoding="utf-8", newline="\n")
        editor.chmod(0o755)
        os.environ["GIT_SEQUENCE_EDITOR"] = '"' + editor.as_posix() + '"'
        report = operate(self.repo, "rebase", "main", interactive=True)
        self.assertEqual(report["status"], "paused")
        self.assertEqual(self.repo.branch(), "")
        (self.root / "tracked.txt").write_bytes(b"amended in edit\n")
        self.git("add", "tracked.txt")
        self.git("commit", "--amend", "--no-edit")
        report = resume_rebase(self.repo, "continue")
        self.assertEqual(report["status"], "completed")
        self.assertEqual(self.repo.branch(), "feat/topic")
        self.assertEqual((self.root / "tracked.txt").read_bytes(), b"amended in edit\n")
        self.assertEqual(self.repo.commit("main"), self.baseline)

    def test_protected_rebase_origin_is_rejected(self) -> None:
        self.git("switch", "feat/topic")
        with self.assertRaises(Refused):
            run_hook("pre-rebase", ["feat/topic", "main"], "")

    def test_published_task_rebase_requires_separate_approval(self) -> None:
        self.git("switch", "feat/topic")
        self.git("update-ref", "refs/remotes/origin/feat/topic", self.feature)
        self.assert_refused_unchanged("rebase", "main")

    def test_published_ancestor_with_unpublished_head_and_no_upstream_is_rejected(self) -> None:
        self.git("switch", "feat/topic")
        self.git("update-ref", "refs/remotes/origin/feat/topic", self.feature)
        (self.root / "local-only.txt").write_bytes(b"unpublished B\n")
        self.git("add", ".")
        self.git("commit", "-m", "local B ahead of published A")
        self.assertEqual(self.repo.text("for-each-ref", "--format=%(upstream)", "refs/heads/feat/topic"), "")
        self.assert_refused_unchanged("rebase", "main")

    def test_published_ancestor_reachable_from_different_remote_branch_is_rejected(self) -> None:
        self.git("switch", "feat/topic")
        self.git("switch", "-c", "wip/published-descendant")
        (self.root / "remote-only.txt").write_bytes(b"known remote history\n")
        self.git("add", ".")
        self.git("commit", "-m", "remote descendant")
        self.git("update-ref", "refs/remotes/another/feat/published", self.repo.commit("HEAD"))
        self.git("switch", "feat/topic")
        (self.root / "local-only.txt").write_bytes(b"local branch diverges\n")
        self.git("add", ".")
        self.git("commit", "-m", "local divergence")
        self.assert_refused_unchanged("rebase", "main")

    def test_tracking_shared_develop_does_not_make_local_range_published(self) -> None:
        self.git("update-ref", "refs/remotes/origin/develop", self.baseline)
        self.git("switch", "feat/topic")
        self.git("branch", "--set-upstream-to=origin/develop")
        self.git("tag", "local-snapshot", "HEAD")
        report = operate(self.repo, "rebase", "main")
        self.assertEqual(report["returncode"], 0)
        self.assertEqual(self.repo.commit("local-snapshot"), self.feature)
        self.assertEqual(self.repo.commit("refs/remotes/origin/develop"), self.baseline)

    def test_same_name_remote_shared_target_ancestor_is_not_rewritten(self) -> None:
        self.git("switch", "feat/topic")
        self.git("update-ref", "refs/remotes/origin/feat/topic", self.feature)
        (self.root / "local-only.txt").write_bytes(b"only B is replayed\n")
        self.git("add", ".")
        self.git("commit", "-m", "local B")
        report = operate(self.repo, "rebase", self.feature)
        self.assertEqual(report["returncode"], 0)
        self.assertEqual(self.repo.commit("refs/remotes/origin/feat/topic"), self.feature)

    def test_rebase_does_not_follow_update_refs_configuration(self) -> None:
        self.git("switch", "-c", "fix/advanced-target", "main")
        (self.root / "upstream.txt").write_bytes(b"new target\n")
        self.git("add", ".")
        self.git("commit", "-m", "advance target")
        self.git("switch", "feat/topic")
        self.git("branch", "wip/local-snapshot", "HEAD")
        self.git("config", "rebase.updateRefs", "true")
        report = operate(self.repo, "rebase", "fix/advanced-target")
        self.assertEqual(report["returncode"], 0)
        self.assertNotEqual(self.repo.commit("feat/topic"), self.feature)
        self.assertEqual(self.repo.commit("wip/local-snapshot"), self.feature)

    def test_installation_missing_hook_runtime_and_relocation(self) -> None:
        self.assertTrue(doctor(self.repo)["healthy"])
        installed = json.loads((self.repo.local / "installed.json").read_text())
        (Path(installed["hooks"]) / "pre-commit").unlink()
        with self.assertRaises(Refused):
            doctor(self.repo)
        self.git("switch", "feat/topic")
        self.assert_refused_unchanged("reset", "main")
        install(self.repo, Path(sys.executable))
        manifest_path = self.repo.local / "installed.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["python"] = str(self.directory / "missing-python")
        manifest_path.write_text(json.dumps(manifest))
        with self.assertRaises(Refused):
            doctor(self.repo)
        moved = self.directory / "relocated"
        self.root.rename(moved)
        self.root = moved
        self.repo = Repository(moved)
        with self.assertRaises(Refused):
            doctor(self.repo)
        install(self.repo, Path(sys.executable))
        self.assertTrue(doctor(self.repo)["healthy"])

    def test_fresh_clone_installs_from_its_own_sources_without_venv(self) -> None:
        clone = self.directory / "clone"
        self.git("clone", str(self.root), str(clone))
        self.git("remote", "set-url", "origin", "https://github.com/illusion-Thea/ProductFlow.git", cwd=clone)
        scripts = clone / "scripts"
        scripts.mkdir()
        shutil.copyfile(SCRIPTS / "governance.py", scripts / "governance.py")
        shutil.copytree(SCRIPTS / "git_governance", scripts / "git_governance",
                        ignore=shutil.ignore_patterns("__pycache__"))
        for command in ("doctor", "install", "doctor"):
            result = subprocess.run([sys.executable, str(scripts / "governance.py"), "--repo", str(clone), command],
                                    capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 1 if command == "doctor" and not
                             (clone / ".git/productflow-governance").exists() else 0, result.stderr)

    def test_linked_worktree_uses_shared_installation(self) -> None:
        linked = self.directory / "linked"
        self.git("worktree", "add", str(linked), "develop")
        self.assertTrue(doctor(Repository(linked))["healthy"])
        self.assertNotEqual(self.git("commit", "--allow-empty", "-m", "denied", cwd=linked, ok=False).returncode, 0)

    def test_rename_cannot_mutate_another_worktree_head(self) -> None:
        linked = self.directory / "linked-rename"
        self.git("worktree", "add", str(linked), "feat/topic")
        other = Repository(linked)
        before = state(other)
        self.assert_refused_unchanged("rename", "fix/renamed", source="feat/topic")
        self.assertEqual(state(other), before)

    def test_missing_hook_directory_is_detected_even_when_raw_git_skips_it(self) -> None:
        self.git("config", "core.hooksPath", str(self.directory / "absent-hooks"))
        with self.assertRaises(Refused):
            doctor(self.repo)
        self.git("commit", "--allow-empty", "-m", "raw Git silently skips missing hook directory")
        self.assertNotEqual(self.repo.commit("main"), self.baseline)

    def test_missing_and_rebuilt_interpreter(self) -> None:
        venv = self.directory / "runtime"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True, capture_output=True)
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        install(self.repo, python)
        self.git("switch", "feat/topic")
        parked = python.with_name("python.parked")
        python.rename(parked)
        with self.assertRaises(Refused):
            doctor(self.repo)
        self.assertNotEqual(self.git("commit", "--allow-empty", "-m", "missing runtime", ok=False).returncode, 0)
        parked.rename(python)
        install(self.repo, python)
        self.assertTrue(doctor(self.repo)["healthy"])

    def test_linked_worktree_interactive_rebase(self) -> None:
        linked = self.directory / "linked-edit"
        self.git("worktree", "add", str(linked), "feat/topic")
        self.root = linked
        self.repo = Repository(linked)
        self.test_real_interactive_edit_amend_continue()

    def test_push_checks_destination_ref_and_url(self) -> None:
        sha = "1" * 40
        for target in ("main", "develop", "release", "test", "production"):
            with self.assertRaises(Refused):
                run_hook("pre-push", ["origin", "https://github.com/illusion-Thea/ProductFlow.git"],
                         f"refs/heads/feat/topic {sha} refs/heads/{target} {sha}\n")
        run_hook("pre-push", ["origin", "https://github.com/illusion-Thea/ProductFlow.git"],
                 f"refs/heads/feat/topic {sha} refs/heads/feat/topic {'0' * 40}\n")
        with self.assertRaises(Refused):
            run_hook("pre-push", ["origin", "https://github.com/yuqie6/ProductFlow.git"], "")

    def test_start_task_verifies_main_and_creates_independent_worktree(self) -> None:
        real_run = self.repo.run

        def local_transport(*args, **kwargs):
            if args[0] == "fetch":
                self.assertEqual(args, ("fetch", "--no-tags", "origin", "refs/heads/main:refs/remotes/origin/main"))
                return real_run("fetch", "--no-tags", str(self.root),
                                "refs/heads/main:refs/remotes/origin/main")
            if args[0] == "ls-remote":
                self.assertEqual(args, ("ls-remote", "--exit-code", "origin", "refs/heads/main"))
                return real_run("ls-remote", "--exit-code", str(self.root), "refs/heads/main")
            return real_run(*args, **kwargs)

        destination = self.directory / "new-task"
        before = state(self.repo)
        with patch.object(self.repo, "run", side_effect=local_transport):
            report = start_task(self.repo, "chore/new-task", destination)
        self.assertEqual(report["base"], self.baseline)
        self.assertNotEqual(report["base"], self.repo.commit("develop"))
        self.assertEqual(Repository(destination).branch(), "chore/new-task")
        self.assertEqual(self.repo.commit("main"), self.baseline)
        self.assertEqual(state(self.repo)["files"], before["files"])
        self.assertEqual(state(self.repo)["index"], before["index"])

    def test_start_task_refuses_remote_main_race(self) -> None:
        real_run = self.repo.run

        def moved_transport(*args, **kwargs):
            if args[0] == "fetch":
                return real_run("fetch", "--no-tags", str(self.root),
                                "refs/heads/main:refs/remotes/origin/main")
            if args[0] == "ls-remote":
                return subprocess.CompletedProcess(args, 0, (self.feature + "\trefs/heads/main\n").encode())
            return real_run(*args, **kwargs)

        destination = self.directory / "stale-task"
        with patch.object(self.repo, "run", side_effect=moved_transport), self.assertRaisesRegex(Refused, "moved"):
            start_task(self.repo, "chore/stale-task", destination)
        self.assertFalse(destination.exists())
        self.assertFalse(self.repo.branch_exists("chore/stale-task"))

    def test_object_maintenance_preserves_frozen_refs(self) -> None:
        before = state(self.repo)
        self.assertEqual(self.repo.text("config", "--bool", "gc.packRefs"), "false")
        self.assertEqual(self.repo.text("config", "--bool", "maintenance.pack-refs.enabled"), "false")
        self.git("maintenance", "run", "--task=gc")
        after = state(self.repo)
        for key in ("files", "index", "head_file", "head", "refs", "reflogs"):
            self.assertEqual(after[key], before[key], key)


if __name__ == "__main__":
    unittest.main()
