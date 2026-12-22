"""Install the small restart fix into an existing standalone manager without restarting services."""
from __future__ import annotations

import argparse
import ast
from pathlib import Path
from uuid import uuid4

_OLD_CHECK = "    assert data['source_sha'] == SHA and Path(data['code_root']) == CODE\n"
_PREVIOUS_CHECK = (
    "    if data['source_sha'] != SHA or Path(data['code_root']) != CODE:\n"
    "        raise RuntimeError('Manager source does not match manifest')\n"
)
_START_CHECK = (
    "    from restart_tools import validate_manager_manifest\n"
    "    validate_manager_manifest(data, CODE, SHA)\n"
)


def patch_manager(source: str) -> str:
    tree = ast.parse(source)
    start = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "start")
    lines = source.splitlines(keepends=True)
    old = "".join(lines[start.lineno - 1:start.end_lineno])
    if "start_missing(" in old:
        updated = old.replace(_OLD_CHECK, _START_CHECK, 1).replace(_PREVIOUS_CHECK, _START_CHECK, 1)
        return source.replace(old, updated, 1).replace("    validate_source(CODE, SHA)\n",
                              "    validate_source(CODE, SHA, data.get('source_tree_sha256'))\n", 1).replace(
            "                  lambda: write(ROOT / 'manifest.json', data), process_birth)",
            "                  process_birth)", 1)
    # Preserve the existing commands, environment, Redis readiness and per-role logging verbatim.
    commands = old[old.index("    commands = {"):old.index("    for name, cmd in commands.items():")]
    spawn = old[old.index("        with (ROOT / 'logs'"):old.index("    print(json.dumps(")]
    spawn += "        return data['processes'][name]\n"
    updated = (
        "def start():\n"
        "    from restart_tools import process_birth, start_missing, validate_source\n"
        "    data = read(ROOT / 'manifest.json')\n"
        + _START_CHECK
        + "    validate_source(CODE, SHA, data.get('source_tree_sha256'))\n"
        "    env = environment()\n"
        + commands
        + "    def launch(name, cmd):\n"
        + spawn.replace("process_identity(proc.pid)", "process_birth(proc.pid)")
        + "    start_missing(commands, data['processes'], launch,\n"
        + "                  process_birth)\n"
        + "    print(json.dumps({'started': list(data['processes']), 'url': 'http://127.0.0.1:29583/product-images'}))\n"
    )
    lines[start.lineno - 1:start.end_lineno] = [updated]
    result = "".join(lines)
    old_write = "    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')"
    if result.count(old_write) != 1:
        raise RuntimeError("Unexpected manager write function")
    result = result.replace(old_write, "    from restart_tools import write_json\n    write_json(path, value)")
    ast.parse(result)
    return result


def install(root: Path, backup: Path) -> None:
    manager = root / "manage.py"
    original = manager.read_text(encoding="utf-8")
    patched = patch_manager(original)
    backup.mkdir(parents=True, exist_ok=False)
    (backup / "manage-before.py").write_bytes(manager.read_bytes())
    helper = root / "restart_tools.py"
    if helper.exists():
        (backup / "restart_tools-before.py").write_bytes(helper.read_bytes())
    for path, content in [(helper, Path(__file__).with_name("restart_tools.py").read_bytes()),
                          (manager, patched.encode("utf-8"))]:
        temporary = path.with_name(path.name + "." + uuid4().hex + ".tmp")
        temporary.write_bytes(content)
        temporary.replace(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--backup", type=Path, required=True)
    args = parser.parse_args()
    install(args.root.resolve(), args.backup.resolve())
    print("Restart helpers installed; no services stopped or started")
