import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

# ruff: noqa: E402
from git_governance.policy import Refused
from runtime_env.cleanup import archive_evidence, register_artifacts, verify_clean_worktree
from runtime_env.configuration import child_environment
from runtime_env.logs import ProcessLog, expire_logs, redact
from runtime_env.resources import create_redis_config, ensure_redis_worker_acl
from runtime_env.services import alive, process_birth, request_stop, start, stop_signals
from runtime_env.state import contained, git, lock, system_environment, write_json
from support import fixture


class Contracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.registry, self.value, self.code = fixture(Path(self.temp.name))

    def test_redis_recovery_acl_upgrade_is_idempotent_and_preserves_other_rules(self):
        create_redis_config(self.registry, self.value)
        path = Path(self.value["redis_dir"]) / "redis.conf"
        expected = path.read_text()
        self.assertIn("-@dangerous +keys", expected)
        path.write_text(expected.replace("-@dangerous +keys", "-@dangerous"))
        ensure_redis_worker_acl(self.registry, self.value)
        self.assertEqual(path.read_text(), expected)
        ensure_redis_worker_acl(self.registry, self.value)
        self.assertEqual(path.read_text(), expected)
        unexpected = expected.replace("-@dangerous +keys", "-@dangerous -eval")
        path.write_text(unexpected)
        with self.assertRaisesRegex(RuntimeError, "Unexpected Redis app ACL"):
            ensure_redis_worker_acl(self.registry, self.value)
        self.assertEqual(path.read_text(), unexpected)
        with self.assertRaisesRegex(RuntimeError, "outside"):
            ensure_redis_worker_acl(self.registry, {**self.value, "redis_dir": str(self.code)})

    def test_terminal_interrupt_requests_guarded_stop_and_restores_handler(self):
        before = signal.getsignal(signal.SIGINT)
        with stop_signals() as requested:
            self.assertFalse(requested.is_set())
            signal.getsignal(signal.SIGINT)(signal.SIGINT, None)
            self.assertTrue(requested.is_set())
        self.assertEqual(signal.getsignal(signal.SIGINT), before)

    def test_parent_pollution_never_reaches_children(self):
        pollution = {"DATABASE_URL": "wrong-db", "OPENAI_API_KEY": "private", "UNREGISTERED_PROJECT": "wrong",
                     "VITE_API_BASE_URL": "https://wrong.invalid", "PYTHONPATH": "wrong-import", "M101_MANIFEST": "old"}
        with patch.dict(os.environ, pollution):
            env = child_environment(self.registry, self.value, "web", self.registry.root / "run")
            self.assertFalse(set(pollution) - {"VITE_API_BASE_URL"} & env.keys())
            self.assertEqual(env["VITE_API_BASE_URL"], "")
            result = subprocess.run([sys.executable, "-c", "import os,json; print(json.dumps(dict(os.environ)))"],
                                    env=env, capture_output=True, text=True, check=True)
            self.assertNotIn("OPENAI_API_KEY", json.loads(result.stdout))
            self.assertNotIn("DATABASE_URL", system_environment())

    def test_application_and_migration_credentials_are_distinct(self):
        app = child_environment(self.registry, self.value, "api", self.registry.root / "run")
        worker = child_environment(self.registry, self.value, "worker", self.registry.root / "run")
        migration = child_environment(self.registry, self.value, "migrate", self.registry.root / "run")
        self.assertEqual(app["DATABASE_URL"], worker["DATABASE_URL"])
        self.assertNotEqual(urlsplit(app["DATABASE_URL"]).username, urlsplit(migration["DATABASE_URL"]).username)
        self.assertEqual(app["STORAGE_ROOT"], worker["STORAGE_ROOT"])
        self.assertEqual(app["REDIS_URL"], worker["REDIS_URL"])
        self.assertNotIn("migrator-test-private", json.dumps(app))
        contract = Path(app["PF_RUNTIME_CONTRACT"]).read_text()
        self.assertNotIn("test-private", contract)

    def test_new_environments_inherit_private_access_defaults_only(self):
        defaults = {"admin_access": "shared-access-example", "settings_access": "shared-access-example"}
        write_json(self.registry.root / "access-defaults.json", defaults)
        first, second = self.registry.new_secrets(), self.registry.new_secrets()
        for key, expected in defaults.items():
            self.assertEqual(first[key], expected)
            self.assertEqual(second[key], expected)
        for key in ("app", "migrator", "redis_app", "redis_admin", "session"):
            self.assertNotEqual(first[key], second[key])
            self.assertNotEqual(first[key], defaults["admin_access"])
        self.assertEqual(self.registry.secrets(self.value)["admin_access"], "admin_access-test-private")
        write_json(Path(self.value["root"]) / "secrets.json", first)
        api = child_environment(self.registry, self.value, "api", self.registry.root / "run")
        self.assertEqual(api["ADMIN_ACCESS_KEY"], api["SETTINGS_ACCESS_TOKEN"])
        web = child_environment(self.registry, self.value, "web", self.registry.root / "run")
        self.assertNotIn("shared-access-example", json.dumps(web))
        self.assertNotIn("shared-access-example", Path(api["PF_RUNTIME_CONTRACT"]).read_text())

    def test_access_defaults_absence_preserves_random_secrets(self):
        first, second = self.registry.new_secrets(), self.registry.new_secrets()
        self.assertEqual(len(set(first.values())), 7)
        self.assertTrue(all(first[key] != second[key] for key in first))

    def test_invalid_access_defaults_never_fall_back_or_expose_values(self):
        for defaults in (
            {}, {"admin_access": "shared-access-example"},
            {"admin_access": "shared-access-example", "settings_access": "shared-access-example", "session": "secret"},
            {"admin_access": "short", "settings_access": "shared-access-example"},
            {"admin_access": "shared-access-example", "settings_access": " shared-access-example"},
            {"admin_access": "shared-access-example", "settings_access": 12345678},
        ):
            with self.subTest(defaults=defaults):
                write_json(self.registry.root / "access-defaults.json", defaults)
                with self.assertRaises(Refused) as result:
                    self.registry.new_secrets()
                self.assertNotIn("shared-access-example", str(result.exception))

    def test_unregistered_settings_refused(self):
        self.value["settings"] = {"DATABASE_URL": "wrong"}
        with self.assertRaises(Refused):
            child_environment(self.registry, self.value, "worker", self.registry.root / "run")

    def test_explicit_local_font_and_limits_only_reach_backend(self):
        self.value["settings"] = {"POSTER_FONT_PATH": "C:/Fonts/selected.ttc", "GENERATION_MAX_CONCURRENT_TASKS": 3}
        app = child_environment(self.registry, self.value, "api", self.registry.root / "run")
        web = child_environment(self.registry, self.value, "web", self.registry.root / "run")
        self.assertEqual(app["POSTER_FONT_PATH"], "C:/Fonts/selected.ttc")
        self.assertEqual(app["GENERATION_MAX_CONCURRENT_TASKS"], "3")
        self.assertNotIn("POSTER_FONT_PATH", web)
        self.assertNotIn("GENERATION_MAX_CONCURRENT_TASKS", web)

    def test_code_movement_requires_explicit_rebind(self):
        (self.code / "new.txt").write_text("new")
        git(self.code, "add", ".")
        git(self.code, "commit", "-m", "test: change")
        with self.assertRaises(Refused):
            self.registry.code(self.value)

    def running_record(self):
        return {"pid": os.getpid(), "birth": process_birth(os.getpid()), "run": "test", "state": "running",
                "source_sha": self.value["source_sha"]}

    def test_repeated_start_rejects_changed_head_without_touching_services(self):
        (self.code / "new.txt").write_text("new")
        git(self.code, "add", ".")
        git(self.code, "commit", "-m", "test: change")
        with patch("runtime_env.services.runtime_record", return_value=self.running_record()), \
                patch("runtime_env.services.start_cluster") as cluster, \
                self.assertRaisesRegex(Refused, "SHA changed"):
            start(self.registry, self.value)
        cluster.assert_not_called()

    def test_repeated_start_rejects_dirty_public_code(self):
        self.value["kind"] = "develop"
        git(self.code, "switch", "--detach")
        (self.code / "backend/src/productflow_backend/config.py").write_text("changed\n")
        with patch("runtime_env.services.runtime_record", return_value=self.running_record()), \
                patch("runtime_env.services.start_cluster") as cluster, \
                self.assertRaisesRegex(Refused, "must be clean"):
            start(self.registry, self.value)
        cluster.assert_not_called()

    def test_repeated_start_rejects_switched_task_branch(self):
        git(self.code, "switch", "-c", "feat/other")
        with patch("runtime_env.services.runtime_record", return_value=self.running_record()), \
                self.assertRaisesRegex(Refused, "branch changed"):
            start(self.registry, self.value)

    def test_repeated_start_keeps_unchanged_instance_running(self):
        record = self.running_record()
        with patch("runtime_env.services.runtime_record", return_value=record), \
                patch("runtime_env.services.start_cluster") as cluster:
            result = start(self.registry, self.value)
        self.assertEqual(result["state"], "running")
        self.assertEqual(result["source_sha"], self.value["source_sha"])
        cluster.assert_not_called()

    def test_resource_identity_cannot_be_swapped(self):
        self.value["database"]["app"] = "pf_" + "b" * 12 + "_app"
        self.registry.save(self.value)
        with self.assertRaises(Refused):
            self.registry.load("task")

    def test_same_commit_on_another_branch_cannot_reuse_task_resources(self):
        git(self.code, "switch", "-c", "feat/other")
        with self.assertRaisesRegex(Refused, "branch changed"):
            self.registry.code(self.value)

    def test_path_escape_and_lock_contention(self):
        for path in (self.registry.root / "../outside", self.registry.root):
            with self.assertRaises(Refused):
                contained(path, self.registry.root)
        with lock(self.registry.root / "operation.lock"), self.assertRaises(Refused):
            with lock(self.registry.root / "operation.lock"):
                self.fail("second owner entered")
        self.assertFalse((self.registry.root / "operation.lock").exists())

    def test_ignored_draft_prevents_cleanup(self):
        draft = self.code / "ignored/notes.txt"
        draft.parent.mkdir()
        draft.write_text("preserve me")
        with self.assertRaisesRegex(Refused, "Unregistered"):
            verify_clean_worktree(self.value)
        self.assertEqual(draft.read_text(), "preserve me")

    def test_empty_unknown_directory_prevents_cleanup(self):
        (self.code / "ignored").mkdir()
        with self.assertRaises(Refused):
            verify_clean_worktree(self.value)

    def test_evidence_is_copied_and_hashed_before_removal(self):
        report = self.code / "reports/result.txt"
        report.parent.mkdir()
        report.write_bytes(b"evidence\x00bytes")
        register_artifacts(self.registry, self.value, ["reports"], [])
        paths = verify_clean_worktree(self.value)
        destination = self.registry.root / "evidence"
        archive_evidence(self.value, paths, destination)
        self.assertEqual(report.read_bytes(), (destination / "reports/result.txt").read_bytes())

    def test_source_and_git_metadata_cannot_be_registered_for_deletion(self):
        for path in (".", ".git", "backend", "../outside"):
            with self.subTest(path=path), self.assertRaises(Refused):
                register_artifacts(self.registry, self.value, [path], [])
            self.value["evidence_paths"] = []

    def test_pid_reuse_is_not_treated_as_owned(self):
        birth = process_birth(os.getpid())
        self.assertTrue(alive({"pid": os.getpid(), "birth": birth}))
        self.assertFalse(alive({"pid": os.getpid(), "birth": birth + 1}))

    def test_busy_stop_does_not_signal_process(self):
        record = {"pid": os.getpid(), "birth": process_birth(os.getpid()), "run": "test"}
        with patch("runtime_env.services.runtime_record", return_value=record), \
                patch("runtime_env.services.busy", return_value=1), self.assertRaises(Refused):
            request_stop(self.registry, self.value)
        self.assertFalse((self.registry.root / "runs/task/test/stop.json").exists())


class Logs(unittest.TestCase):
    def test_closed_console_does_not_interrupt_file_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "api.log"
            log = ProcessLog(path, "environment=task service=api", [])
            with patch("builtins.print", side_effect=BrokenPipeError()):
                log.write("event=completed")
            log.close()
            self.assertIn("event=completed", path.read_text())

    def test_secrets_queries_and_sensitive_payloads_removed(self):
        for value in ("password='raw'", 'prompt: "private customer text"', 'parameters: ["image-data"]',
                      "input_value='private'", "authorization: Bearer private", "data:image/png;base64,private"):
            self.assertNotIn("private", redact(value))
        self.assertNotIn("secret", redact("https://user:secret@example.invalid/path?key=secret"))
        self.assertNotIn("customer", redact('GET /api/a?query=customer HTTP/1.1'))
        self.assertNotIn("private", redact("result private", ["private"]))
        self.assertIn("request_id=123", redact("request_id=123 task_id=456 event=completed"))

    def test_rotation_and_retention_do_not_touch_evidence(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            root = Path(directory)
            log = ProcessLog(root / "env/run/streams/api.log", "environment=env service=api", [], max_bytes=180)
            for i in range(25):
                log.write(f"record={i} " + "x" * 80)
            log.close()
            self.assertEqual(len(list((root / "env/run/streams").iterdir())), 6)
            old = time.time() - 15 * 86400
            for path in (root / "env/run/streams").iterdir():
                os.utime(path, (old, old))
            report = root / "env/report.json"
            report.write_text("retained")
            self.assertEqual(expire_logs(root, set()), 6)
            self.assertTrue(report.exists())


if __name__ == "__main__":
    unittest.main()
