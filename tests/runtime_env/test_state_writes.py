"""A temporarily open Windows status file must not take down its supervisor."""

from __future__ import annotations

import ctypes
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from ctypes import wintypes
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from runtime_env.state import write_json  # noqa: E402


def sharing_error(code: int = 5) -> PermissionError:
    error = PermissionError("temporary sharing conflict")
    error.winerror = code
    return error


class StateWriteTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="productflow-state-write-")
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name).resolve() / "active.json"
        self.path.write_bytes(b'{"state":"running","heartbeat":1}\n')
        self.original = self.path.read_bytes()

    def test_transient_sharing_error_preserves_old_json_then_replaces(self) -> None:
        replace = os.replace
        attempts = 0

        def briefly_locked(source: Path, target: Path) -> None:
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                self.assertEqual(self.path.read_bytes(), self.original)
                self.assertEqual(json.loads(source.read_bytes())["heartbeat"], 2)
                raise sharing_error()
            replace(source, target)

        with patch("runtime_env.state.os.replace", side_effect=briefly_locked), patch("runtime_env.state.time.sleep"):
            write_json(self.path, {"state": "running", "heartbeat": 2})
        self.assertEqual(attempts, 3)
        self.assertEqual(json.loads(self.path.read_bytes())["heartbeat"], 2)
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])

    def test_persistent_sharing_error_has_finite_deadline_and_preserves_old_json(self) -> None:
        with patch("runtime_env.state.os.replace", side_effect=sharing_error(32)) as replace, \
                patch("runtime_env.state.time.monotonic", side_effect=[10.0, 10.1, 13.1]), \
                patch("runtime_env.state.time.sleep") as sleep:
            with self.assertRaises(PermissionError):
                write_json(self.path, {"heartbeat": 2})
        self.assertEqual(replace.call_count, 2)
        sleep.assert_called_once()
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])

    def test_unrelated_errors_are_not_retried(self) -> None:
        for error in (PermissionError("real access denial"), sharing_error(1314), OSError("disk failure")):
            with self.subTest(error=type(error).__name__, code=getattr(error, "winerror", None)), \
                    patch("runtime_env.state.os.replace", side_effect=error) as replace, \
                    patch("runtime_env.state.time.sleep") as sleep:
                with self.assertRaises(OSError):
                    write_json(self.path, {"heartbeat": 2})
                replace.assert_called_once()
                sleep.assert_not_called()
                self.assertEqual(self.path.read_bytes(), self.original)
                self.assertEqual(list(self.path.parent.glob("*.tmp")), [])

    @unittest.skipUnless(os.name == "nt", "Real Windows file sharing contract")
    def test_actual_windows_reader_can_release_before_replacement_deadline(self) -> None:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                      wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        handle = kernel.CreateFileW(str(self.path), 0x80000000, 0x3, None, 3, 0x80, None)
        self.assertNotEqual(handle, ctypes.c_void_p(-1).value, ctypes.get_last_error())
        errors: list[Exception] = []
        started = threading.Event()

        def writer() -> None:
            started.set()
            try:
                write_json(self.path, {"state": "running", "heartbeat": 2})
            except Exception as exc:
                errors.append(exc)

        thread = threading.Thread(target=writer)
        thread.start()
        try:
            self.assertTrue(started.wait(1))
            time.sleep(0.15)
            self.assertTrue(thread.is_alive(), "Writer failed before the transient reader released its handle")
            self.assertEqual(self.path.read_bytes(), self.original)
        finally:
            kernel.CloseHandle(handle)
            thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(json.loads(self.path.read_bytes())["heartbeat"], 2)
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])
