"""codex-adapter.sh: payload conversion, filters, exit codes and output merge."""
import json
import os
import shutil
import subprocess
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support
from support import ADAPTER, HOOKS, ROOT, copy_root, script, temp_dir

PATCH = ("*** Begin Patch\n*** Update File: src/a.kt\n@@\n-x\n+y\n"
         "*** Add File: /abs/b.md\n+hi\n*** End Patch")


class AdapterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = temp_dir(self)
        self.seen = self.tmp / "seen"
        self.echo = script(self.tmp / "echo.sh",
                           'cat >>"%s"; echo >>"%s"\n'
                           'printf "pd=%%s bc=%%s pwd=%%s\\n" "${CLAUDE_PROJECT_DIR:-}" '
                           '"${CLAUDE_BASH_COMMAND:-}" "$PWD" >>"%s.env"' % ((self.seen,) * 3))

    def run_adapter(self, payload, *options, hook=None, env=None):
        text = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run([str(ADAPTER), *options, "--", str(hook or self.echo)], input=text,
                              capture_output=True, text=True, env=dict(os.environ, **(env or {})))

    def bash(self, command, **extra):
        return dict({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}, **extra)

    def patch(self, event="PreToolUse", text=PATCH):
        return {"hook_event_name": event, "cwd": str(self.tmp), "tool_name": "apply_patch",
                "tool_input": {"command": text}}

    def payloads(self):
        if not self.seen.exists():
            return []
        return [json.loads(line) for line in self.seen.read_text().splitlines() if line]

    def test_bash_payload_keeps_cwd_and_exports_the_command(self):
        # Given
        payload = self.bash("git commit -m x", cwd=str(self.tmp))
        # When
        done = self.run_adapter(payload)
        # Then
        self.assertEqual(0, done.returncode)
        self.assertEqual("Bash", self.payloads()[0]["tool_name"])
        env = (self.tmp / "seen.env").read_text()
        self.assertEqual("pd=%s bc=git commit -m x pwd=%s\n" % (self.tmp, self.tmp), env)

    def test_apply_patch_becomes_one_call_per_file(self):
        # Given
        moved = "*** Begin Patch\n*** Update File: a\n*** Move to: skills/x/SKILL.md\n*** End Patch"
        # When
        self.run_adapter(self.patch())
        self.run_adapter(self.patch(text=moved))
        # Then
        seen = [(p["tool_name"], p["tool_input"]["file_path"]) for p in self.payloads()]
        self.assertEqual([("Edit", str(self.tmp / "src/a.kt")), ("Write", "/abs/b.md"),
                          ("Edit", str(self.tmp / "a")), ("Edit", str(self.tmp / "skills/x/SKILL.md"))], seen)

    def test_spawn_agent_becomes_agent(self):
        # Given
        payload = {"hook_event_name": "PostToolUse", "tool_name": "spawn_agent", "tool_input": {}}
        # When
        self.run_adapter(payload)
        # Then
        self.assertEqual("Agent", self.payloads()[0]["tool_name"])

    def test_shell_argv_is_unwrapped(self):
        # Given
        cases = [(["bash", "-lc", "echo hi"], "echo hi"), (["/bin/zsh", "-l", "-c", "echo hi"], "echo hi"),
                 (["bash", "--login", "-c", "echo hi"], "echo hi"), (["bash", "-o", "pipefail", "-c", "echo hi"], "echo hi"),
                 (["bash", "-c", "echo hi", "sh"], "echo hi"), (["git", "commit", "-m", "two words"], "git commit -m 'two words'"),
                 (["bash", "script.sh", "-c"], "bash script.sh -c"), (["bash", "-lc"], "bash -lc")]
        for argv, expected in cases:
            with self.subTest(argv=argv):
                self.seen.unlink(missing_ok=True)
                # When
                self.run_adapter(self.bash(argv))
                # Then
                self.assertEqual(expected, self.payloads()[0]["tool_input"]["command"])

    def test_guard_also_sees_the_words_after_the_script(self):
        # Given
        argv = ["bash", "-c", 'cat "$0"', "secret file"]
        # When
        self.run_adapter(self.bash(argv), "--fail-closed")
        # Then
        self.assertEqual('cat "$0"\n\'secret file\'', self.payloads()[0]["tool_input"]["command"])

    def test_if_bash_filters_on_the_command(self):
        # Given
        options = ("--if-bash", "git[[:space:]]+commit")
        # When
        self.run_adapter(self.bash("ls"), *options)
        self.run_adapter(self.patch(), *options)
        self.run_adapter(self.bash(["bash", "-lc", "cd x && git  commit -m y"]), *options)
        # Then
        self.assertEqual(["cd x && git  commit -m y"], [p["tool_input"]["command"] for p in self.payloads()])

    def test_broken_filter_runs_a_guard_and_skips_a_reminder(self):
        # Given
        options = ("--if-bash", "(")
        # When
        self.run_adapter(self.bash("one"), *options)
        self.run_adapter(self.bash("two"), *options, "--fail-closed")
        # Then
        self.assertEqual(["two"], [p["tool_input"]["command"] for p in self.payloads()])

    def test_exit_codes(self):
        # Given
        cases = [("echo no >&2; exit 2", 2), ("if grep -q b.md; then exit 2; fi; exit 127", 2), ("exit 3", 3),
                 ('if grep -q \'"file_path": "/abs/b.md"\'; then exit 0; fi; kill -9 $$', 1),
                 ('if grep -q \'"file_path": "/abs/b.md"\'; then exit 2; fi; kill -9 $$', 2)]
        for body, code in cases:
            with self.subTest(body=body):
                hook = script(self.tmp / "h.sh", body)
                # When
                done = self.run_adapter(self.patch(), hook=hook)
                # Then
                self.assertEqual(code, done.returncode, done.stderr)

    def test_hook_that_cannot_start(self):
        # Given
        gone = self.tmp / "gone.sh"
        plain = self.tmp / "plain.sh"
        plain.write_text("exit 0\n")
        for hook in (gone, plain):
            for payload in (self.bash("ls"), "not json"):
                with self.subTest(hook=hook.name, payload=payload):
                    # When
                    closed = self.run_adapter(payload, "--fail-closed", hook=hook)
                    opened = self.run_adapter(payload, hook=hook)
                    # Then
                    self.assertEqual(2, closed.returncode)
                    self.assertIn("could not start", closed.stderr)
                    self.assertEqual(0, opened.returncode)

    def test_lone_surrogate_does_not_stop_a_guard(self):
        # Given
        hook = script(self.tmp / "h.sh", "if grep -q protected; then exit 2; fi")
        # When
        done = self.run_adapter(self.bash("protected " + chr(0xD800)), "--fail-closed", hook=hook)
        # Then
        self.assertEqual(2, done.returncode, done.stderr)

    def test_plain_output_is_wrapped_per_event(self):
        # Given
        hook = script(self.tmp / "h.sh", "cat >/dev/null; echo advice")
        # When
        tool = self.run_adapter(self.bash("x"), hook=hook)
        start = self.run_adapter({"hook_event_name": "SessionStart"}, hook=hook)
        stop = self.run_adapter({"hook_event_name": "Stop"}, hook=hook)
        # Then
        self.assertEqual("advice", json.loads(tool.stdout)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual("advice\n", start.stdout)
        self.assertEqual({"systemMessage": "advice"}, json.loads(stop.stdout))

    def test_merged_output_prefers_a_deny(self):
        # Given
        deny = '{"hookSpecificOutput":{"permissionDecision":"deny","permissionDecisionReason":"no"}}'
        hook = script(self.tmp / "h.sh", "if grep -q b.md; then echo '%s'; else echo ctx; fi" % deny)
        # When
        done = self.run_adapter(self.patch(), hook=hook)
        # Then
        self.assertEqual("deny", json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"])

    def test_no_python_blocks_only_guards(self):
        # Given
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        for tool in ("bash", "dirname"):
            (bin_dir / tool).symlink_to(shutil.which(tool))
        env = {"PATH": str(bin_dir), "CDX_PYTHON": str(self.tmp / "none")}
        # When
        closed = self.run_adapter(self.bash("ls"), "--fail-closed", env=env)
        opened = self.run_adapter(self.bash("ls"), env=env)
        # Then
        self.assertEqual((2, 0), (closed.returncode, opened.returncode))

    def tools_only(self, *names):
        """A PATH directory that holds these tools and nothing else."""
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir(exist_ok=True)
        for tool in names:
            (bin_dir / tool).symlink_to(shutil.which(tool))
        return str(bin_dir)

    def test_built_python_is_tried_first(self):
        # Given
        env = {"PATH": self.tools_only("bash", "dirname", "cat"), "CDX_PYTHON": str(self.tmp / "none")}
        # When
        done = self.run_adapter(self.bash("ls"), "--python", sys.executable, "--fail-closed", env=env)
        # Then
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual("ls", self.payloads()[0]["tool_input"]["command"])

    def test_versioned_python_is_found_by_name(self):
        # Given
        path = self.tools_only("bash", "dirname", "cat")
        (Path(path) / "python3.12").symlink_to(sys.executable)
        env = {"PATH": path, "CDX_PYTHON": ""}
        # When
        done = self.run_adapter(self.bash("ls"), "--python", str(self.tmp / "none"), "--fail-closed", env=env)
        # Then
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(1, len(self.payloads()))

    def test_no_python_blocks_only_what_passes_the_filter(self):
        # Given
        env = {"PATH": self.tools_only("bash", "dirname", "cat", "grep"), "CDX_PYTHON": ""}
        options = ("--if-bash", "(^|[^[:alnum:]_-])commit|/Library|docker/config", "--fail-closed")
        slash = '{"c":"cat .docker' + chr(92) + '/config"}'
        escape = '{"c":"' + chr(92) + 'u0063ommit"}'
        cases = [(self.bash("ls -la"), 0), (self.bash("git commit -m x"), 2), (self.bash("git\ncommit"), 2),
                 (self.bash("cat ~/Library/x"), 2), (slash, 2), (escape, 2)]
        for payload, code in cases:
            with self.subTest(payload=payload):
                # When
                done = self.run_adapter(payload, *options, env=env)
                # Then
                self.assertEqual(code, done.returncode, done.stderr)

    def test_missing_required_program(self):
        # Given
        env = {"PATH": self.tools_only("bash", "dirname", "cat", "grep"), "CDX_PYTHON": sys.executable}
        options = ("--if-bash", "secret", "--require", "jq")
        # When
        closed = self.run_adapter(self.bash("cat secret"), *options, "--fail-closed", env=env)
        unfiltered = self.run_adapter(self.bash("ls"), *options, "--fail-closed", env=env)
        garbled = self.run_adapter("not json", *options, "--fail-closed", env=env)
        opened = self.run_adapter(self.bash("cat secret"), *options, env=env)
        # Then
        self.assertEqual((2, 0, 2, 0), tuple(d.returncode for d in (closed, unfiltered, garbled, opened)))
        self.assertIn("jq is missing;", closed.stderr)
        self.assertIn("jq is missing; hook skipped", opened.stderr)
        self.assertEqual([], self.payloads())

    def test_guard_runs_when_the_filter_cannot_read_the_call(self):
        # Given
        hook = script(self.tmp / "h.sh", "echo ran >&2; exit 2")
        no_command = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"cmd": "x"}}
        for payload in ("not json", no_command):
            with self.subTest(payload=payload):
                # When
                closed = self.run_adapter(payload, "--if-bash", "x", "--fail-closed", hook=hook)
                opened = self.run_adapter(payload, "--if-bash", "x", hook=hook)
                # Then
                self.assertEqual((2, 0), (closed.returncode, opened.returncode))

    def test_bad_option_blocks_a_guard(self):
        # Given
        # setup in before each
        # When
        closed = self.run_adapter(self.bash("ls"), "--fail-closed", "--nope")
        opened = self.run_adapter(self.bash("ls"), "--nope")
        # Then
        self.assertEqual((2, 0), (closed.returncode, opened.returncode))

    def claude_hook(self, name, payload, env):
        done = self.run_adapter(payload, hook=ROOT / "adapters/claude/hooks" / name, env=env)
        self.assertEqual(0, done.returncode, done.stderr)
        return done

    def codex_only_env(self):
        home = self.tmp / "home"
        home.mkdir()
        (self.tmp / "kb").mkdir()
        kb = str(self.tmp / "kb")
        return home, {"HOME": str(home), "KB_PRIVATE_DIR": kb, "KB_ENTRIES_DIR": kb}

    @unittest.skipUnless(shutil.which("jq"), "needs jq")
    def test_command_log_pair_works_without_a_claude_home(self):
        # Given
        home, env = self.codex_only_env()
        # When
        self.claude_hook("log-bash-command.sh", self.bash("git commit -m x"), env)
        stop = self.claude_hook("kb-session-reminder.sh", {"hook_event_name": "Stop"}, env)
        # Then
        log = home / ".config/mnemosyne/state/codex/command-log.txt"
        self.assertIn("git commit -m x", log.read_text())
        self.assertIn("Commits made today", stop.stdout)
        self.assertFalse((home / ".claude").exists())

    @unittest.skipUnless(shutil.which("jq"), "needs jq")
    def test_compact_snapshot_pair_works_without_a_claude_home(self):
        # Given
        home, env = self.codex_only_env()
        payload = {"hook_event_name": "PreCompact", "session_id": "s1", "cwd": str(self.tmp), "trigger": "auto"}
        # When
        self.claude_hook("precompact-snapshot.sh", payload, env)
        back = self.claude_hook("postcompact-reinject.sh",
                                {"hook_event_name": "SessionStart", "session_id": "s1", "source": "compact"}, env)
        # Then
        self.assertTrue((home / ".config/mnemosyne/state/codex/claude-compat/state/compact/s1.md").is_file())
        self.assertTrue(back.stdout.strip())
        self.assertFalse((home / ".claude").exists())

    def test_claude_home_and_set_variables_are_left_alone(self):
        # Given
        (self.tmp / "home" / ".claude").mkdir(parents=True)
        hook = script(self.tmp / "h.sh", 'echo "${COMMAND_LOG:-unset}|${CLAUDE_CONFIG_DIR:-unset}" >&2')
        clean = {k: v for k, v in os.environ.items() if k not in ("COMMAND_LOG", "CLAUDE_CONFIG_DIR")}
        preset_env = {"HOME": str(self.tmp / "bare"), "COMMAND_LOG": "/a", "CLAUDE_CONFIG_DIR": "/b"}
        with unittest.mock.patch.dict(os.environ, clean, clear=True):
            # When
            installed = self.run_adapter(self.bash("x"), hook=hook, env={"HOME": str(self.tmp / "home")})
            preset = self.run_adapter(self.bash("x"), hook=hook, env=preset_env)
        # Then
        self.assertEqual(("unset|unset\n", "/a|/b\n"), (installed.stderr, preset.stderr))

    def test_session_context_names_its_own_clone(self):
        # Given
        root = copy_root(self)
        # When
        done = subprocess.run([str(root / "adapters/codex/hooks/scripts/session-start-context.sh")],
                              capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
        # Then
        self.assertEqual(0, done.returncode)
        self.assertIn("`%s/kb/search-kb.sh <slug> --full`" % root, done.stdout)
        for absent in ("Ready", "tmux", ".claude"):
            self.assertNotIn(absent, done.stdout)


if __name__ == "__main__":
    import report
    report.run()
