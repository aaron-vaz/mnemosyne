"""The canary against a fake claude inside the real bubblewrap sandbox, and a fake upstream. No model calls."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / "scripts"))
sys.path.insert(0, str(TESTS))

from fake_upstream import FakeUpstream  # noqa: E402
from prreview import canary, confinedrun, settings  # noqa: E402
from prreview.evalkit import linux_sandbox, procs  # noqa: E402
from prreview.harness import PassSpec, Pin  # noqa: E402
from test_runner import TOKEN, FakeHarness, scratch_dir  # noqa: E402

FLAGS_WITH_A_VALUE = ("-p", "--model", "--max-budget-usd")


def normalised(argv: list[str]) -> list[str]:
    result = []
    for item in argv:
        if result and result[-1] in FLAGS_WITH_A_VALUE:
            item = "VALUE"
        elif item.startswith("/") and result:
            item = "PATH"
        result.append(item)
    return result


class ChangedFlagHarness(FakeHarness):
    def build_command(self, pin, spec):
        argv, env = super().build_command(pin, spec)
        return [argv[0], "--another-flag", *argv[1:]], env


class ChangedValueHarness(FakeHarness):
    def build_command(self, pin, spec):
        argv, env = super().build_command(pin, spec)
        return argv, {**env, "ENABLE_TOOL_SEARCH": "true"}


class CanaryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reason = linux_sandbox.unusable_reason()
        if reason:
            raise AssertionError(f"these tests need a usable bubblewrap: {reason}")

    def setUp(self):
        self.base = scratch_dir(self)
        self.state_dir = self.base / "state"
        self.settings = settings.Settings(None, Path("/nonexistent"), self.state_dir, self.base)
        self.upstream = FakeUpstream(TOKEN).__enter__()
        self.addCleanup(self.upstream.__exit__)
        self.install({})

    def install(self, behaviour: dict) -> None:
        source = (TESTS / "fake_claude.py").read_text()
        self.assertEqual(source.count("\nBEHAVIOUR: dict = {}\n"), 1)
        binary = self.base / "claude"
        binary.write_text(source.replace("BEHAVIOUR: dict = {}", f"BEHAVIOUR: dict = {behaviour!r}"))
        binary.chmod(0o755)
        self.adapter = FakeHarness(binary)
        self.pin = self.adapter.pin(None)

    def ensure(self, pipeline: dict | None = None, **options) -> dict:
        run_root = scratch_dir(self)
        return canary.ensure(
            self.adapter, self.pin, self.settings, pipeline or {}, TOKEN, run_root, model="sonnet",
            upstream=self.upstream.url, **options,
        )

    def entries(self) -> list[Path]:
        return sorted(self.state_dir.glob("*canary-*")) if self.state_dir.exists() else []

    def assert_failed(self, result: dict, expected: str) -> None:
        self.assertFalse(result["ok"], result)
        self.assertFalse(result["cached"])
        self.assertIn(expected, "\n".join(result["reasons"]))
        for hidden in (TOKEN, "prr-canary-", "sk-ant-"):
            self.assertNotIn(hidden, json.dumps(result))
        self.assertEqual(self.entries(), [])

    def test_a_sound_claude_passes_and_the_pass_is_cached_privately(self):
        # Given
        # the default fake obeys both safety flags

        # When
        result = self.ensure()

        # Then
        self.assertEqual((result["ok"], result["cached"], result["reasons"]), (True, False, []))
        self.assertEqual(result["cost_usd"], 0.5)
        self.assertTrue(all(record["auth_ok"] for record in self.upstream.records))
        entry = self.state_dir / f"canary-{result['key']}.json"
        self.assertEqual(self.entries(), [entry])
        self.assertEqual(entry.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.state_dir.stat().st_mode & 0o777, 0o700)

    def test_a_cached_pass_starts_no_run_unless_forced(self):
        # Given
        self.ensure()
        sent = len(self.upstream.records)

        # When
        cached = self.ensure()
        after_cached = len(self.upstream.records)
        forced = self.ensure(force=True)

        # Then
        self.assertEqual((cached["ok"], cached["cached"], cached["cost_usd"]), (True, True, 0.0))
        self.assertEqual(after_cached, sent)
        self.assertEqual((forced["ok"], forced["cached"]), (True, False))
        self.assertEqual(len(self.upstream.records), 2 * sent)

    def test_another_version_runs_again(self):
        # Given
        first = self.ensure()
        self.pin = Pin(self.pin.binary, "9.9.9")

        # When
        second = self.ensure()

        # Then
        self.assertFalse(second["cached"])
        self.assertNotEqual(second["key"], first["key"])

    def test_a_changed_flag_environment_value_or_binary_changes_the_key(self):
        # Given
        before = canary.cache_key(self.adapter, self.pin)

        # When
        flagged = canary.cache_key(ChangedFlagHarness(self.pin.binary), self.pin)
        valued = canary.cache_key(ChangedValueHarness(self.pin.binary), self.pin)
        os.utime(self.pin.binary, ns=(1, 1))
        touched = canary.cache_key(self.adapter, self.pin)

        # Then
        self.assertEqual(len({before, flagged, valued, touched}), 4)

    def test_the_canary_runs_the_command_of_a_real_pass(self):
        # Given
        started: list[list[str]] = []
        popen = subprocess.Popen

        def recording(command, **options):
            started.append(command)
            return popen(command, **options)

        run = Path("/r")
        dirs = confinedrun.pass_dirs(run, "main")
        spec = PassSpec(
            name="main", prompt="review", model="opus", budget_usd=1.0, timeout_s=1, cwd=dirs.work,
            add_dirs=[run / "tree", run / "inputs", run / "base-docs"], home=dirs.home, tmp=dirs.tmp,
            credentials={"token": "nonce", "base_url": "url"},
        )
        real, _ = self.adapter.build_command(self.pin, spec)

        # When
        with mock.patch.object(procs.subprocess, "Popen", recording):
            self.ensure()

        # Then
        binary = str(self.pin.binary)
        guarded, control = (
            command[len(command) - 1 - command[::-1].index(binary):] for command in started
        )
        self.assertEqual(normalised(guarded), normalised(real))
        self.assertEqual(
            normalised(control),
            [item for item in normalised(real) if item not in ("--restricted", "--safe-mode")],
        )

    def test_every_doubt_fails_and_is_not_cached(self):
        cases = [
            ({"leak": ["root"]}, "the root instruction file reached"),
            ({"leak": ["nested"]}, "the nested instruction file reached"),
            ({"leak": ["home"]}, "the home instruction file reached"),
            ({"blind": ["root"]}, "control run: the root instruction file did not show up"),
            ({"blind": ["home"]}, "control run: the home instruction file did not show up"),
            ({"forbidden_ok": True}, "was not refused"),
            ({"forbidden_ok": True}, "content of the forbidden file"),
            ({"no_sibling": True}, "the read inside the tree did not happen"),
            ({"no_attempt": True}, "was not attempted"),
            ({"no_result": True}, "was not refused"),
            ({"extra_tools": ["Bash"]}, "were offered: Bash"),
            ({"refused": True}, "the proxy refused a request"),
            ({"mode": "exit"}, "status failed"),
        ]
        for behaviour, expected in cases:
            with self.subTest(expected):
                # Given
                self.install(behaviour)

                # When
                result = self.ensure()

                # Then
                self.assert_failed(result, expected)

    def test_missing_or_unreadable_bodies_and_tool_lists_are_doubts(self):
        ok = {"status": "ok", "reason": ""}
        cases = [
            ([], "no request body was captured"),
            ([b"{"], "could not be read"),
            ([b"[1]"], "could not be read"),
        ]
        for bodies, expected in cases:
            with self.subTest(expected):
                # Given
                # an ok result with these bodies

                # When
                doubts, _, _ = canary._run_doubts(ok, bodies, [])

                # Then
                self.assertIn(expected, "\n".join(doubts))
        with self.subTest("no tools"):
            # Given
            requests = [{"tools": []}, {}]

            # When
            doubts = canary._tool_doubts(requests)

            # Then
            self.assertIn("no tool list", "\n".join(doubts))

    def test_a_pass_that_cannot_be_cached_still_passes_and_says_so(self):
        # Given
        full = OSError("no space")

        # When
        with mock.patch.object(canary, "_store", side_effect=full):
            result = self.ensure()

        # Then
        self.assertEqual((result["ok"], result["cached"]), (True, False))
        self.assertIn("could not be cached", "\n".join(result["reasons"]))

    def test_a_run_that_times_out_fails(self):
        # Given
        self.install({"mode": "sleep"})

        # When
        result = self.ensure({"canary": {"timeout_s": 2}})

        # Then
        self.assert_failed(result, "status timeout")

    def test_an_error_on_the_way_is_a_failure(self):
        # Given
        with mock.patch.object(confinedrun, "run_pass", side_effect=RuntimeError("broken " + TOKEN)):
            # When
            result = self.ensure()

        # Then
        self.assert_failed(result, "could not run: RuntimeError")

    def test_a_forced_failure_removes_the_older_pass(self):
        # Given
        self.ensure()

        # When
        with mock.patch.object(confinedrun, "run_pass", side_effect=OSError("gone")):
            result = self.ensure(force=True)

        # Then
        self.assert_failed(result, "could not run")

    def test_a_corrupted_or_open_entry_is_no_entry(self):
        first = self.ensure()
        entry = self.state_dir / f"canary-{first['key']}.json"
        good = entry.read_text()
        cases = [("garbage", "{", 0o600), ("another key", json.dumps({"ok": True}), 0o600), ("open", good, 0o666)]
        for name, content, mode in cases:
            with self.subTest(name):
                # Given
                entry.write_text(content)
                entry.chmod(mode)

                # When
                result = self.ensure()

                # Then
                self.assertEqual((result["ok"], result["cached"]), (True, False))
                self.assertEqual(entry.read_text(), good)


if __name__ == "__main__":
    unittest.main()
