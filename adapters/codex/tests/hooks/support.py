"""Shared paths and helpers of the hook tests."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CODEX = HERE.parents[1]
ROOT = CODEX.parents[1]
HOOKS = CODEX / "hooks"
ADAPTER = HOOKS / "codex-adapter.sh"
BUILD = HOOKS / "build_hooks.py"

sys.path.insert(0, str(HERE.parent / "lib"))
sys.path.insert(0, str(CODEX))
sys.path.insert(0, str(HOOKS))


def script(path, body):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\n" + body + "\n")
    path.chmod(0o755)
    return path


def put_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))
    return path


def temp_dir(test, name="t"):
    path = Path(tempfile.mkdtemp(prefix=name)).resolve()
    test.addCleanup(shutil.rmtree, path, True)
    return path


def copy_root(test):
    """A private copy of the adapters, for tests that edit the public sources."""
    root = temp_dir(test, "root")
    for part in ("claude", "codex"):
        shutil.copytree(ROOT / "adapters" / part, root / "adapters" / part,
                        ignore=shutil.ignore_patterns("__pycache__", "tests"))
    return root


def build(home, root=ROOT, report=False):
    out = Path(home) / "out"
    args = [sys.executable, "-I", "-B", str(Path(root) / "adapters" / "codex" / "hooks" / "build_hooks.py"),
            "--root", str(root), "--home", str(home)]
    args += ["--report"] if report else ["--out", str(out)]
    done = subprocess.run(args, capture_output=True, text=True)
    hooks = None
    if done.returncode == 0 and not report:
        hooks = json.loads((out / "hooks.json").read_text())["hooks"]
    return done, hooks


def emitted(hooks):
    """[(event, matcher, hook)] of a built hooks.json."""
    return [(event, group["matcher"], hook) for event, groups in hooks.items()
            for group in groups for hook in group["hooks"]]


def sh(command, stdin, env=None, cwd=None):
    """A command string run through sh -c, as Codex does."""
    return subprocess.run(["sh", "-c", command], input=stdin, capture_output=True, text=True,
                          env=dict(os.environ, **(env or {})), cwd=cwd)
