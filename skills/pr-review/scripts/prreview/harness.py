"""What a review harness has to provide."""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

# one class for every "the run must not start", so that the caller catches it once
from .gitsnap import Refused


@dataclass(frozen=True)
class Pin:
    binary: Path
    version: str


@dataclass(frozen=True)
class PassSpec:
    name: str
    prompt: str
    model: str
    budget_usd: float
    timeout_s: float
    cwd: Path
    add_dirs: list[Path]
    home: Path
    tmp: Path
    # "token" and "base_url", both the proxy's: a harness maps them to its own names
    credentials: dict[str, str] = field(default_factory=dict)
    # False is only for the canary's positive control
    safe: bool = True


class Adapter(Protocol):
    name: str

    def pin(self, settings) -> Pin: ...

    def build_command(self, pin: Pin, spec: PassSpec) -> tuple[list[str], dict[str, str]]: ...

    def parse_result(self, exit_code: int, stdout: str, stderr: str, timed_out: bool) -> dict: ...

    def tool_paths(self, pin: Pin) -> list[Path]: ...


def load(name: str = "claude") -> Adapter:
    """The adapter in harness_<name>.py, which exposes it as ADAPTER."""
    return importlib.import_module(f"{__package__}.harness_{name}").ADAPTER
