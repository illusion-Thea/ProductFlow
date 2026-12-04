"""Install immutable, committed control code outside disposable task worktrees."""
from __future__ import annotations

import os
from pathlib import Path

from git_governance.policy import Refused
from git_governance.repository import Repository

from .resources import execute
from .state import Registry, contained, digest, git, lock, system_environment, write_json


def install_controller(registry: Registry, code: Path) -> dict:
    repo = Repository(code)
    if git(code, "status", "--porcelain", "--untracked-files=all"):
        raise Refused("Commit and check the controller before installing it")
    sha, tools = repo.commit("HEAD"), registry.tools()
    with lock(registry.root / "controller.lock"):
        root = contained(registry.root / "controllers" / sha, registry.root)
        paths = repo.text("ls-tree", "-r", "--name-only", sha, "scripts").splitlines()
        paths = [p for p in paths if p.endswith(".py") and (
            p.startswith(("scripts/runtime_env/", "scripts/git_governance/"))
            or p in {"scripts/environment.py", "scripts/runtime_service.py", "scripts/verification_process_tree.py"})]
        if "scripts/environment.py" not in paths:
            raise Refused("Commit has no runtime controller")
        hashes = {}
        for relative in paths:
            target = contained(root / relative, registry.root)
            content = repo.run("show", f"{sha}:{relative}").stdout
            if target.exists() and target.read_bytes() != content:
                raise Refused("Installed controller content changed")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            hashes[relative] = digest(target)
        env = system_environment()
        env["UV_PROJECT_ENVIRONMENT"] = str(root / ".venv")
        execute([tools["uv"], "sync", "--directory", str(code / "backend"), "--python", tools["python"],
                 "--frozen", "--no-install-project"], env=env, timeout=300,
                output=registry.root / "evidence" / f"controller-{sha}.log")
        tools.update(controller_entry=str(root / "scripts/environment.py"),
                     controller_python=str(root / ".venv" / ("Scripts/python.exe" if os.name == "nt"
                                                             else "bin/python")), controller_sha=sha)
        write_json(root / "installed.json", {"source_sha": sha, "files": hashes,
                                             "lock_sha256": digest(code / "backend/uv.lock")})
        write_json(registry.root / "tools.json", tools)
        return {"controller_sha": sha, "entry": tools["controller_entry"]}
