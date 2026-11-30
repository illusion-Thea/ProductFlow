"""Small Git adapter; subprocesses never use a shell."""

import os
import subprocess
from pathlib import Path

from .policy import Refused


class Repository:
    def __init__(self, directory: Path):
        self.root = directory.resolve()
        self.root = Path(self.text("rev-parse", "--show-toplevel")).resolve()
        self.common = Path(self.text("rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
        self.gitdir = self.path(".")
        self.local = self.common / "productflow-governance"

    def run(self, *args: str, check: bool = True, input_data: bytes | None = None) -> subprocess.CompletedProcess:
        result = subprocess.run(
            ["git", "-C", str(self.root), *args], input=input_data, capture_output=True, check=False,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"},
        )
        if check and result.returncode:
            raise Refused(result.stderr.decode("utf-8", errors="replace").strip() or "Git operation failed")
        return result

    def text(self, *args: str, check: bool = True) -> str:
        return self.run(*args, check=check).stdout.decode("utf-8", errors="surrogateescape").strip()

    def path(self, name: str) -> Path:
        return Path(self.text("rev-parse", "--path-format=absolute", "--git-path", name)).resolve()

    def branch(self) -> str:
        return self.text("symbolic-ref", "--quiet", "--short", "HEAD", check=False)

    def commit(self, name: str) -> str:
        return self.text("rev-parse", "--verify", "--end-of-options", name + "^{commit}")

    def branch_exists(self, name: str) -> bool:
        return self.run("show-ref", "--verify", "--quiet", "refs/heads/" + name, check=False).returncode == 0

    def validate_name(self, name: str) -> None:
        if name.startswith("-") or self.run("check-ref-format", "refs/heads/" + name, check=False).returncode:
            raise Refused("Invalid branch name")
