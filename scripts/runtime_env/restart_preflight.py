"""Clear only a proved dead supervisor's lock before a scheduled runtime restart."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from git_governance.policy import Refused  # noqa: E402

from runtime_env.services import alive, process_birth  # noqa: E402
from runtime_env.state import Registry, lock, read_json  # noqa: E402


def prepare_restart(registry: Registry, name: str) -> bool:
    if name == "postgres":
        owner = registry.root
        path = owner / "postgres-host.lock"
        record_path = owner / "launchers/postgres-scheduled-host.json"
    else:
        value = registry.load(name)
        owner = Path(value["root"])
        path = owner / "service.lock"
        record_path = owner / "active.json"
    with lock(owner / "operation.lock"):
        if not path.exists():
            return False
        if path.is_symlink():
            raise Refused("Supervisor lock is a link; manual inspection required")
        record = read_json(record_path)
        expected_pid = record.get("host_pid" if name == "postgres" else "pid")
        identities = [] if name == "postgres" else [record, *record.get("services", {}).values()]
        prior_pid = int(path.read_text())
        if prior_pid != expected_pid or any(alive(item) for item in identities):
            raise Refused("Supervisor/children may still be active; restart refused")
        try:
            process_birth(prior_pid)
        except ProcessLookupError:
            pass
        else:
            raise Refused("Lock PID exists or was reused; restart refused")
        path.unlink()
        return True


if __name__ == "__main__":
    try:
        prepare_restart(Registry(Path(sys.argv[1])), sys.argv[2])
    except Exception as error:
        print("Scheduled restart preflight refused: " + type(error).__name__, file=sys.stderr)
        sys.exit(1)
