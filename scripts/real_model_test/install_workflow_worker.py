"""Install the repository-owned worker entrypoint into a local test manager."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re


WORKFLOW_WORKER_COMMAND = (
    "        'workflow_worker': [str(BACKEND_PYTHON), "
    "str(REPO / 'scripts/real_model_test/workflow_worker.py'), '--root', str(ROOT)],"
)
WORKFLOW_ROLE = "'workflow_worker'"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        required=True,
        type=Path,
        help="standalone test run directory containing manage.py and upgrade.py",
    )
    return parser.parse_args()


def _replace_once(text: str, old: str, new: str, *, path: Path) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"expected one installation anchor in {path}, found {count}")
    return text.replace(old, new, 1)


def _patch_manage(path: Path) -> bool:
    text = path.read_text(encoding="utf-8")
    line_pattern = re.compile(r"(?m)^\s*'workflow_worker':\s*\[.*\],$")
    if line_pattern.search(text):
        updated = line_pattern.sub(WORKFLOW_WORKER_COMMAND, text, count=1)
    else:
        anchor = (
            "        'api': [str(BACKEND_PYTHON), '-m', 'uvicorn', "
            "'productflow_backend.main:app', '--host', '127.0.0.1', '--port', '29582'],\n"
        )
        updated = _replace_once(text, anchor, anchor + WORKFLOW_WORKER_COMMAND + "\n", path=path)
    if updated == text:
        return False
    path.write_text(updated, encoding="utf-8")
    return True


def _patch_upgrade(path: Path) -> bool:
    text = path.read_text(encoding="utf-8")
    expected = "for role in ('web', 'api', 'publisher', 'scanner', 'workflow_worker', 'worker'):"
    if expected in text:
        return False
    old = "for role in ('web', 'api', 'publisher', 'scanner', 'worker'):"
    updated = _replace_once(text, old, expected, path=path)
    path.write_text(updated, encoding="utf-8")
    return True


def main() -> None:
    args = _parse_args()
    root = args.root.expanduser().resolve()
    manage_path = root / "manage.py"
    upgrade_path = root / "upgrade.py"
    for path in (manage_path, upgrade_path):
        if not path.is_file():
            raise SystemExit(f"missing standalone test file: {path}")

    changed = {
        "manage.py": _patch_manage(manage_path),
        "upgrade.py": _patch_upgrade(upgrade_path),
    }
    print(json.dumps({"root": str(root), "changed": changed}, ensure_ascii=False))


if __name__ == "__main__":
    main()
