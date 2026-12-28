"""Claude Code as a review harness."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from .harness import PassSpec, Pin, Refused

_SETTING = 'PR_REVIEW_CLAUDE_BIN (or "claude_bin" in ~/.config/pr-review/config.json)'
_VERSION = re.compile(r"^(\d+\.\d+\.\d+\S*) \(Claude Code\)$")
_VERSION_TIMEOUT_S = 30
_TOOLS = ("Read", "Grep", "Glob")
_PATH = "/usr/bin:/bin"
_STDERR_TAIL = 2000
_EXCERPT = 300


class ClaudeHarness:
    name = "claude"

    def pin(self, settings) -> Pin:
        if settings.binary is None:
            raise Refused(f"no claude binary found: set {_SETTING}")
        try:
            real = Path(settings.binary).resolve(strict=True)
            with real.open("rb") as source:
                head = source.read(2)
        except (OSError, RuntimeError) as error:
            raise Refused(f"cannot read the claude binary {settings.binary}: set {_SETTING} ({error})") from error
        if head == b"#!":
            raise Refused(f"{real} is a script, such as a wrapper: set {_SETTING} to the real binary")
        if not real.is_file() or not os.access(real, os.X_OK):
            raise Refused(f"{real} is not an executable file: set {_SETTING}")

        return Pin(real, self._version(real))

    def _version(self, binary: Path) -> str:
        env = {"HOME": "/nonexistent", "PATH": _PATH, "DISABLE_AUTOUPDATER": "1"}
        try:
            done = subprocess.run(
                [str(binary), "--version"], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                errors="replace", check=True, timeout=_VERSION_TIMEOUT_S,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise Refused(f"cannot read the version of {binary}: check {_SETTING} ({error})") from error
        found = _VERSION.match(done.stdout.strip())
        if not found:
            raise Refused(f"unknown version from {binary}: set {_SETTING} to a Claude Code binary")

        return found[1]

    def build_command(self, pin: Pin, spec: PassSpec) -> tuple[list[str], dict[str, str]]:
        argv = [
            str(pin.binary),
            "-p", spec.prompt,
            "--model", spec.model,
            "--no-session-persistence",
            "--strict-mcp-config",
        ]
        if spec.safe:
            argv += ["--restricted", "--safe-mode"]
        argv += [
            "--permission-mode", "dontAsk",
            "--max-budget-usd", str(spec.budget_usd),
            "--output-format", "json",
        ]
        if spec.add_dirs:
            argv += ["--add-dir", *map(str, spec.add_dirs)]
        argv += [
            "--tools", *_TOOLS,
            # variadic: keep last so it cannot swallow another argument
            "--allowedTools", *_TOOLS,
        ]
        env = {
            "HOME": str(spec.home),
            "PATH": _PATH,
            "LANG": "C.UTF-8",
            "CLAUDE_CODE_OAUTH_TOKEN": spec.credentials["token"],
            "ANTHROPIC_BASE_URL": spec.credentials["base_url"],
            "DISABLE_AUTOUPDATER": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "CLAUDE_CODE_TMPDIR": str(spec.tmp),
            # claude otherwise offers a deferred-loading placeholder tool, which the canary refuses
            "ENABLE_TOOL_SEARCH": "false",
        }
        return argv, env

    def parse_result(self, exit_code: int, stdout: str, stderr: str, timed_out: bool) -> dict:
        try:
            data = json.loads(stdout)
        except (ValueError, RecursionError):
            data = None
        if not isinstance(data, dict):
            data = None
        fields = data or {}

        text = fields.get("result")
        text = text if isinstance(text, str) else ""
        cost = fields.get("total_cost_usd")
        denials = fields.get("permission_denials")
        subtype = str(fields.get("subtype"))[:60]

        status, reason = "failed", ""
        if timed_out:
            status, reason = "timeout", "the pass ran longer than its time limit"
        elif data is None:
            reason = f"bad JSON output (exit {exit_code})"
        elif subtype == "error_max_budget_usd":
            status, reason = "over_budget", "the pass reached its budget"
        elif exit_code != 0:
            reason = f"exit {exit_code} (subtype {subtype}) {text[:_EXCERPT]}".rstrip()
        elif fields.get("is_error"):
            reason = f"is_error (subtype {subtype}) {text[:_EXCERPT]}".rstrip()
        elif subtype != "success":
            reason = f"subtype {subtype}"
        elif not text.strip():
            reason = "empty result"
        else:
            status = "ok"

        return {
            "status": status,
            "reason": reason,
            "text": text,
            "cost_usd": float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None,
            "duration_s": 0.0,
            "stderr_tail": stderr[-_STDERR_TAIL:],
            "denials": denials if isinstance(denials, list) else [],
        }

    def tool_paths(self, pin: Pin) -> list[Path]:
        return [pin.binary]


ADAPTER = ClaudeHarness()
