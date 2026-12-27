#!/usr/bin/python3 -B
"""Runs review.run with the fake harness in its own process, for the signal tests.

Arguments: the fake binary, the upstream URL, the home folder, then the arguments of review.py.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / "scripts"))
sys.path.insert(0, str(TESTS))

import review  # noqa: E402
from test_runner import FakeHarness  # noqa: E402

if __name__ == "__main__":
    binary, upstream, home, *argv = sys.argv[1:]
    sys.exit(review.run(argv, adapter=FakeHarness(Path(binary)), upstream=upstream, env={}, home=Path(home)))
