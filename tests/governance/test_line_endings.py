"""Keep checkout and git-blob controller installations byte-identical on Windows."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from git_governance.install import doctor, install  # noqa: E402
from git_governance.policy import Refused  # noqa: E402
from git_governance.repository import Repository  # noqa: E402


class GovernanceLineEndingTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="productflow-governance-eol-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        self.root = self.directory / "repo"
        self.root.mkdir()
        environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        environment.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(self.directory / "global.config"),
                           GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="Never")
        environment_patch = patch.dict(os.environ, environment, clear=True)
        environment_patch.start()
        self.addCleanup(environment_patch.stop)
        self.git("init", "--initial-branch=main")
        self.git("config", "user.name", "Governance tests")
        self.git("config", "user.email", "governance@example.invalid")
        self.git("config", "core.autocrlf", "true")
        self.git("remote", "add", "origin", "https://github.com/illusion-Thea/ProductFlow.git")
        self.checkout_source = self.root / "scripts/git_governance"
        self.checkout_source.mkdir(parents=True)
        self.controller_source = self.directory / "controller/git_governance"
        self.controller_source.mkdir(parents=True)

    def git(self, *arguments: str) -> bytes:
        result = subprocess.run(["git", "-C", str(self.root), *arguments], capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
        return result.stdout

    def prepare_sources(self, *, attributes: bool) -> None:
        if attributes:
            source = ROOT / ".gitattributes"
            (self.root / ".gitattributes").write_bytes(source.read_bytes() if source.exists() else b"")
        for source in (ROOT / "scripts/git_governance").glob("*.py"):
            (self.checkout_source / source.name).write_bytes(source.read_bytes().replace(b"\r\n", b"\n"))
        self.git("add", ".")
        self.git("commit", "-m", "line ending fixture")
        for target in self.checkout_source.glob("*.py"):
            target.unlink()
        self.git("checkout-index", "--all", "--force")
        for target in self.checkout_source.glob("*.py"):
            blob = self.git("show", f"HEAD:scripts/git_governance/{target.name}")
            (self.controller_source / target.name).write_bytes(blob)

    def test_autocrlf_checkout_and_blob_controller_share_hashes(self) -> None:
        self.prepare_sources(attributes=True)
        repository = Repository(self.root)
        with patch("git_governance.install.SOURCE", self.checkout_source):
            manifest = install(repository, Path(sys.executable))
        self.assertTrue(manifest["source_hashes"])
        for source in self.checkout_source.glob("*.py"):
            self.assertFalse(b"\r" in source.read_bytes(), f"Checkout contains CR: {source.name}")
            self.assertEqual(source.read_bytes(), (self.controller_source / source.name).read_bytes())
        with patch("git_governance.install.SOURCE", self.controller_source):
            self.assertTrue(doctor(repository)["healthy"])
            with (self.controller_source / "policy.py").open("ab") as source:
                source.write(b"\n# changed controller policy\n")
            with self.assertRaisesRegex(Refused, "source differs"):
                doctor(repository)

    def test_unpinned_checkout_reproduces_controller_hash_refusal(self) -> None:
        self.prepare_sources(attributes=False)
        repository = Repository(self.root)
        with patch("git_governance.install.SOURCE", self.checkout_source):
            install(repository, Path(sys.executable))
        self.assertIn(b"\r\n", (self.checkout_source / "policy.py").read_bytes())
        self.assertNotIn(b"\r", (self.controller_source / "policy.py").read_bytes())
        with patch("git_governance.install.SOURCE", self.controller_source):
            with self.assertRaisesRegex(Refused, "source differs"):
                doctor(repository)
