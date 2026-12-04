import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from git_governance.policy import Refused  # noqa: E402
from runtime_env.restart_preflight import prepare_restart  # noqa: E402
from runtime_env.state import write_json  # noqa: E402
from support import fixture  # noqa: E402


class RestartPreflight(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.registry, value, _ = fixture(Path(self.temp.name))
        self.owner = Path(value["root"])
        self.lock = self.owner / "service.lock"
        self.lock.write_text("123456")
        write_json(self.owner / "active.json", {"pid": 123456, "birth": 1, "services": {}})

    def test_proved_dead_owner_can_restart(self):
        with patch("runtime_env.restart_preflight.alive", return_value=False), \
                patch("runtime_env.restart_preflight.process_birth", side_effect=ProcessLookupError):
            self.assertTrue(prepare_restart(self.registry, "task"))
        self.assertFalse(self.lock.exists())
        self.assertFalse((self.owner / "operation.lock").exists())

    def test_clean_start_does_not_require_an_old_record(self):
        self.lock.unlink()
        (self.owner / "active.json").unlink()
        self.assertFalse(prepare_restart(self.registry, "task"))
        self.assertFalse(prepare_restart(self.registry, "postgres"))

    def test_dead_postgres_host_lock_can_be_reclaimed(self):
        host_lock = self.registry.root / "postgres-host.lock"
        host_lock.write_text("123456")
        with self.assertRaises(Refused):
            prepare_restart(self.registry, "postgres")
        self.assertTrue(host_lock.exists())
        write_json(self.registry.root / "launchers/postgres-scheduled-host.json", {"host_pid": 123456})
        with patch("runtime_env.restart_preflight.process_birth", side_effect=ProcessLookupError):
            self.assertTrue(prepare_restart(self.registry, "postgres"))
        self.assertFalse(host_lock.exists())

    def test_live_owner_or_child_and_reused_pid_are_preserved(self):
        for alive_result in [True, False]:
            with self.subTest(alive=alive_result), \
                    patch("runtime_env.restart_preflight.alive", return_value=alive_result), \
                    patch("runtime_env.restart_preflight.process_birth", return_value=2), \
                    self.assertRaises(Refused):
                prepare_restart(self.registry, "task")
            self.assertTrue(self.lock.exists())

    def test_unidentified_lock_and_pending_operation_are_preserved(self):
        self.lock.write_text("987654")
        with self.assertRaises(Refused):
            prepare_restart(self.registry, "task")
        (self.owner / "operation.lock").write_text("111111")
        with self.assertRaises(Refused):
            prepare_restart(self.registry, "task")
        self.assertEqual((self.owner / "operation.lock").read_text(), "111111")
        self.assertEqual(self.lock.read_text(), "987654")
