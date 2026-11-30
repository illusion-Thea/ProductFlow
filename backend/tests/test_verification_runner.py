import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest


@pytest.fixture
def runner():
    spec = importlib.util.spec_from_file_location(
        "verify_runner", Path(__file__).resolve().parents[2] / "scripts/verify_m101.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def browser_gate(runner, tmp_path, monkeypatch):
    (tmp_path / "evidence").mkdir()
    data = {"run_root": str(tmp_path), "environment_id": "test-owned", "processes": {}}
    # The production constructor uses the real inside_run guard; this temporary
    # unit fixture has no native-service manifest or connections.
    monkeypatch.setattr(runner, "inside_run", lambda *_: None)
    events = []
    monkeypatch.setattr(runner, "pause_delivery", lambda *_: events.append("pause"))
    monkeypatch.setattr(runner, "resume_delivery", lambda *_: events.append("resume"))
    return runner.BrowserDeliveryGate(data), events


def request(gate, action, environment_id="test-owned"):
    (gate.root / f"{action}-request.json").write_text(json.dumps({
        "environment_id": environment_id, "action": action,
    }), encoding="utf-8")


def test_browser_delivery_validates_identity_before_process_control(runner, browser_gate):
    gate, events = browser_gate
    request(gate, "pause", "another-run")
    with pytest.raises(runner.IsolationError, match="request_mismatch"):
        gate.poll()
    gate.restore()
    assert events == []
    assert not (gate.root / "pause-ack.json").exists()


def test_browser_delivery_rejects_resume_before_pause(runner, browser_gate):
    gate, events = browser_gate
    request(gate, "resume")
    with pytest.raises(runner.IsolationError, match="out_of_order"):
        gate.poll()
    assert events == []


def test_browser_delivery_acknowledges_once_and_restores_after_failure(browser_gate):
    gate, events = browser_gate
    request(gate, "pause")
    gate.poll()
    gate.poll()
    assert events == ["pause"]
    assert (gate.root / "pause-ack.json").exists()
    gate.restore()
    gate.restore()
    assert events == ["pause", "resume"]
    assert (gate.root / "failure-recovery.json").exists()


def test_browser_delivery_success_does_not_resume_twice(browser_gate):
    gate, events = browser_gate
    request(gate, "pause")
    gate.poll()
    request(gate, "resume")
    gate.poll()
    gate.restore()
    assert events == ["pause", "resume"]
    assert gate.completed == ["pause", "resume"]


def test_pause_delivery_rejects_reused_pid_before_stopping_any_worker(runner, monkeypatch):
    data = {"processes": {
        "worker0": {"pid": 1, "creation_time": 100},
        "worker1": {"pid": 2, "creation_time": 200},
    }}
    stopped = []
    monkeypatch.setattr(runner, "preflight", lambda *_: None)
    monkeypatch.setattr(runner, "process_identity", lambda pid: 100 if pid == 1 else 999)
    monkeypatch.setattr(runner.os, "kill", lambda pid, *_: stopped.append(pid))
    with pytest.raises(runner.IsolationError, match="pid_reused"):
        runner.pause_delivery(data)
    assert stopped == []


@pytest.mark.skipif(os.name != "nt", reason="Native Windows browser process Job")
def test_browser_failure_restores_paused_delivery(runner, browser_gate, tmp_path, monkeypatch):
    gate, events = browser_gate
    (tmp_path / "tmp").mkdir()
    request(gate, "pause")
    gate.poll()
    monkeypatch.setattr(runner, "BrowserDeliveryGate", lambda _: gate)
    result = runner.run_supervised_browser(
        gate.data, [sys.executable, "-c", "raise SystemExit(7)"], tmp_path, os.environ.copy(),
    )
    assert result.returncode == 7
    assert events == ["pause", "resume"]


def test_partial_pause_failure_restores_owned_delivery(runner, monkeypatch):
    data = {"processes": {
        "worker0": {"pid": 1, "creation_time": 1}, "worker1": {"pid": 2, "creation_time": 2},
    }}
    events = []
    monkeypatch.setattr(runner, "preflight", lambda *_: None)
    monkeypatch.setattr(runner, "process_identity", lambda pid: pid)
    monkeypatch.setattr(runner, "resume_delivery", lambda *_: events.append("restore"))

    def stop(pid, _signal):
        events.append(pid)
        if pid == 2:
            raise PermissionError("injected stop failure")

    monkeypatch.setattr(runner.os, "kill", stop)
    with pytest.raises(PermissionError, match="injected stop failure"):
        runner.pause_delivery(data)
    assert events == [1, 2, "restore"]


@pytest.mark.skipif(os.name != "nt", reason="Native Windows browser process Job")
def test_browser_timeout_aborts_child_and_restores_delivery(runner, browser_gate, tmp_path, monkeypatch):
    gate, events = browser_gate
    (tmp_path / "tmp").mkdir()
    request(gate, "pause")
    gate.poll()
    monkeypatch.setattr(runner, "BrowserDeliveryGate", lambda _: gate)
    child = (
        "import os,time; from pathlib import Path; "
        "abort=Path(os.environ['M102_DELIVERY_GATE'])/'abort.json'\n"
        "while not abort.exists(): time.sleep(0.01)\n"
        "print('observed abort')"
    )
    result = runner.run_supervised_browser(
        gate.data, [sys.executable, "-c", child], tmp_path, os.environ.copy(), timeout_seconds=0,
    )
    assert result.returncode == 78
    assert b"observed abort" in result.stdout
    assert b"browser_verification_timed_out" in result.stdout
    assert events == ["pause", "resume"]
    evidence = json.loads((gate.root / "supervision-result.json").read_text(encoding="utf-8"))
    assert evidence["child_return_code"] == 0 and evidence["return_code"] == 78


@pytest.mark.skipif(os.name != "nt", reason="Native Windows browser process Job")
def test_browser_cannot_pass_without_delivery_handshake(runner, browser_gate, tmp_path, monkeypatch):
    gate, events = browser_gate
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(runner, "BrowserDeliveryGate", lambda _: gate)
    result = runner.run_supervised_browser(
        gate.data, [sys.executable, "-c", "pass"], tmp_path, os.environ.copy(),
    )
    assert result.returncode == 78
    assert b"handshake_incomplete" in result.stdout
    assert events == []
    evidence = json.loads((gate.root / "supervision-result.json").read_text(encoding="utf-8"))
    assert evidence["child_return_code"] == 0 and evidence["return_code"] == 78


def test_resume_delivery_skips_matching_live_processes(runner, monkeypatch):
    data = {"processes": {name: {"pid": i, "creation_time": i} for i, name in enumerate(runner.DELIVERY_PROCESSES)}}
    started = []
    monkeypatch.setattr(runner, "preflight", lambda *_: None)
    monkeypatch.setattr(runner, "child_environment", lambda *_: {})
    monkeypatch.setattr(runner, "process_identity", lambda pid: pid)
    monkeypatch.setattr(runner, "start_process", lambda *_a, **_k: started.append(True))
    runner.resume_delivery(data)
    assert started == []


def test_prepare_restarts_stopped_preflighted_run_without_reinitializing(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "verify_runner", Path(__file__).resolve().parents[2] / "scripts/verify_m101.py"
    )
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    (tmp_path / "private.json").write_text("{}")
    events = []
    data = {
        "run_root": str(tmp_path),
        "isolation_preflight_passed": True,
        "processes": {"postgres": {"pid": 123, "creation_time": 456}},
    }
    monkeypatch.setattr(runner, "offline_preflight", lambda *_a, **_k: events.append("offline"))
    monkeypatch.setattr(runner, "process_identity", lambda *_: (_ for _ in ()).throw(ProcessLookupError()))
    monkeypatch.setattr(runner, "start_postgres", lambda *_: events.append("restart-owned"))
    monkeypatch.setattr(runner, "finish_prepare", lambda *_: events.append("verify-existing-data"))

    def online(_):
        assert "restart-owned" in events, "online check cannot succeed before restarting stopped infrastructure"

    monkeypatch.setattr(runner, "preflight", online)
    runner.prepare(data)
    assert events == ["offline", "restart-owned", "verify-existing-data"]
