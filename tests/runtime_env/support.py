import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from runtime_env.state import Registry, git, write_json  # noqa: E402


def fixture(root: Path):
    code = root / "code"
    code.mkdir()
    git(code, "init", "-b", "feat/task")
    git(code, "config", "user.name", "Runtime Test")
    git(code, "config", "user.email", "runtime@example.invalid")
    for relative, content in {
        "backend/src/productflow_backend/config.py": "PF_RUNTIME_CONTRACT = True\n",
        "backend/uv.lock": "test lock\n", "web/pnpm-lock.yaml": "test lock\n",
        ".gitignore": "ignored/\nweb/node_modules/\nreports/\n",
    }.items():
        path = code / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    git(code, "add", ".")
    git(code, "commit", "-m", "test: fixture")
    registry = Registry(root / "state")
    value = {
        "format": 1, "id": "task", "kind": "task", "token": "a" * 12, "state": "registered",
        "root": str(registry.manifest_path("task").parent), "code_root": str(code), "branch": "feat/task",
        "source_sha": git(code, "rev-parse", "HEAD"),
        "git_common": git(code, "rev-parse", "--path-format=absolute", "--git-common-dir"),
        "ports": {"api": 39101, "web": 39102, "redis": 39103},
        "database": {"name": "pf_" + "a" * 12, "app": "pf_" + "a" * 12 + "_app",
                     "migrator": "pf_" + "a" * 12 + "_migrator"},
        "queue_namespace": "pf_" + "a" * 12, "rebuildable": [], "evidence_paths": [],
    }
    value.update(storage=str(Path(value["root"]) / "storage"), redis_dir=str(Path(value["root"]) / "redis"))
    registry.save(value)
    write_json(registry.root / "tools.json", {"postgres_port": 39100, "node": sys.executable, "cluster_id": "123"})
    write_json(registry.root / "cluster-secret.json", {"receipt_key": "ab" * 32})
    write_json(Path(value["root"]) / "secrets.json", {key: key + "-test-private" for key in
               ("app", "migrator", "redis_app", "redis_admin", "admin_access", "settings_access", "session")})
    return registry, value, code
