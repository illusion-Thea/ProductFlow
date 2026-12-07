"""Keep Git checkouts, stored blobs and governance installations byte-consistent."""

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
        self.controller_source = self.directory / "controller/git_governance"
        self.controller_source.mkdir(parents=True)

    def git(self, *arguments: str) -> bytes:
        result = subprocess.run(["git", "-C", str(self.root), *arguments], capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
        return result.stdout

    def prepare_sources(self, *, attributes: bool) -> None:
        self.fixtures = {
            "scripts/governance.py": (ROOT / "scripts/governance.py").read_bytes().replace(b"\r\n", b"\n"),
            "docs/notes.txt": b"First line\nSecond line\n",
            "assets/sample.bin": b"\x00binary fixture\r\npayload\xff\r\n",
        }
        if attributes:
            self.fixtures[".gitattributes"] = (ROOT / ".gitattributes").read_bytes()
        for source in sorted((ROOT / "scripts/git_governance").glob("*.py")):
            self.fixtures[f"scripts/git_governance/{source.name}"] = source.read_bytes().replace(b"\r\n", b"\n")
        for relative, content in self.fixtures.items():
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        self.git("add", ".")
        self.git("commit", "-m", "line ending fixture")
        # Force every fixture through checkout; existing files could hide conversion bugs.
        for relative in self.fixtures:
            (self.root / relative).unlink()
        self.git("checkout-index", "--all", "--force")
        for target in self.checkout_source.glob("*.py"):
            blob = self.git("show", f"HEAD:scripts/git_governance/{target.name}")
            (self.controller_source / target.name).write_bytes(blob)

    def test_autocrlf_checkout_preserves_text_and_binary_bytes(self) -> None:
        self.prepare_sources(attributes=True)
        for relative, expected in self.fixtures.items():
            with self.subTest(path=relative):
                content = (self.root / relative).read_bytes()
                self.assertEqual(content, expected)
                self.assertEqual(content, self.git("show", f"HEAD:{relative}"))
                if relative == "assets/sample.bin":
                    self.assertIn(b"\x00", content)
                    self.assertIn(b"\r\n", content)
                else:
                    self.assertIn(b"\n", content)
                    self.assertNotIn(b"\r", content)
        repository = Repository(self.root)
        with patch("git_governance.install.SOURCE", self.checkout_source):
            manifest = install(repository, Path(sys.executable))
        self.assertTrue(manifest["source_hashes"])
        for source in self.checkout_source.glob("*.py"):
            with self.subTest(module=source.name):
                installed = Path(manifest["install"]) / "git_governance" / source.name
                self.assertEqual(source.read_bytes(), installed.read_bytes())
                self.assertEqual(source.read_bytes(), (self.controller_source / source.name).read_bytes())
        with patch("git_governance.install.SOURCE", self.controller_source):
            self.assertTrue(doctor(repository)["healthy"])

    def test_changed_controller_source_is_rejected(self) -> None:
        self.prepare_sources(attributes=True)
        repository = Repository(self.root)
        with patch("git_governance.install.SOURCE", self.checkout_source):
            install(repository, Path(sys.executable))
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
        for relative in ("scripts/governance.py", "scripts/git_governance/policy.py", "docs/notes.txt"):
            with self.subTest(path=relative):
                checkout = (self.root / relative).read_bytes()
                blob = self.git("show", f"HEAD:{relative}")
                self.assertIn(b"\r\n", checkout)
                self.assertNotIn(b"\r", blob)
                self.assertNotEqual(checkout, blob)
                self.assertEqual(checkout.replace(b"\r\n", b"\n"), blob)
        with patch("git_governance.install.SOURCE", self.controller_source):
            with self.assertRaisesRegex(Refused, "source differs"):
                doctor(repository)
