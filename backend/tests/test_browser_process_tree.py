import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Native Windows verification process ownership")


def load_runner():
    spec = importlib.util.spec_from_file_location(
        "verify_tree_runner", Path(__file__).resolve().parents[2] / "scripts/verify_m101.py"
    )
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    return runner


def identities(folder):
    return [json.loads(path.read_text(encoding="utf-8")) for path in folder.glob("*.json")]


def alive(runner, identity):
    try:
        return runner.process_identity(identity["pid"]) == identity["creation_time"]
    except ProcessLookupError:
        return False


def cleanup_fixture(runner, folder):
    # The red test leaves descendants behind. Only terminate this fixture's
    # recorded identities; never clean up by executable name or broad parent scan.
    records = identities(folder)
    for identity in reversed(records):
        if alive(runner, identity):
            os.kill(identity["pid"], signal.SIGTERM)
    deadline = time.monotonic() + 5
    while any(alive(runner, identity) for identity in records):
        assert time.monotonic() < deadline, "fixture cleanup failed"
        time.sleep(0.01)


@pytest.mark.parametrize("mode, expected_code", [("timeout", 78), ("normal", 0), ("abnormal", 7)])
def test_timeout_reaps_abort_ignoring_descendants_and_preserves_outsider(tmp_path, monkeypatch, mode, expected_code):
    runner = load_runner()
    for name in ("tmp", "evidence", "family", "outsider"):
        (tmp_path / name).mkdir()
    family = tmp_path / "family"
    fixture = Path(__file__).parent / "fixtures/browser_process_family.py"
    monkeypatch.setattr(runner, "inside_run", lambda *_: None)
    data = {"run_root": str(tmp_path), "environment_id": "tree-test", "processes": {}}
    gate = runner.BrowserDeliveryGate(data)
    events = []
    gate.paused = mode != "normal"
    gate.completed = ["pause", "resume"] if mode == "normal" else ["pause"]
    monkeypatch.setattr(runner, "BrowserDeliveryGate", lambda _: gate)
    monkeypatch.setattr(runner, "resume_delivery", lambda _: events.append("resume"))
    started = time.monotonic()

    def controlled_clock():
        assert time.monotonic() - started < 30, "fixture never reached timeout checkpoint"
        return 2 if (family / "ready").exists() else 0

    # Trigger the deadline only after all generations have registered identities;
    # this tests cleanup deterministically rather than machine startup speed.
    if mode == "timeout":
        monkeypatch.setattr(
            runner, "time", SimpleNamespace(monotonic=controlled_clock, sleep=time.sleep, time=time.time)
        )
    outsider = subprocess.Popen(
        [sys.executable, "-B", str(fixture), str(tmp_path / "outsider"), "outsider", "timeout"],
        creationflags=runner.CREATE_NO_WINDOW,
    )
    try:
        result = runner.run_supervised_browser(
            data, [sys.executable, "-B", str(fixture), str(family), "root", mode],
            tmp_path, os.environ.copy(), timeout_seconds=1 if mode == "timeout" else 30,
        )
        assert result.returncode == expected_code, result.stdout.decode()
        if mode == "timeout":
            assert b"browser_verification_timed_out" in result.stdout
            assert (gate.root / "abort.json").exists()
        assert events == ([] if mode == "normal" else ["resume"])
        assert (gate.root / "failure-recovery.json").exists() == (mode != "normal")
        records = identities(family)
        assert len(records) >= 5, "must create child and grandchild before timing out"
        survivors = [record for record in records if alive(runner, record)]
        assert not survivors, f"owned descendants survived supervisor return: {survivors}"
        assert outsider.poll() is None, "an independent same-executable process must remain alive"
        report = json.loads((gate.root / "process-tree.json").read_text(encoding="utf-8"))
        assert report["job_empty"] and not report["errors"]
        assert report["before_cleanup"]["total_processes"] >= 3
        assert report["after_cleanup"]["active_processes"] == 0
        assert all(row["exited"] for row in report["processes"])
        evidence = json.loads((gate.root / "supervision-result.json").read_text(encoding="utf-8"))
        assert evidence["child_return_code"] == report["root_exit_code"] == expected_code
        assert evidence["return_code"] == expected_code
    finally:
        cleanup_fixture(runner, family)
        cleanup_fixture(runner, tmp_path / "outsider")
        outsider.wait(timeout=5)


@pytest.fixture
def supervised_case(tmp_path, monkeypatch):
    runner = load_runner()
    for name in ("tmp", "evidence", "family"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(runner, "inside_run", lambda *_: None)
    data = {"run_root": str(tmp_path), "environment_id": "tree-test", "processes": {}}
    gate = runner.BrowserDeliveryGate(data)
    gate.paused = True
    gate.completed = ["pause"]
    events = []
    monkeypatch.setattr(runner, "BrowserDeliveryGate", lambda _: gate)
    monkeypatch.setattr(runner, "resume_delivery", lambda _: events.append("resume"))
    return runner, data, gate, events


@pytest.mark.parametrize("failure", ["job_setup", "spawn", "identity", "assignment", "resume", "after_spawn"])
def test_partial_startup_failure_reaps_owned_processes_and_restores_delivery(
    supervised_case, tmp_path, monkeypatch, failure,
):
    runner, data, gate, events = supervised_case
    tree_type = runner.BrowserProcessTree
    fixture = Path(__file__).parent / "fixtures/browser_process_family.py"
    family = tmp_path / "family"
    command = [sys.executable, "-B", str(fixture), str(family), "root", "timeout"]

    if failure == "spawn":
        command = [str(tmp_path / "missing-executable.exe")]
    elif failure == "identity":
        monkeypatch.setattr(runner, "process_identity", lambda _: -1)
    else:
        method = {"job_setup": "prepare_job", "assignment": "assign_root", "resume": "resume_root",
                  "after_spawn": "resume_root"}[failure]
        original = getattr(tree_type, method)

        def fail(self):
            if failure in {"job_setup", "after_spawn"}:
                original(self)
            if failure == "after_spawn":
                deadline = time.monotonic() + 20
                while not (family / "ready").exists():
                    assert time.monotonic() < deadline
                    time.sleep(0.01)
            raise RuntimeError(f"injected {failure} failure")

        monkeypatch.setattr(tree_type, method, fail)
    try:
        result = runner.run_supervised_browser(data, command, tmp_path, os.environ.copy())
        assert result.returncode == 78
        assert events == ["resume"]
        assert (gate.root / "abort.json").exists()
        assert (gate.root / "failure-recovery.json").exists()
        report = json.loads((gate.root / "process-tree.json").read_text(encoding="utf-8"))
        assert report["job_empty"]
        # Use the real reader even when admission's PID verification is injected.
        real_runner = load_runner()
        assert all(not alive(real_runner, row) for row in report["processes"])
        assert all(not alive(real_runner, row) for row in identities(family))
        evidence = json.loads((gate.root / "supervision-result.json").read_text(encoding="utf-8"))
        assert evidence["child_return_code"] == report.get("root_exit_code")
        assert evidence["return_code"] == 78
    finally:
        cleanup_fixture(load_runner(), family)


def test_failed_job_cleanup_remains_failure_and_close_handle_reaps_family(supervised_case, tmp_path, monkeypatch):
    runner, data, gate, events = supervised_case
    gate.completed = ["pause", "resume"]
    fixture = Path(__file__).parent / "fixtures/browser_process_family.py"
    family = tmp_path / "family"

    def fail(_):
        raise OSError("injected job termination failure")

    monkeypatch.setattr(runner.BrowserProcessTree, "terminate_job", fail)
    try:
        result = runner.run_supervised_browser(
            data, [sys.executable, "-B", str(fixture), str(family), "root", "normal"], tmp_path, os.environ.copy(),
        )
        assert result.returncode == 78
        assert b"injected job termination failure" in result.stdout
        assert events == ["resume"]
        assert all(not alive(runner, row) for row in identities(family))
        report = json.loads((gate.root / "process-tree.json").read_text(encoding="utf-8"))
        assert report["errors"] and not report["job_empty"]
        assert all(row["exited"] for row in report["processes"])
        evidence = json.loads((gate.root / "supervision-result.json").read_text(encoding="utf-8"))
        assert evidence["child_return_code"] == 0 and evidence["return_code"] == 78
    finally:
        cleanup_fixture(runner, family)


def test_delivery_restore_failure_keeps_process_cleanup_and_failure_evidence(supervised_case, tmp_path, monkeypatch):
    runner, data, gate, _events = supervised_case

    def fail(_):
        raise OSError("injected delivery restore failure")

    monkeypatch.setattr(runner, "resume_delivery", fail)
    result = runner.run_supervised_browser(
        data, [sys.executable, "-c", "print('original child failure'); raise SystemExit(7)"],
        tmp_path, os.environ.copy(),
    )
    assert result.returncode == 78
    assert b"original child failure" in result.stdout
    assert b"injected delivery restore failure" in result.stdout
    report = json.loads((gate.root / "process-tree.json").read_text(encoding="utf-8"))
    assert report["job_empty"] and all(row["exited"] for row in report["processes"])
    assert report["root_exit_code"] == 7
    evidence = json.loads((gate.root / "supervision-result.json").read_text(encoding="utf-8"))
    assert evidence["child_return_code"] == 7 and evidence["return_code"] == 78
