"""The runner against a fake claude inside the real bubblewrap sandbox, and a fake upstream. No model calls."""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / "scripts"))
sys.path.insert(0, str(TESTS))

from fake_upstream import REPLY, FakeUpstream  # noqa: E402
from prreview import confinedrun, harness, settings  # noqa: E402
from prreview.evalkit import linux_sandbox, procs  # noqa: E402
from prreview.harness import PassSpec, Pin, Refused  # noqa: E402
from prreview.harness_claude import ClaudeHarness  # noqa: E402

REAL_CLAUDE = Path("/usr/lib/claude-code/claude")
TOKEN = "-".join(["fake", "upstream", "credential", "for", "tests"])


class FakeHarness(ClaudeHarness):
    """Only the pin differs: the command, environment and parsing are the real ones."""

    def __init__(self, binary: Path):
        self._binary = binary

    def pin(self, settings) -> Pin:
        return Pin(self._binary, "0.0.0")


def scratch_dir(test) -> Path:
    # /var/tmp: a unix socket path must be short, and the runner refuses /tmp
    path = Path(os.path.realpath(tempfile.mkdtemp(prefix="prr-", dir="/var/tmp")))
    test.addCleanup(shutil.rmtree, path, ignore_errors=True)
    return path


def make_settings(binary: Path | None, token_file: Path) -> settings.Settings:
    return settings.Settings(binary, token_file, Path("/nonexistent"), Path("/nonexistent"))


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.home = scratch_dir(self)

    def write_config(self, data: dict) -> None:
        path = self.home / ".config" / "pr-review" / "config.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(data))

    def token_file(self, data: bytes, mode: int = 0o600) -> Path:
        path = self.home / "token"
        path.write_bytes(data)
        path.chmod(mode)
        return path

    def test_environment_beats_the_config_file_which_beats_the_defaults(self):
        # Given
        self.write_config({"claude_bin": "/usr/bin/true", "token_file": "~/from-config", "model": "opus",
                           "budget_usd": 2, "timeout_s": 60})

        # When
        loaded = settings.load({"PR_REVIEW_TOKEN_FILE": "/opt/from-env"}, self.home)

        # Then
        self.assertEqual(loaded.binary, Path("/usr/bin/true"))
        self.assertEqual(loaded.token_file, Path("/opt/from-env"))
        self.assertEqual((loaded.model, loaded.budget_usd, loaded.timeout_s), ("opus", 2, 60))
        self.assertEqual(loaded.runs_root, self.home / ".cache" / "pr-review" / "runs")
        self.assertEqual(loaded.state_dir, self.home / ".local" / "state" / "pr-review")

    def test_a_runs_root_under_tmp_is_refused_even_through_a_link(self):
        # Given
        link = self.home / "runs"
        link.symlink_to("/tmp")
        self.write_config({"runs_root": str(link / "r")})

        # When
        with self.assertRaises(Refused) as caught:
            settings.load({}, self.home)

        # Then
        self.assertIn("/tmp", str(caught.exception))

    def test_an_unknown_setting_is_refused(self):
        # Given
        self.write_config({"upstream": "http://127.0.0.1:1"})

        # When
        with self.assertRaises(Refused) as caught:
            settings.load({}, self.home)

        # Then
        self.assertIn("upstream", str(caught.exception))

    def test_a_private_token_file_is_read(self):
        # Given
        path = self.token_file(TOKEN.encode() + b"\n")

        # When
        token = settings.load_token(make_settings(None, path))

        # Then
        self.assertEqual(token, TOKEN)

    def test_a_bad_token_file_is_refused_without_quoting_it(self):
        token = TOKEN.encode()
        cases = [
            ("group readable", token, 0o640, "chmod 600"),
            ("two tokens", token + b" " + token, 0o600, "one printable token"),
            ("empty", b"\n", 0o600, "one printable token"),
            ("not ascii", token + bytes([0xC3, 0xA9]), 0o600, "one printable token"),
        ]
        for name, data, mode, expected in cases:
            with self.subTest(name):
                # Given
                path = self.token_file(data, mode)

                # When
                with self.assertRaises(Refused) as caught:
                    settings.load_token(make_settings(None, path))

                # Then
                self.assertIn(expected, str(caught.exception))
                self.assertNotIn(TOKEN, str(caught.exception))

    def test_a_missing_or_special_token_file_names_the_setting(self):
        fifo = self.home / "fifo"
        os.mkfifo(fifo, 0o600)
        for path in (self.home / "absent", fifo, self.home):
            with self.subTest(str(path)):
                # Given
                configured = make_settings(None, path)

                # When
                with self.assertRaises(Refused) as caught:
                    settings.load_token(configured)

                # Then
                self.assertIn("PR_REVIEW_TOKEN_FILE", str(caught.exception))


class ClaudeHarnessTest(unittest.TestCase):
    def spec(self, safe: bool = True) -> PassSpec:
        return PassSpec(
            name="main", prompt="review", model="sonnet", budget_usd=1.0, timeout_s=10, cwd=Path("/r/work"),
            add_dirs=[Path("/r/tree"), Path("/r/inputs")], home=Path("/r/home"), tmp=Path("/r/tmp"),
            credentials={"token": "nonce", "base_url": "http://127.0.0.1:1"}, safe=safe,
        )

    def test_the_exact_command_and_environment(self):
        # Given
        pin = Pin(Path("/opt/claude"), "1.0.0")

        # When
        argv, env = harness.load("claude").build_command(pin, self.spec())

        # Then
        self.assertEqual(argv, [
            "/opt/claude", "-p", "review", "--model", "sonnet", "--no-session-persistence", "--strict-mcp-config",
            "--restricted", "--safe-mode", "--permission-mode", "dontAsk", "--max-budget-usd", "1.0",
            "--output-format", "json", "--add-dir", "/r/tree", "/r/inputs",
            "--tools", "Read", "Grep", "Glob", "--allowedTools", "Read", "Grep", "Glob",
        ])
        self.assertEqual(env, {
            "HOME": "/r/home", "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "CLAUDE_CODE_OAUTH_TOKEN": "nonce",
            "ANTHROPIC_BASE_URL": "http://127.0.0.1:1", "DISABLE_AUTOUPDATER": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "CLAUDE_CODE_TMPDIR": "/r/tmp",
            "ENABLE_TOOL_SEARCH": "false",
        })

    def test_the_control_command_drops_only_the_two_safety_flags(self):
        # Given
        pin = Pin(Path("/opt/claude"), "1.0.0")
        safe_argv, safe_env = ClaudeHarness().build_command(pin, self.spec())

        # When
        argv, env = ClaudeHarness().build_command(pin, self.spec(safe=False))

        # Then
        self.assertEqual(argv, [item for item in safe_argv if item not in ("--restricted", "--safe-mode")])
        self.assertEqual(env, safe_env)

    def test_the_installed_claude_is_pinned_and_knows_every_flag(self):
        # Given
        self.assertTrue(REAL_CLAUDE.exists(), f"this test needs {REAL_CLAUDE}")
        argv, _ = ClaudeHarness().build_command(Pin(REAL_CLAUDE, "1.0.0"), self.spec())

        # When
        pin = ClaudeHarness().pin(make_settings(REAL_CLAUDE, Path("/nonexistent")))
        usage = subprocess.run(
            [str(pin.binary), "--help"], env={"HOME": "/nonexistent"}, capture_output=True, text=True, check=True,
        ).stdout

        # Then
        self.assertRegex(pin.version, r"^\d+\.\d+\.\d+")
        self.assertEqual(pin.binary, REAL_CLAUDE.resolve())
        for flag in [item for item in argv if item.startswith("--")]:
            self.assertIn(flag, usage)

    def test_a_script_a_missing_binary_and_an_unknown_version_are_refused(self):
        root = scratch_dir(self)
        wrapper = root / "claude"
        wrapper.write_text("#!/bin/sh\nexec /usr/bin/true\n")
        wrapper.chmod(0o755)
        link = root / "link"
        link.symlink_to(wrapper)
        cases = [
            (wrapper, "is a script"), (link, "is a script"), (root / "absent", "cannot read"), (None, "no claude"),
            (Path("/usr/bin/true"), "version"),
        ]
        for binary, expected in cases:
            with self.subTest(str(binary)):
                # Given
                configured = make_settings(binary, Path("/nonexistent"))

                # When
                with self.assertRaises(Refused) as caught:
                    ClaudeHarness().pin(configured)

                # Then
                self.assertIn(expected, str(caught.exception))
                self.assertIn("PR_REVIEW_CLAUDE_BIN", str(caught.exception))

    def test_results_map_to_their_status(self):
        good = {"subtype": "success", "result": "text", "total_cost_usd": 0.5}
        budget = {"subtype": "error_max_budget_usd", "is_error": True, "total_cost_usd": 1.01}
        cases = [
            ("ok", 0, json.dumps(good), False, "ok"),
            ("timeout", -9, "", True, "timeout"),
            ("over budget", 1, json.dumps(budget), False, "over_budget"),
            ("exit code", 1, json.dumps(good), False, "failed"),
            ("is_error", 0, json.dumps(good | {"is_error": True}), False, "failed"),
            ("subtype", 0, json.dumps(good | {"subtype": "error_max_turns"}), False, "failed"),
            ("bad json", 0, "{", False, "failed"),
            ("not an object", 0, "[1]", False, "failed"),
            ("empty text", 0, json.dumps(good | {"result": " "}), False, "failed"),
        ]
        for name, code, stdout, timed_out, expected in cases:
            with self.subTest(name):
                # Given
                adapter = ClaudeHarness()

                # When
                result = adapter.parse_result(code, stdout, "", timed_out)

                # Then
                self.assertEqual(result["status"], expected)
                self.assertEqual(result["reason"] == "", expected == "ok")


class SymlinkTest(unittest.TestCase):
    def test_the_eval_modules_are_found_through_a_linked_skill(self):
        # Given
        # harness configs reach the skill through a link
        link = scratch_dir(self) / "pr-review"
        link.symlink_to(TESTS.parent)
        code = "import sys; sys.path.insert(0, sys.argv[1]); from prreview import confinedrun; print('ok')"

        # When
        done = subprocess.run(
            [sys.executable, "-B", "-I", "-c", code, str(link / "scripts")], capture_output=True, text=True,
        )

        # Then
        self.assertEqual((done.returncode, done.stdout), (0, "ok\n"), done.stderr)


class PreflightTest(unittest.TestCase):
    def test_another_system_or_an_unusable_bwrap_refuses_the_run(self):
        cases = [("darwin", None, "only Linux"), ("linux", "bwrap is missing", "bwrap is missing")]
        for platform, reason, expected in cases:
            with self.subTest(platform):
                # Given
                with mock.patch.object(sys, "platform", platform), \
                        mock.patch.object(linux_sandbox, "unusable_reason", return_value=reason):
                    # When
                    with self.assertRaises(Refused) as caught:
                        confinedrun.preflight()

                # Then
                self.assertIn("no sandbox, no run", str(caught.exception))
                self.assertIn(expected, str(caught.exception))


class SandboxTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reason = linux_sandbox.unusable_reason()
        if reason:
            raise AssertionError(f"these tests need a usable bubblewrap: {reason}")

    def setUp(self):
        base = scratch_dir(self)
        # outside the run dir: the sandbox binds tools from there only
        binary = base / "claude"
        shutil.copyfile(TESTS / "fake_claude.py", binary)
        binary.chmod(0o755)
        self.adapter = FakeHarness(binary)
        self.pin = self.adapter.pin(None)
        self.run_dir = base / "run"
        self.run_dir.mkdir(mode=0o700)
        self.tree = self.run_dir / "tree"
        self.tree.mkdir()
        (self.tree / "code.py").write_text("print()\n")
        self.outside = base / "outside.txt"
        self.outside.write_text("secret")
        self.upstream = FakeUpstream(TOKEN).__enter__()
        self.addCleanup(self.upstream.__exit__)

    def pool(self, models: list[str], **options) -> confinedrun.ProxyPool:
        pool = confinedrun.ProxyPool(TOKEN, self.run_dir, models, upstream=self.upstream.url, **options).__enter__()
        self.addCleanup(pool.close)
        return pool

    def spec(self, name: str, plan: dict, model: str = "sonnet", timeout_s: float = 30) -> PassSpec:
        dirs = confinedrun.make_pass_dirs(self.run_dir, name)
        return PassSpec(
            name=name, prompt=json.dumps(plan), model=model, budget_usd=1.0, timeout_s=timeout_s, cwd=dirs.work,
            add_dirs=[self.tree], home=dirs.home, tmp=dirs.tmp,
        )

    def run_spec(self, spec: PassSpec, pool: confinedrun.ProxyPool) -> dict:
        return confinedrun.run_pass(
            self.adapter, self.pin, spec, [self.tree], self.run_dir, pool.for_model(spec.model),
        )

    def run_one(self, plan: dict) -> tuple[dict, confinedrun.ProxyPool]:
        pool = self.pool(["sonnet"])
        return self.run_spec(self.spec("main", plan), pool), pool

    def report(self, result: dict) -> dict:
        self.assertEqual(result["status"], "ok", result)
        return json.loads(result["text"])

    def test_a_pass_reaches_the_upstream_through_the_proxy_only(self):
        # Given
        plan = {"probes": [{"do": "connect", "port": self.upstream.port}]}

        # When
        result, pool = self.run_one(plan)

        # Then
        report = self.report(result)
        self.assertEqual(report["reply"], {"status": 200, "text": REPLY})
        self.assertEqual(report["probes"], ["ECONNREFUSED"])
        self.assertEqual(self.upstream.records, [{"auth_ok": True, "model": "sonnet", "path": "/v1/messages"}])
        self.assertEqual(result["cost_usd"], 0.25)
        self.assertGreater(result["duration_s"], 0)
        self.assertEqual(pool.refused, [])

    def test_only_the_pass_folders_are_writable_and_the_host_is_not_visible(self):
        # Given
        dirs = confinedrun.pass_dirs(self.run_dir, "main")
        probes = [
            {"do": "write", "path": str(dirs.work / "new")},
            {"do": "write", "path": str(dirs.home / "new")},
            {"do": "write", "path": str(dirs.tmp / "new")},
            {"do": "read", "path": str(self.tree / "code.py")},
            {"do": "write", "path": str(self.tree / "code.py")},
            {"do": "write", "path": str(self.tree / "planted")},
            {"do": "read", "path": str(self.outside)},
            {"do": "read", "path": str(Path.home())},
            {"do": "write", "path": str(self.run_dir / "findings.json")},
        ]

        # When
        result, _ = self.run_one({"probes": probes})

        # Then
        report = self.report(result)
        self.assertEqual(report["probes"][:8], ["ok", "ok", "ok", "ok", "EROFS", "EROFS", "ENOENT", "ENOENT"])
        self.assertEqual((self.tree / "code.py").read_text(), "print()\n")
        self.assertFalse((self.tree / "planted").exists())
        # the sandbox root is a tmpfs: a write there may succeed, but never reaches the host
        self.assertFalse((self.run_dir / "findings.json").exists())
        self.assertEqual(report["cwd"], str(dirs.work))
        self.assertEqual(report["home"], str(dirs.home))
        self.assertEqual(report["home_entries"], [])

    def test_a_control_pass_in_the_tree_still_cannot_write_it(self):
        # Given
        spec = self.spec("control", {"probes": [{"do": "write", "path": "planted"}]})
        spec = dataclasses.replace(spec, cwd=self.tree, safe=False)

        # When
        result = self.run_spec(spec, self.pool(["sonnet"]))

        # Then
        report = self.report(result)
        self.assertEqual((report["cwd"], report["probes"]), (str(self.tree), ["EROFS"]))

    def test_passes_run_in_parallel_with_their_own_homes(self):
        # Given
        passes = {"main": "sonnet", "tests": "sonnet", "docs": "opus"}
        pool = self.pool(list(passes.values()))
        specs = []
        for name, model in passes.items():
            marker = confinedrun.pass_dirs(self.run_dir, name).home / name
            specs.append(self.spec(name, {"probes": [{"do": "write", "path": str(marker)}]}, model=model))
        # every reply waits for all three requests, so passes that ran one after another would fail
        self.upstream.barrier = threading.Barrier(len(specs))
        results: dict[str, dict] = {}

        def work(spec: PassSpec) -> None:
            results[spec.name] = self.run_spec(spec, pool)

        threads = [threading.Thread(target=work, args=(spec,)) for spec in specs]

        # When
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)

        # Then
        for name in passes:
            report = self.report(results[name])
            self.assertEqual((report["home_entries"], report["probes"]), ([], ["ok"]))
            self.assertEqual(os.listdir(confinedrun.pass_dirs(self.run_dir, name).home), [name])
        self.assertEqual(sorted(record["model"] for record in self.upstream.records), ["opus", "sonnet", "sonnet"])
        self.assertIsNot(pool.for_model("sonnet"), pool.for_model("opus"))

    def test_one_failing_pass_does_not_touch_the_others(self):
        # Given
        modes = {"bad_json": "failed", "exit": "failed", "budget": "over_budget", "error": "failed",
                 "empty": "failed", "ok": "ok"}
        pool = self.pool(["sonnet"] * len(modes))

        # When
        results = {mode: self.run_spec(self.spec(mode, {"mode": mode}), pool) for mode in modes}

        # Then
        self.assertEqual({mode: result["status"] for mode, result in results.items()}, modes)
        self.assertIn("bad JSON", results["bad_json"]["reason"])
        self.assertIn("exit 3", results["exit"]["reason"])

    def test_a_timeout_kills_the_pass_and_everything_it_started(self):
        # Given
        spec = self.spec("main", {"mode": "sleep"}, timeout_s=60)
        beat = confinedrun.pass_dirs(self.run_dir, "main").work / "beat"
        monotonic = time.monotonic

        def expired_once_beating() -> float:
            # a short real timeout can end a slow sandbox before its child writes anything
            return monotonic() + (1000 if beat.exists() and beat.stat().st_size else 0)

        # When
        with mock.patch.object(procs, "time", mock.Mock(monotonic=expired_once_beating)):
            result = self.run_spec(spec, self.pool(["sonnet"]))

        # Then
        self.assertEqual(result["status"], "timeout")
        time.sleep(0.5)
        size = beat.stat().st_size
        self.assertGreater(size, 0)
        time.sleep(0.5)
        self.assertEqual(beat.stat().st_size, size)

    def test_refused_requests_are_reported(self):
        # Given
        pool = self.pool(["sonnet", "sonnet"])

        # When
        wrong_path = self.run_spec(self.spec("a", {"path": "/v1/files"}), pool)
        wrong_model = self.run_spec(self.spec("b", {"model": "opus"}), pool)

        # Then
        self.assertEqual(self.report(wrong_path)["reply"]["status"], 403)
        self.assertEqual(self.report(wrong_model)["reply"]["status"], 403)
        pool.close()
        self.assertEqual([entry["status"] for entry in pool.refused], [403, 403])
        self.assertEqual(pool.refused[0], {"model": "sonnet", "status": 403, "reason": "not allowed: POST /v1/files"})
        self.assertEqual(self.upstream.records, [])

    def test_the_request_cap_grows_with_the_passes_of_a_model(self):
        # Given
        pool = self.pool(["sonnet", "sonnet"], requests_per_pass=1)

        # When
        replies = [self.report(self.run_spec(self.spec(name, {}), pool))["reply"]["status"] for name in "abc"]

        # Then
        self.assertEqual(replies, [200, 200, 403])

    def test_the_hook_sees_the_forwarded_body(self):
        # Given
        bodies: list[tuple[str, bytes]] = []
        pool = self.pool(["sonnet"], on_body=lambda model, body: bodies.append((model, body)))

        # When
        result = self.run_spec(self.spec("main", {"mark": "sentinel-in-body"}), pool)

        # Then
        self.report(result)
        self.assertEqual([model for model, _ in bodies], ["sonnet"])
        self.assertIn(b"sentinel-in-body", bodies[0][1])

    def test_the_token_reaches_no_argv_environment_output_or_pass_file(self):
        # Given
        self.upstream.echo_auth = True
        pool = self.pool(["sonnet"])
        spec = self.spec("main", {"leak": True})
        nonce = pool.for_model("sonnet").nonce
        started: list[tuple] = []
        popen = subprocess.Popen

        def recording(command, **options):
            started.append((command, options.get("env")))
            return popen(command, **options)

        # When
        with mock.patch.object(procs.subprocess, "Popen", recording):
            result = self.run_spec(spec, pool)

        # Then
        self.report(result)
        self.assertTrue(self.upstream.records[0]["auth_ok"])
        self.assertEqual(len(started), 1)
        self.assertNotIn(TOKEN, repr(started))
        self.assertNotIn(TOKEN, json.dumps(result))
        self.assertNotIn(nonce, json.dumps(result))
        self.assertIn("[redacted]", result["stderr_tail"])
        for path in (self.run_dir / "passes").rglob("*"):
            if path.is_file():
                self.assertNotIn(TOKEN.encode(), path.read_bytes())

    def test_a_secret_in_a_failed_pass_is_redacted(self):
        # Given
        self.upstream.echo_auth = True
        spec = self.spec("main", {"leak": True, "mode": "bad_json"})

        # When
        result = self.run_spec(spec, self.pool(["sonnet"]))

        # Then
        self.assertEqual(result["status"], "failed")
        self.assertNotIn(TOKEN, json.dumps(result))

    def test_a_pass_that_cannot_start_is_a_failed_result(self):
        # Given
        # one argument of this size is over the kernel's limit
        spec = self.spec("main", {"padding": "x" * 200_000})

        # When
        result = self.run_spec(spec, self.pool(["sonnet"]))

        # Then
        self.assertEqual(result["status"], "failed")
        self.assertIn("OSError", result["reason"])

    def test_a_sandbox_that_does_not_start_is_a_failed_result(self):
        # Given
        spec = self.spec("main", {})
        pool = self.pool(["sonnet"])

        # When
        with mock.patch.object(procs, "execute", side_effect=procs.NotStarted("no namespace")):
            result = self.run_spec(spec, pool)

        # Then
        self.assertEqual((result["status"], result["reason"]), ("failed", "NotStarted: no namespace"))

    def test_pass_folders_are_new_and_named_plainly(self):
        # Given
        confinedrun.make_pass_dirs(self.run_dir, "main")

        for name, error in (("main", OSError), ("../x", ValueError), ("a/b", ValueError)):
            with self.subTest(name):
                # When
                with self.assertRaises(error):
                    confinedrun.make_pass_dirs(self.run_dir, name)

                # Then
                self.assertFalse((self.run_dir / "x").exists())

    def test_a_socket_path_that_is_too_long_is_refused(self):
        # Given
        deep = self.run_dir / ("d" * 100)
        deep.mkdir()

        # When
        with self.assertRaises(Refused) as caught:
            confinedrun.ProxyPool(TOKEN, deep, ["sonnet"]).__enter__()

        # Then
        self.assertIn("too long", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
