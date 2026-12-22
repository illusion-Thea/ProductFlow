from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/real_model_test"))
from install_restart_tools import patch_manager  # noqa: E402
from restart_tools import (  # noqa: E402
    capture_trees,
    owned_alive,
    process_birth,
    recovering_restart,
    service_alive,
    start_missing,
    validate_manager_source,
    validate_source,
    wait_stopped,
)


def frozen(path):
    path.mkdir(parents=True)
    file = path / "backend/src/app.py"
    file.parent.mkdir(parents=True)
    file.write_text("value = 1\n")
    files = {"backend/src/app.py": hashlib.sha256(file.read_bytes()).hexdigest()}
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    (path / "source-manifest.json").write_text(json.dumps({
        "base_source_sha": "approved", "files": files, "source_tree_sha256": digest,
    }))
    return digest


class Cluster:
    def __init__(self, tmp_path):
        self.manager = SimpleNamespace(CODE=tmp_path / "code", SHA="approved", ROOT=tmp_path,
                                       environment=lambda: {})
        digest = frozen(self.manager.CODE)
        self.manager.read = lambda path: {
            "source_sha": "approved", "code_root": str(self.manager.CODE), "source_tree_sha256": digest,
        }
        self.records = {role: {"pid": i, "creation_time": i * 10}
                        for i, role in enumerate(("redis", "api", "worker", "scanner", "web"), 1)}
        self.running = {p["pid"]: p["creation_time"] for p in self.records.values()}
        self.next_pid = 100
        self.stopped, self.started = [], []
        self.operations = [{"id": "accepted", "state": "running", "attempt": "original", "model_calls": 1}]

    def identity(self, pid):
        if pid not in self.running:
            raise ProcessLookupError(pid)
        return self.running[pid]

    def stop(self, pid, birth):
        assert self.running[pid] == birth
        self.stopped.append(pid)
        del self.running[pid]

    def launch(self, role, command):
        assert command == role
        self.next_pid += 1
        record = {"pid": self.next_pid, "creation_time": self.next_pid * 10}
        self.running[record["pid"]] = record["creation_time"]
        self.started.append(role)
        return record

    def resume(self, _=None):
        start_missing({key: key for key in self.records}, self.records, self.launch, self.identity)

    def guard(self, tmp_path):
        return recovering_restart(self.manager, tmp_path / "evidence", recover=self.resume, identity=self.identity)


def test_concurrent_submission_restores_entrypoints_and_retains_workers(tmp_path):
    cluster = Cluster(tmp_path)
    worker = dict(cluster.records["worker"])
    with pytest.raises(RuntimeError, match="new accepted work"), cluster.guard(tmp_path) as restart:
        for role in ("web", "api"):
            restart.stop(role, [cluster.records[role]], cluster.stop)
        raise RuntimeError("new accepted work")
    assert set(cluster.started) == {"web", "api"}
    assert cluster.records["worker"] == worker and owned_alive(worker, cluster.identity)
    assert cluster.operations == [{"id": "accepted", "state": "running", "attempt": "original", "model_calls": 1}]
    cluster.resume()
    assert len(cluster.started) == 2
    report = json.loads(next((tmp_path / "evidence").glob("restart-*.json")).read_text())
    assert report["status"] == "recovered" and len(report["stops"]) == 2


@pytest.mark.parametrize("failure", ["stop-before", "stop-after", "post-stop-validation", "start", "health"])
def test_failures_recover_missing_roles_without_duplicate_launch(tmp_path, failure):
    cluster = Cluster(tmp_path)

    def stop(pid, birth):
        if failure == "stop-before":
            raise OSError("injected")
        cluster.stop(pid, birth)
        if failure == "stop-after":
            raise OSError("injected")

    with pytest.raises((OSError, RuntimeError), match="injected"), cluster.guard(tmp_path) as restart:
        for role in ("web", "api", "worker", "scanner"):
            restart.stop(role, [cluster.records[role]], stop)
        if failure in {"start", "health"}:
            # A partial successful start is retained by the compensating start.
            cluster.records["api"] = cluster.launch("api", "api")
        raise RuntimeError("injected")
    assert all(service_alive(p, cluster.identity) for p in cluster.records.values())
    assert len(cluster.started) == len(set(cluster.started))
    assert cluster.operations[0]["model_calls"] == 1


def test_persistent_start_failure_does_not_block_other_roles_and_resume_is_idempotent(tmp_path):
    cluster = Cluster(tmp_path)
    cluster.running.clear()

    def launch(role, command):
        if role == "api":
            raise OSError("API executable temporarily unavailable")
        return cluster.launch(role, command)

    with pytest.raises(ExceptionGroup):
        start_missing({r: r for r in cluster.records}, cluster.records, launch, cluster.identity)
    assert set(cluster.started) == {"redis", "worker", "scanner", "web"}
    cluster.resume()
    cluster.resume()
    assert cluster.started.count("api") == 1 and len(cluster.started) == 5


def test_query_exit_pid_reuse_and_orphaned_owned_child(tmp_path):
    cluster = Cluster(tmp_path)
    original = dict(cluster.records["api"])
    cluster.running[original["pid"]] += 1  # Unrelated process reused the PID.
    assert not owned_alive(original, cluster.identity)
    wait_stopped([original], cluster.identity, timeout=0)
    cluster.resume()
    assert cluster.started == ["api"] and original["pid"] not in cluster.stopped
    cluster.running.pop(cluster.records["worker"]["pid"])
    child = {"pid": 777, "creation_time": 778}
    cluster.running[777] = 778
    cluster.records["worker"]["children"] = [child]
    cluster.resume()
    assert cluster.started == ["api"]  # No duplicate worker while its actual child lives.
    assert not owned_alive({"pid": 999, "creation_time": 999}, cluster.identity)


def test_capture_ignores_disappearing_process_and_keeps_child_identity(tmp_path):
    cluster = Cluster(tmp_path)
    parent = cluster.records["worker"]
    cluster.running[61] = 601
    inventory = [{"ProcessId": 61, "ParentProcessId": parent["pid"]},
                 {"ProcessId": 62, "ParentProcessId": parent["pid"]}]
    trees = capture_trees({"processes": cluster.records}, inventory, cluster.identity)
    assert trees["worker"] == [{"pid": parent["pid"], "creation_time": parent["creation_time"]},
                                {"pid": 61, "creation_time": 601}]
    assert cluster.records["worker"]["children"] == [{"pid": 61, "creation_time": 601}]


@pytest.mark.parametrize("change", ["content", "extra", "missing", "manifest"])
def test_bad_frozen_package_is_rejected_before_any_service_stop(tmp_path, change):
    cluster = Cluster(tmp_path)
    code = cluster.manager.CODE
    if change == "content":
        (code / "backend/src/app.py").write_text("changed")
    elif change == "extra":
        (code / "backend/src/extra.py").write_text("extra")
    elif change == "missing":
        (code / "backend/src/app.py").unlink()
    else:
        value = json.loads((code / "source-manifest.json").read_text())
        value["source_tree_sha256"] = "b" * 64
        (code / "source-manifest.json").write_text(json.dumps(value))
    with pytest.raises(RuntimeError), cluster.guard(tmp_path):
        pytest.fail("Preflight should reject before entering shutdown")
    assert cluster.stopped == cluster.started == []


@pytest.mark.parametrize("change", ["unstaged", "staged", "untracked", "ignored-source"])
def test_git_source_checks_staged_unstaged_and_extra_runtime_inputs(tmp_path, change):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args], text=True).strip()
    git("init")
    git("config", "user.name", "Restart Test")
    git("config", "user.email", "restart@example.invalid")
    file = tmp_path / "backend/src/app.py"
    file.parent.mkdir(parents=True)
    file.write_text("version = 1\n")
    (tmp_path / ".gitignore").write_text("backend/src/ignored.py\n")
    git("add", ".")
    git("commit", "-m", "test: approved source")
    sha = git("rev-parse", "HEAD")
    validate_source(tmp_path, sha)
    if change in {"unstaged", "staged"}:
        file.write_text("version = 2\n")
        if change == "staged":
            git("add", ".")
    else:
        file.with_name("ignored.py" if change == "ignored-source" else "added.py").write_text("extra = True\n")
    with pytest.raises((RuntimeError, subprocess.CalledProcessError)):
        validate_source(tmp_path, sha)
    optimized = subprocess.run([
        sys.executable, "-O", "-c",
        "import sys; from pathlib import Path; from restart_tools import validate_source; "
        "validate_source(Path(sys.argv[1]), sys.argv[2])", str(tmp_path), sha,
    ], cwd=Path(__file__).resolve().parents[2] / "scripts/real_model_test", capture_output=True, text=True)
    assert optimized.returncode != 0 and ("Untracked runtime input" in optimized.stderr
                                         or "CalledProcessError" in optimized.stderr)


def test_activation_failure_restores_control_files_but_not_business_data(tmp_path):
    cluster = Cluster(tmp_path)
    names = ("manage.py", "web.mjs", "manifest.json")
    for name in names:
        (tmp_path / name).write_text("original " + name)
    business = tmp_path / "business.txt"
    business.write_text("accepted work")
    with pytest.raises(OSError), cluster.guard(tmp_path) as restart, restart.activation():
        (tmp_path / "manage.py").write_text("partial switch")
        business.write_text("work continued")
        raise OSError("copy failed")
    assert all((tmp_path / name).read_text() == "original " + name for name in names)
    assert business.read_text() == "work continued"


def test_candidate_manager_is_checked_before_switch(tmp_path):
    code = tmp_path / "release"
    source = f"CODE = Path({str(code)!r})\nSHA = 'approved'\nBUILD = 'build'\n"
    validate_manager_source(source, code, "approved", "build")
    with pytest.raises(RuntimeError):
        validate_manager_source(source, tmp_path / "other", "approved", "build")
    frozen(code)
    with pytest.raises(RuntimeError, match="Unexpected frozen build"):
        validate_source(code, "approved", "b" * 64)


def test_recovery_failure_retains_partial_services_for_later_resume(tmp_path):
    cluster = Cluster(tmp_path)

    def failed_recovery(manager):
        raise OSError("temporarily unavailable")

    with pytest.raises(BaseExceptionGroup):
        with recovering_restart(cluster.manager, tmp_path / "evidence", recover=failed_recovery,
                                identity=cluster.identity) as restart:
            restart.stop("web", [cluster.records["web"]], cluster.stop)
            raise OSError("shutdown check failed")
    report = json.loads(next((tmp_path / "evidence").glob("restart-*.json")).read_text())
    assert report["status"] == "recovery_failed"
    cluster.resume()
    assert cluster.started == ["web"] and cluster.operations[0]["model_calls"] == 1


def test_normal_restart_and_native_process_exit(tmp_path):
    cluster = Cluster(tmp_path)
    with cluster.guard(tmp_path) as restart:
        for role in ("web", "api", "worker", "scanner"):
            restart.stop(role, [cluster.records[role]], cluster.stop)
        cluster.resume()
    assert set(cluster.started) == {"web", "api", "worker", "scanner"}
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        record = {"pid": child.pid, "creation_time": process_birth(child.pid)}
        assert owned_alive(record)
        child.terminate()
        child.wait(timeout=10)
        assert not owned_alive(record)  # Even while Windows Popen still retains its process handle.
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=10)


@pytest.mark.parametrize("flags", [[], ["-O"]], ids=["normal", "optimized"])
def test_preflight_also_runs_in_optimized_python(tmp_path, flags):
    code = tmp_path / "code"
    digest = frozen(code)
    script = """
import subprocess, sys
from pathlib import Path
from types import SimpleNamespace
from restart_tools import recovering_restart, validate_manager_source, validate_source

root = Path(sys.argv[1])
code = root / 'code'
data = {'code_root': str(code), 'source_sha': 'approved', 'source_tree_sha256': sys.argv[2]}
manager = SimpleNamespace(CODE=code, SHA='approved', ROOT=root, environment=lambda: {}, read=lambda path: data)
validate_source(code, manager.SHA, sys.argv[2])
stops = []
def rejected():
    try:
        with recovering_restart(manager, root / 'evidence'):
            stops.append('stop')
    except (RuntimeError, subprocess.CalledProcessError):
        if not stops:
            return
    sys.exit('preflight did not reject before shutdown')

with recovering_restart(manager, root / 'evidence'):
    pass
for key in ('source_sha', 'code_root'):
    original = data[key]
    data[key] = 'wrong'
    rejected()
    data[key] = original
manager.SHA = data['source_sha'] = 'wrong'
rejected()
manager.SHA = data['source_sha'] = 'approved'
file = code / 'backend/src/app.py'
extra = file.with_name('extra.py')
extra.write_text('extra')
rejected()
extra.unlink()
file.write_text('edited')
rejected()
file.unlink()
rejected()
for field in ('CODE', 'SHA', 'BUILD'):
    values = dict(CODE=str(code), SHA='approved', BUILD='release')
    values[field] = 'wrong'
    candidate = "CODE = Path({CODE!r})\\nSHA = {SHA!r}\\nBUILD = {BUILD!r}".format(**values)
    try:
        validate_manager_source(candidate, code, manager.SHA, 'release')
    except RuntimeError:
        continue
    sys.exit('incorrect manager accepted: ' + field)
"""
    subprocess.run([sys.executable, *flags, "-c", script, str(tmp_path), digest], check=True,
                   cwd=Path(__file__).resolve().parents[2] / "scripts/real_model_test")


@pytest.mark.parametrize("previous", [
    "    assert data['source_sha'] == SHA and Path(data['code_root']) == CODE",
    "    if data['source_sha'] != SHA or Path(data['code_root']) != CODE:\n"
    "        raise RuntimeError('Manager source does not match manifest')",
])
def test_manager_patch_upgrades_previous_install_once(previous):
    source = f"""def start():
    data = read(ROOT / 'manifest.json')
{previous}
    validate_source(CODE, SHA)
    start_missing()
"""
    updated = patch_manager(source)
    assert updated == patch_manager(updated)
    assert "assert " not in updated
    assert updated.count("validate_manager_manifest(") == 1
    assert updated.count("validate_source(") == 1
    assert "data.get('source_tree_sha256')" in updated
    globals_ = dict(ROOT=Path("."), CODE=Path("."), SHA="approved", read=lambda path: {"source_sha": "wrong"})
    exec(compile(updated, "<test-manager>", "exec", optimize=1), globals_)
    with pytest.raises(RuntimeError):
        globals_["start"]()
