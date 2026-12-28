"""The sandbox, proxy and process modules of kb/evals, loaded by file: its directory never enters sys.path."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

# resolved: the skill directory is a symlink in the harness configs
EVAL_DIR = Path(__file__).resolve().parents[4] / "kb" / "evals"


def _load(name: str):
    qualified = f"prreview_evals_{name}"
    if qualified in sys.modules:
        return sys.modules[qualified]

    spec = importlib.util.spec_from_file_location(qualified, EVAL_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    # dataclasses look their module up while the class body is processed
    sys.modules[qualified] = module
    spec.loader.exec_module(module)
    return module


linux_sandbox = _load("linux_sandbox")
proxy = _load("proxy")
procs = _load("procs")
safefs = _load("safefs")
