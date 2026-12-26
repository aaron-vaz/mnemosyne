import datetime as dt
import importlib.util
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[2] / "monthly-spend.py"
spec = importlib.util.spec_from_file_location("monthly_spend", SCRIPT)
spend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(spend)


class SpendTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        self.now = dt.datetime(2026, 11, 13).timestamp()
        self.state = self.home / "state dir"
        self.cache = spend.UsageCache(self.home, self.home / "codex", self.state, self.now)

    def payload(self, cost=8.12, tokens=120):
        return {"monthly": [{"month": "2026-10", "costUSD": 50, "totalTokens": 99},
                            {"month": "2026-11", "costUSD": cost, "totalTokens": tokens}],
                "totals": {"costUSD": 500}}

    def test_selects_current_month_and_rejects_bad_prices(self):
        self.assertEqual(8.12, spend.month_cost(self.payload(), "2026-11"))
        for cost in (-1, float("nan"), float("inf"), True, "3", 0):
            with self.subTest(cost=cost), self.assertRaises(ValueError):
                spend.month_cost(self.payload(cost), "2026-11")
        self.assertEqual(0, spend.month_cost(self.payload(0, 0), "2026-11"))
        self.assertEqual(0, spend.month_cost({"monthly": [], "totals": {"costUSD": 0, "totalTokens": 0}}, "2026-11"))
        for totals in (None, {}, {"costUSD": 0}, {"totalTokens": 0}, {"costUSD": False, "totalTokens": 0}):
            with self.subTest(totals=totals), self.assertRaises(ValueError):
                spend.month_cost({"monthly": [], "totals": totals}, "2026-11")
        with self.assertRaises(ValueError):
            spend.month_cost({"monthly": [], "totals": {"totalTokens": 5}}, "2026-11")

    def test_cache_isolates_home_and_month(self):
        other = spend.UsageCache(self.home, self.home / "other", self.state, self.now)
        december = spend.UsageCache(self.home, self.home / "codex", self.state, dt.datetime(2026, 12, 1).timestamp())
        self.assertNotEqual(self.cache.path, other.path)
        self.assertNotEqual(self.cache.path, december.path)

    def test_fresh_render_is_fast_and_does_not_spawn(self):
        self.cache.write({"cost": 8.12, "updated_at": self.now})
        with patch.object(spend.subprocess, "Popen") as popen:
            start = time.monotonic()
            self.assertEqual("Codex Nov ~$8.12", self.cache.render())
            self.assertLess(time.monotonic() - start, .2)
            popen.assert_not_called()

    def test_failed_refresh_retains_good_cost_and_marks_stale(self):
        for failure in (ValueError("unpriced"), FileNotFoundError("ccusage"), json.JSONDecodeError("bad", "", 0), subprocess.TimeoutExpired("ccusage", 30)):
            with self.subTest(failure=failure):
                self.cache.write({"cost": 8.12, "updated_at": self.now - 400})
                with patch.object(spend, "fetch_cost", side_effect=failure):
                    self.cache.refresh()
                with patch.object(spend.subprocess, "Popen") as popen:
                    self.assertEqual("Codex Nov ~$8.12*", self.cache.render())
                    popen.assert_not_called()
                self.assertEqual(8.12, self.cache.read()["cost"])

    def test_failure_backoff_starts_after_slow_refresh(self):
        with patch.object(spend, "fetch_cost", side_effect=ValueError("timeout")), patch.object(spend.time, "monotonic", side_effect=[100, 130]):
            self.cache.refresh()
        self.assertEqual(self.now + 60, self.cache.read()["retry_after"])

    def test_missing_cache_is_na_and_spawns_once_during_backoff(self):
        with patch.object(spend.subprocess, "Popen") as popen:
            self.assertEqual("Codex Nov ~n/a", self.cache.render())
            self.cache.render()
            self.assertEqual(1, popen.call_count)
            self.assertTrue(popen.call_args.kwargs["start_new_session"])

    def test_render_releases_lock_before_starting_updater(self):
        def spawn(*args, **kwargs):
            with self.cache.lock() as lock:
                self.assertIsNotNone(lock)
        with patch.object(spend.subprocess, "Popen", side_effect=spawn):
            self.cache.render()

    def test_ccusage_parent_is_on_runtime_path(self):
        with patch.object(spend.shutil, "which", return_value="/custom/bin/ccusage"):
            command, env = spend.ccusage_command()
        self.assertEqual(["/custom/bin/ccusage"], command)
        self.assertEqual("/custom/bin", env["PATH"].split(os.pathsep)[0])

    def test_lock_prevents_refresh_and_spawn(self):
        with self.cache.lock() as lock:
            self.assertIsNotNone(lock)
            with patch.object(spend, "fetch_cost") as fetch, patch.object(spend.subprocess, "Popen") as popen:
                self.cache.refresh()
                self.cache.render()
                fetch.assert_not_called()
                popen.assert_not_called()

    def test_successful_refresh_clears_error_and_uses_current_month(self):
        with patch.object(spend, "fetch_cost", return_value=2.15) as fetch:
            self.cache.refresh()
        fetch.assert_called_once_with("2026-11", self.home / "codex")
        self.assertEqual("Codex Nov ~$2.15", self.cache.render())

    def test_timeout_kills_process_group(self):
        process = unittest.mock.Mock(pid=123, returncode=0)
        process.communicate.side_effect = [subprocess.TimeoutExpired("ccusage", 30), ("", "")]
        with patch.object(spend, "ccusage_command", return_value=(["ccusage"], {})), patch.object(spend.subprocess, "Popen", return_value=process) as popen, patch.object(spend.os, "killpg") as kill:
            with self.assertRaises(ValueError):
                spend.fetch_cost("2026-11", self.home)
        kill.assert_called_once()
        self.assertEqual("replace", popen.call_args.kwargs["errors"])
        self.assertEqual("2026-11-01", popen.call_args.args[0][-1])

    def test_real_subprocess_timeout_is_bounded(self):
        executable = self.home / "slow-usage"
        executable.write_text("#!/bin/sh\n/bin/sleep 10\n")
        executable.chmod(0o700)
        start = time.monotonic()
        with patch.object(spend, "ccusage_command", return_value=([str(executable)], os.environ.copy())), patch.object(spend, "TIMEOUT", .1):
            with self.assertRaises(ValueError):
                spend.fetch_cost("2026-11", self.home)
        self.assertLess(time.monotonic() - start, 2)

    def test_real_processes_exclude_concurrent_refresh(self):
        executable = self.home / "ccusage"
        executable.write_text('#!/bin/sh\nprintf "called\\n" >> "$HOME/calls"\n/bin/sleep .3\nprintf \'{"monthly":[{"month":"\'"$(/bin/date +%Y-%m)"\'","costUSD":1.25,"totalTokens":5}]}\'\n')
        executable.chmod(0o700)
        env = dict(os.environ, HOME=str(self.home), MNEMOSYNE_CODEX_STATE=str(self.state), CODEX_HOME=str(self.home / "codex"), PATH=str(self.home) + os.pathsep + os.environ["PATH"])
        commands = [subprocess.Popen([os.sys.executable, "-I", str(SCRIPT), "--refresh"], env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(4)]
        for process in commands:
            output, error = process.communicate(timeout=5)
            self.assertEqual(0, process.returncode, (output, error))
        self.assertEqual(["called"], (self.home / "calls").read_text().splitlines())

    def test_invalid_utf8_fails_safely(self):
        executable = self.home / "bad-usage"
        executable.write_bytes(b"#!/bin/sh\nprintf '\\377'\n")
        executable.chmod(0o700)
        with patch.object(spend, "ccusage_command", return_value=([str(executable)], os.environ.copy())):
            with self.assertRaises(ValueError):
                spend.fetch_cost("2026-11", self.home)

    def test_tmux_install_preserves_status_and_is_idempotent(self):
        calls = []
        options = {"status-right": "existing #{session_name}", "@cdx-spend-command": "", "status-right-length": "40"}
        def tmux(args):
            calls.append(args)
            if args[0] == "display-message":
                self.assertEqual("=name:", args[3])
                return "$42"
            if args[0] == "show-options":
                if args[-1] in ("status-right", "status-right-length"):
                    self.assertEqual("-Av", args[1])
                return options.get(args[-1], "")
            if args[0] == "set-option":
                options[args[-2]] = args[-1]
            return ""
        with patch.object(spend, "tmux_call", side_effect=tmux):
            spend.install_tmux("name", self.home / "codex", self.state)
            first = options["status-right"]
            spend.install_tmux("name", self.home / "codex", self.state)
            options["status-right-length"] = "300"
            spend.install_tmux("name", self.home / "codex", self.state)
        self.assertTrue(first.startswith("existing #{session_name} "))
        self.assertEqual(first, options["status-right"])
        self.assertEqual(1, first.count("#("))
        self.assertTrue(any(call[-2:] == ["status-right-length", "120"] for call in calls))
        self.assertEqual("300", options["status-right-length"])
        self.assertTrue(all("-g" not in call for call in calls))

    def test_tmux_call_escapes_a_trailing_separator(self):
        # Given
        done = subprocess.CompletedProcess([], 0, stdout="")
        # When
        with patch.object(spend.subprocess, "run", return_value=done) as run:
            spend.tmux_call(["set-option", "-t", "$1", "status-right", "x;"])
        # Then
        self.assertEqual("x\\;", run.call_args.args[0][-1])

    def test_cache_lives_in_state_usage(self):
        # Given
        # cache built in setUp
        # When
        self.cache.write({"cost": 1, "updated_at": self.now})
        # Then
        self.assertEqual(self.state / "usage", self.cache.path.parent)

    def test_state_argument_reaches_tmux_command_and_refresh(self):
        # Given
        commands = {}
        def tmux(args):
            if args[0] == "display-message":
                return "$1"
            if args[0] == "set-option":
                commands[args[-2]] = args[-1]
                return ""
            return "40" if args[-1] == "status-right-length" else ""
        # When
        with patch.object(spend, "tmux_call", side_effect=tmux):
            spend.install_tmux("name", self.home / "codex", self.state)
        with patch.object(spend.subprocess, "Popen") as popen:
            self.cache.render()
        # Then
        argv = shlex.split(commands["status-right"][2:-1])
        self.assertEqual(str(self.state), argv[argv.index("--state") + 1])
        refresh = popen.call_args.args[0]
        self.assertEqual(str(self.state), refresh[refresh.index("--state") + 1])


if __name__ == "__main__":
    unittest.main()
