#!/usr/bin/env python3
"""Cached monthly ccusage estimate for the cdx tmux status bar."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import datetime as dt
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time


TTL = 300
RETRY = 30
TIMEOUT = 30


def default_state():
    return os.environ.get("MNEMOSYNE_CODEX_STATE") or str(Path.home() / ".config/mnemosyne/state/codex")

def number(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def month_cost(payload, month):
    if not isinstance(payload, dict) or not isinstance(payload.get("monthly"), list):
        raise ValueError("missing monthly usage")
    rows = payload["monthly"]
    matching = [row for row in rows if isinstance(row, dict) and row.get("month") == month]
    if not rows:
        totals = payload.get("totals", {})
        if isinstance(totals, dict):
            cost, tokens = totals.get("costUSD"), totals.get("totalTokens")
            if number(cost) and number(tokens) and cost == 0 and tokens == 0:
                return 0
        raise ValueError("missing monthly token pricing")
    if len(matching) != 1:
        raise ValueError("missing or duplicate current month")
    row = matching[0]
    cost, tokens = row.get("costUSD"), row.get("totalTokens")
    if not number(cost) or not number(tokens) or (cost == 0 and tokens != 0):
        raise ValueError("invalid or unpriced monthly usage")
    return cost


def ccusage_command():
    env = os.environ.copy()
    executable = shutil.which("ccusage")
    if not executable and Path("/opt/homebrew/bin/ccusage").is_file():
        executable = "/opt/homebrew/bin/ccusage"
    if not executable:
        raise ValueError("ccusage unavailable")
    env["PATH"] = str(Path(executable).parent) + os.pathsep + env.get("PATH", "")
    return [executable], env


def fetch_cost(month, codex_home):
    command, env = ccusage_command()
    env["CODEX_HOME"] = str(codex_home)
    process = subprocess.Popen(command + ["codex", "monthly", "--json", "--since", month + "-01"],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               encoding="utf-8", errors="replace", env=env, start_new_session=True)
    try:
        output, _ = process.communicate(timeout=TIMEOUT)
    except subprocess.TimeoutExpired as error:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.communicate(timeout=5)
        raise ValueError("ccusage timed out") from error
    if process.returncode:
        raise ValueError("ccusage failed")
    return month_cost(json.loads(output), month)


class UsageCache:
    def __init__(self, home, codex_home, state=None, now=None):
        self.home = Path(home)
        self.state = Path(state) if state else self.home / ".config/mnemosyne/state/codex"
        self.codex_home = Path(codex_home).expanduser().resolve()
        self.now = time.time() if now is None else now
        date = dt.datetime.fromtimestamp(self.now)
        self.month = date.strftime("%Y-%m")
        self.label = "Codex " + date.strftime("%b")
        digest = hashlib.sha256(os.fsencode(self.codex_home)).hexdigest()[:20]
        self.path = self.state / "usage" / (digest + "-" + self.month + ".json")

    def read(self):
        try:
            if self.path.stat().st_size > 4096:
                return {}
            value = json.loads(self.path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError, UnicodeError):
            return {}

    def write(self, value):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent, prefix=".usage-", delete=False) as handle:
            json.dump(value, handle, allow_nan=False)
            temporary = handle.name
        os.replace(temporary, self.path)

    @contextmanager
    def lock(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix(".lock").open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield None
                return
            try:
                yield handle
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def fresh(self, value):
        updated = value.get("updated_at")
        return number(value.get("cost")) and number(updated) and 0 <= self.now - updated < TTL and not value.get("error")

    def render(self):
        value = self.read()
        schedule_refresh = False
        if not self.fresh(value):
            with self.lock() as lock:
                if lock is not None:
                    latest = self.read()
                    retry_after = latest.get("retry_after", 0)
                    if not number(retry_after):
                        retry_after = 0
                    if not self.fresh(latest) and self.now >= retry_after:
                        latest["retry_after"] = self.now + RETRY
                        self.write(latest)
                        schedule_refresh = True
        if schedule_refresh:
            subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), "--refresh",
                              "--codex-home", str(self.codex_home), "--state", str(self.state)],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True,
                             env=dict(os.environ, HOME=str(self.home)))
        cost = value.get("cost")
        if not number(cost):
            return self.label + " ~n/a"
        return self.label + " ~$" + format(cost, ".2f") + ("" if self.fresh(value) else "*")

    def refresh(self):
        with self.lock() as lock:
            if lock is None:
                return
            value = self.read()
            if self.fresh(value):
                return
            value["retry_after"] = self.now + RETRY
            self.write(value)
            started = time.monotonic()
            try:
                cost = fetch_cost(self.month, self.codex_home)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                self.now += time.monotonic() - started
                value["error"] = True
                value["retry_after"] = self.now + RETRY
                self.write(value)
                return
            self.now += time.monotonic() - started
            self.write({"cost": cost, "updated_at": self.now})


def tmux_call(args):
    # tmux reads a trailing ";" as a command separator, and "\;" as a literal one.
    args = [arg[:-1] + "\\;" if arg.endswith(";") else arg for arg in args]
    result = subprocess.run(["tmux"] + args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            encoding="utf-8", errors="replace", timeout=5, check=True)
    return result.stdout.rstrip("\n")


def install_tmux(session, codex_home, state):
    target = tmux_call(["display-message", "-p", "-t", "=" + session + ":", "#{session_id}"])
    if not target.startswith("$"):
        raise ValueError("invalid tmux session")
    current = tmux_call(["show-options", "-Av", "-t", target, "status-right"])
    previous = tmux_call(["show-options", "-qv", "-t", target, "@cdx-spend-command"])
    command = "#(" + shlex.join([sys.executable, "-I", str(Path(__file__).resolve()), "--render", "--codex-home", str(codex_home),
                               "--state", str(state)]) + ")"
    if previous and previous in current:
        updated = current.replace(previous, command)
    else:
        updated = current + (" " if current else "") + command
    if updated != current:
        tmux_call(["set-option", "-t", target, "status-right", updated])
    tmux_call(["set-option", "-t", target, "@cdx-spend-command", command])
    length = int(tmux_call(["show-options", "-Av", "-t", target, "status-right-length"]))
    if length < 120:
        tmux_call(["set-option", "-t", target, "status-right-length", "120"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-home", default=os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    # tmux runs the status command with the server's environment, so the state dir travels as an argument.
    parser.add_argument("--state", default=default_state())
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--render", action="store_true")
    action.add_argument("--refresh", action="store_true")
    action.add_argument("--install-tmux", metavar="SESSION")
    args = parser.parse_args()
    try:
        if args.install_tmux is not None:
            install_tmux(args.install_tmux, Path(args.codex_home).expanduser().resolve(),
                         Path(args.state).expanduser().resolve())
        else:
            cache = UsageCache(Path.home(), args.codex_home, Path(args.state).expanduser().resolve())
            if args.refresh:
                cache.refresh()
            else:
                print(cache.render())
    except (OSError, ValueError, subprocess.SubprocessError):
        if not args.refresh and args.install_tmux is None:
            print("Codex " + dt.datetime.now().strftime("%b") + " ~n/a")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
