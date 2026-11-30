"""Own one Windows browser process family, including orphaned descendants.

Create the root suspended, assign it to a non-inheritable anonymous Job, then
resume its initial thread. No process can spawn outside the Job before admission.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import time
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path
from typing import BinaryIO


class BasicLimit(ctypes.Structure):
    _fields_ = [
        ("ProcessTime", ctypes.c_int64), ("JobTime", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
        ("MinWorkingSet", ctypes.c_size_t), ("MaxWorkingSet", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD), ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
    ]


class ExtendedLimit(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", BasicLimit), ("IoInfo", ctypes.c_uint64 * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class Accounting(ctypes.Structure):
    _fields_ = [
        ("UserTime", ctypes.c_int64), ("KernelTime", ctypes.c_int64),
        ("PeriodUserTime", ctypes.c_int64), ("PeriodKernelTime", ctypes.c_int64),
        ("PageFaults", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD), ("TerminatedProcesses", wintypes.DWORD),
    ]


class ThreadEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("threadId", wintypes.DWORD),
        ("processId", wintypes.DWORD), ("basePriority", wintypes.LONG),
        ("deltaPriority", wintypes.LONG), ("flags", wintypes.DWORD),
    ]


def windows_api():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle, dword, boolean, pointer = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, ctypes.c_void_p
    signatures = {
        "CreateJobObjectW": ([pointer, wintypes.LPCWSTR], handle),
        "SetInformationJobObject": ([handle, ctypes.c_int, pointer, dword], boolean),
        "AssignProcessToJobObject": ([handle, handle], boolean),
        "QueryInformationJobObject": ([handle, ctypes.c_int, pointer, dword, pointer], boolean),
        "TerminateJobObject": ([handle, wintypes.UINT], boolean),
        "IsProcessInJob": ([handle, handle, ctypes.POINTER(boolean)], boolean),
        "OpenProcess": ([dword, boolean, dword], handle),
        "GetProcessTimes": ([handle] + [ctypes.POINTER(wintypes.FILETIME)] * 4, boolean),
        "WaitForSingleObject": ([handle, dword], dword),
        "TerminateProcess": ([handle, wintypes.UINT], boolean),
        "CloseHandle": ([handle], boolean),
        "CreateToolhelp32Snapshot": ([dword, dword], handle),
        "Thread32First": ([handle, ctypes.POINTER(ThreadEntry)], boolean),
        "Thread32Next": ([handle, ctypes.POINTER(ThreadEntry)], boolean),
        "OpenThread": ([dword, boolean, dword], handle),
        "GetProcessIdOfThread": ([handle], dword),
        "ResumeThread": ([handle], dword),
    }
    for name, (arguments, result) in signatures.items():
        function = getattr(kernel, name)
        function.argtypes, function.restype = arguments, result
    return kernel


def checked(result):
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())
    return result


class BrowserProcessTree:
    def __init__(self, identity_reader: Callable[[int], int]):
        if os.name != "nt":
            raise RuntimeError("native_browser_process_tree_requires_windows")
        self.kernel = windows_api()
        self.identity_reader = identity_reader
        self.job = None
        self.process: subprocess.Popen | None = None
        self.root_handle = None
        self.assigned = False
        self.handles: dict[int, int] = {}
        self.records: dict[int, dict] = {}
        self.report: dict = {"mechanism": "windows_job", "job_empty": False, "processes": [], "errors": []}

    def creation_time(self, handle: int) -> int:
        values = [wintypes.FILETIME() for _ in range(4)]
        checked(self.kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in values)))
        return values[0].dwHighDateTime << 32 | values[0].dwLowDateTime

    def prepare_job(self) -> None:
        # NULL security attributes: the anonymous handle cannot be inherited or
        # reopened by name. Neither breakaway flag is enabled.
        self.job = checked(self.kernel.CreateJobObjectW(None, None))
        limits = ExtendedLimit()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        checked(self.kernel.SetInformationJobObject(self.job, 9, ctypes.byref(limits), ctypes.sizeof(limits)))

    def assign_root(self) -> None:
        checked(self.kernel.AssignProcessToJobObject(self.job, self.root_handle))
        self.assigned = True

    def resume_root(self) -> None:
        assert self.process is not None
        snapshot = self.kernel.CreateToolhelp32Snapshot(0x4, 0)  # TH32CS_SNAPTHREAD
        if snapshot == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        thread_ids = []
        try:
            entry = ThreadEntry()
            entry.dwSize = ctypes.sizeof(entry)
            present = self.kernel.Thread32First(snapshot, ctypes.byref(entry))
            while present:
                if entry.processId == self.process.pid:
                    thread_ids.append(entry.threadId)
                present = self.kernel.Thread32Next(snapshot, ctypes.byref(entry))
            if ctypes.get_last_error() != 18:  # ERROR_NO_MORE_FILES
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            checked(self.kernel.CloseHandle(snapshot))
        if len(thread_ids) != 1:
            raise RuntimeError("suspended_browser_initial_thread_not_unique")
        thread = checked(self.kernel.OpenThread(0x0802, False, thread_ids[0]))  # QUERY_LIMITED + SUSPEND_RESUME
        try:
            if self.kernel.GetProcessIdOfThread(thread) != self.process.pid:
                raise RuntimeError("browser_thread_owner_mismatch")
            if self.creation_time(self.root_handle) != self.records[self.process.pid]["creation_time"]:
                raise RuntimeError("browser_root_identity_mismatch")
            if self.kernel.ResumeThread(thread) != 1:
                raise RuntimeError("browser_initial_thread_resume_failed")
        finally:
            checked(self.kernel.CloseHandle(thread))

    def start(self, command: list[str], cwd: Path, env: dict, output: BinaryIO) -> subprocess.Popen:
        self.prepare_job()
        self.process = subprocess.Popen(
            command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW | 0x4,  # CREATE_SUSPENDED
        )
        # CPython's Windows Popen retains the exact CreateProcess handle. Keeping
        # that handle prevents a PID reuse race, including failed Job assignment.
        self.root_handle = int(self.process._handle)
        creation = self.creation_time(self.root_handle)
        self.records[self.process.pid] = {"pid": self.process.pid, "creation_time": creation, "root": True}
        if self.identity_reader(self.process.pid) != creation:
            raise RuntimeError("browser_root_identity_mismatch")
        self.assign_root()
        self.resume_root()
        return self.process

    def accounting(self) -> dict:
        value = Accounting()
        checked(self.kernel.QueryInformationJobObject(self.job, 1, ctypes.byref(value), ctypes.sizeof(value), None))
        return {"total_processes": value.TotalProcesses, "active_processes": value.ActiveProcesses}

    def member_pids(self) -> list[int]:
        capacity = 16
        while capacity <= 16384:
            buffer = ctypes.create_string_buffer(8 + ctypes.sizeof(ctypes.c_size_t) * capacity)
            if self.kernel.QueryInformationJobObject(self.job, 3, buffer, ctypes.sizeof(buffer), None):
                count = wintypes.DWORD.from_buffer(buffer, 4).value
                return list((ctypes.c_size_t * count).from_buffer(buffer, 8))
            if ctypes.get_last_error() != 234:  # ERROR_MORE_DATA
                raise ctypes.WinError(ctypes.get_last_error())
            capacity *= 2
        raise RuntimeError("browser_job_member_limit_exceeded")

    def capture_members(self) -> None:
        for pid in self.member_pids():
            if pid in self.records:
                continue
            handle = self.kernel.OpenProcess(0x101000, False, pid)  # SYNCHRONIZE + QUERY_LIMITED_INFORMATION
            if not handle:
                if ctypes.get_last_error() == 87:  # already exited
                    continue
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                belongs = wintypes.BOOL()
                checked(self.kernel.IsProcessInJob(handle, self.job, ctypes.byref(belongs)))
                if not belongs.value:
                    raise RuntimeError("browser_job_member_identity_mismatch")
                creation = self.creation_time(handle)
                try:
                    current = self.identity_reader(pid)
                except ProcessLookupError:
                    continue
                if current != creation:
                    raise RuntimeError("browser_job_member_identity_mismatch")
                self.records[pid] = {"pid": pid, "creation_time": creation, "root": False}
                self.handles[pid] = handle
                handle = None
            finally:
                if handle:
                    checked(self.kernel.CloseHandle(handle))

    def terminate_job(self) -> None:
        checked(self.kernel.TerminateJobObject(self.job, 78))

    def close(self) -> dict:
        errors = self.report["errors"]

        def attempt(label, action):
            try:
                action()
            except Exception as error:
                errors.append(f"{label}: {type(error).__name__}: {error}")

        if self.job:
            attempt("member snapshot", self.capture_members)

            def drain():
                self.report["before_cleanup"] = self.accounting()
                self.terminate_job()
                deadline = time.monotonic() + 5
                while self.accounting()["active_processes"]:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("browser_job_did_not_empty")
                    time.sleep(0.025)
                self.report["after_cleanup"] = self.accounting()
                self.report["job_empty"] = True

            attempt("job termination", drain)
            # KILL_ON_JOB_CLOSE is also the fallback when explicit termination
            # fails. Such a cleanup still returns a failed verification.
            attempt("job handle close", lambda: checked(self.kernel.CloseHandle(self.job)))
            self.job = None
        if self.process:
            if not self.assigned and self.process.poll() is None:
                # The suspended root never ran. Terminate only its original held
                # CreateProcess handle, not a newly opened/reused numeric PID.
                attempt("unassigned root termination", lambda: checked(
                    self.kernel.TerminateProcess(self.root_handle, 78)
                ))
            attempt("root wait", lambda: self.process.wait(timeout=5))
            self.report["root_exit_code"] = self.process.returncode
            if self.root_handle and self.process.pid in self.records:
                self.records[self.process.pid]["exited"] = self.kernel.WaitForSingleObject(self.root_handle, 0) == 0
        for pid, handle in self.handles.items():
            self.records[pid]["exited"] = self.kernel.WaitForSingleObject(handle, 5000) == 0
            if not self.records[pid]["exited"]:
                errors.append(f"owned browser process did not exit: {pid}")
            attempt("process handle close", lambda handle=handle: checked(self.kernel.CloseHandle(handle)))
        self.handles.clear()
        self.report["processes"] = list(self.records.values())
        return self.report
