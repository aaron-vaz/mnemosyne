"""A copy of the adapter and the repo files it reads, in a fake HOME's Code directory."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ADAPTER = HERE.parents[1]
REPO = ADAPTER.parents[1]
# The interpreter itself: a version-manager shim would add a second to every script run.
PYTHON = sys.executable


class Fixture(unittest.TestCase):
    home_name = "home"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.home = self.tmp / self.home_name
        self.root = self.home / "Code/clone"
        self.out = self.home / ".config/mnemosyne/state/codex/out"
        self.adapter = self.root / "adapters/codex"
        ignore = shutil.ignore_patterns("tests", "__pycache__", "rules", "hooks", "agents", "skills")
        shutil.copytree(ADAPTER, self.adapter, ignore=ignore)
        shutil.copytree(REPO / "global", self.root / "global")
        shutil.copytree(REPO / "adapters/claude/rules", self.root / "adapters/claude/rules")
        for name in ("gen-config.py", "settings.json"):
            shutil.copy(REPO / "adapters/claude" / name, self.root / "adapters/claude" / name)
        self.env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "TMPDIR": str(self.tmp)}

    def put(self, path, text):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def overlay(self, name="o", files=None):
        directory = self.home / ".config/mnemosyne/overlays" / name
        directory.mkdir(parents=True, exist_ok=True)
        for relative, text in (files or {}).items():
            self.put(directory / relative, text)
        return directory

    def config_overlay(self, filesystem=None, roots=None, top="", name="o"):
        """An overlay config.toml from {path: access} tables."""
        lines = [top]
        for table, values in (("filesystem", filesystem), ("workspace_roots", roots)):
            if values is None:
                continue
            lines.append(f"[permissions.claude-parity.{table}]")
            lines += [f"{json.dumps(k)} = {json.dumps(v)}" for k, v in values.items()]
        return self.overlay(name, {"adapters/codex/config.toml": "\n".join(lines) + "\n"})

    def run_script(self, script, out=None):
        command = [PYTHON, "-I", "-B", str(self.adapter / script), "--root", str(self.root),
                   "--home", str(self.home), "--out", str(out or self.out)]
        return subprocess.run(command, env=self.env, capture_output=True, text=True)

    def render(self):
        result = self.run_script("render_config.py")
        self.assertEqual(0, result.returncode, result.stderr)
        return tomllib.loads((self.out / "config.toml").read_text())

    def filesystem(self):
        return self.render()["permissions"]["claude-parity"]["filesystem"]

    def assert_rejected(self, key_part, **overlay):
        self.config_overlay(**overlay)
        result = self.run_script("render_config.py")
        self.assertEqual(1, result.returncode, f"accepted {overlay}")
        self.assertIn("build-config: ", result.stderr)
        self.assertIn("overlays/o/adapters/codex/config.toml: ", result.stderr)
        self.assertIn(key_part, result.stderr)
        self.assertEqual(1, len(result.stderr.strip().split("\n")), result.stderr)

    def assert_accepted(self, **overlay):
        self.config_overlay(**overlay)
        return self.render()
