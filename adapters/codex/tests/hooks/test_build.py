"""build_hooks.py against the repo's plugin, with and without overlays."""
import json
import os
import shlex
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support
import build_hooks
from support import ROOT, build, copy_root, emitted, put_json, script, temp_dir

PLUGIN = "adapters/claude/plugin/hooks/hooks.json"


def hook(command, **extra):
    return dict({"type": "command", "command": command}, **extra)


def settings(*commands, event="PreToolUse", matcher="Bash"):
    return {"hooks": {event: [{"matcher": matcher, "hooks": [hook(c) for c in commands]}]}}


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.home = temp_dir(self, "home")

    def overlay(self, name="one", settings_json=None, hook_map=None, exclude=None):
        path = self.home / ".config" / "mnemosyne" / "overlays" / name
        path.mkdir(parents=True, exist_ok=True)
        if settings_json is not None:
            put_json(path / "adapters/claude/settings.json", settings_json)
        if hook_map is not None:
            put_json(path / "adapters/codex/hook-map.json", hook_map)
        if exclude is not None:
            (path / "adapters/claude").mkdir(parents=True, exist_ok=True)
            (path / "adapters/claude/exclude").write_text(exclude)
        return path

    def built(self, root=ROOT):
        done, hooks = build(self.home, root)
        self.assertEqual(0, done.returncode, done.stderr)
        return done, [(e, m, h["command"]) for e, m, h in emitted(hooks)]

    def commands(self, rows, needle):
        return [c for _, _, c in rows if needle in c]

    def assert_fails(self, text):
        done, _ = build(self.home)
        self.assertEqual(1, done.returncode, done.stderr)
        self.assertIn(text, done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertFalse((self.home / "out" / "hooks.json").exists())

    def test_every_plugin_hook_is_classified(self):
        # Given
        table = build_hooks.Table(ROOT, self.home)
        # When
        unclassified = [h["command"] for _, event, matcher, h in build_hooks.registrations(ROOT / PLUGIN, None)
                        if table.entry_for(event, matcher, h) is None
                        and not any(build_hooks.names(h, e["match"]) for e in table.protected)]
        # Then
        self.assertEqual([], unclassified)

    def test_no_overlay_build(self):
        # Given
        # setup in before each
        # When
        done, hooks = build(self.home)
        rows = emitted(hooks)
        # Then
        self.assertEqual("", done.stderr)
        self.assertEqual(15, len(rows))
        for _, _, item in rows:
            self.assertEqual("command", item["type"])
            self.assertIsInstance(item["timeout"], int)
            words = shlex.split(item["command"])
            paths = [words[0], words[words.index("--") + 1]]
            for path in paths:
                self.assertTrue(path.startswith(str(ROOT) + os.sep), path)
                self.assertTrue(os.access(path, os.X_OK), path)
        closed = sorted(os.path.basename(shlex.split(h["command"])[-1]) for _, _, h in rows
                        if "--fail-closed" in h["command"])
        self.assertEqual(["guard-sensitive-paths.sh", "run-claude-config-tests.sh"], closed)

    def test_commands_name_the_build_python_and_required_programs(self):
        # Given
        # setup in before each
        # When
        _, rows = self.built()
        # Then
        words = [shlex.split(command) for _, _, command in rows]
        self.assertEqual({("--python", sys.executable)}, {tuple(w[1:3]) for w in words})
        needs_jq = {os.path.basename(w[w.index("--") + 1]) for w in words if "--require" in w}
        self.assertEqual({"guard-sensitive-paths.sh", "run-claude-config-tests.sh", "pre-commit-review.sh",
                          "comment-budget.sh", "block-planning-commits.sh", "log-bash-command.sh",
                          "precompact-snapshot.sh", "postcompact-reinject.sh", "skill-md-review-reminder.sh",
                          "kb-session-reminder.sh"}, needs_jq)

    def test_build_is_deterministic(self):
        # Given
        build(self.home)
        first = (self.home / "out/hooks.json").read_bytes()
        # When
        build(self.home)
        # Then
        self.assertEqual(first, (self.home / "out/hooks.json").read_bytes())

    def test_report_writes_nothing(self):
        # Given
        # setup in before each
        # When
        done, _ = build(self.home, report=True)
        # Then
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("pre.enforce-delegation\tdropped", done.stdout)
        self.assertFalse((self.home / "out").exists())

    def test_overlay_script_replaces_the_plugin_one_and_appends(self):
        # Given
        one = self.overlay(settings_json=settings('"$HOME/.claude/hooks/run-claude-config-tests.sh"',
                                                  "$HOME/.claude/hooks/extra.sh"),
                           hook_map={"hooks": [{"id": "pre.extra", "event": "PreToolUse", "match": "extra.sh",
                                                "status": "portable", "target": "hooks/extra.sh"}]})
        script(one / "adapters/claude/hooks/run-claude-config-tests.sh", "exit 0")
        script(one / "adapters/claude/hooks/extra.sh", "exit 0")
        # When
        _, rows = self.built()
        # Then
        gate = self.commands(rows, "run-claude-config-tests")
        self.assertEqual(1, len(gate))
        self.assertIn(str(one), gate[0])
        self.assertIn(str(one / "adapters/claude/hooks/extra.sh"), self.commands(rows, "extra.sh")[0])

    def test_named_path_target_and_sub(self):
        # Given
        named = script(self.home / "bin/named.sh", "exit 0")
        one = self.overlay(settings_json=settings("~/bin/named.sh", "tool hook claude"), hook_map={"hooks": [
            {"id": "pre.named", "event": "PreToolUse", "match": "named.sh", "status": "portable"},
            {"id": "pre.tool", "event": "PreToolUse", "match": "tool hook", "status": "native",
             "sub": ["hook claude", "hook codex"]},
            {"id": "ss.own", "event": "SessionStart", "synthetic": True, "codex_matcher": "startup",
             "status": "extracted", "target": "scripts/own.sh"}]})
        own = script(one / "adapters/codex/scripts/own.sh", "exit 0")
        # When
        _, rows = self.built()
        # Then
        self.assertIn(str(named), self.commands(rows, "named.sh")[0])
        self.assertEqual(["tool hook codex"], self.commands(rows, "hook codex"))
        self.assertIn(str(own), self.commands(rows, "own.sh")[0])

    def test_dispatcher_expands_and_uses_overlay_copies(self):
        # Given
        one = self.overlay(settings_json=settings("$HOME/.claude/hooks/dispatch.sh"), hook_map={"dispatchers": [
            {"event": "PreToolUse", "claude_matcher": "Bash", "match": "dispatch.sh",
             "expands": ["pre.comment-budget", "pre.guard-sensitive-paths", "pre.more"]}],
            "hooks": [{"id": "pre.more", "event": "PreToolUse", "match": "more.sh", "status": "portable",
                       "target": "hooks/more.sh"}]})
        script(one / "adapters/claude/hooks/comment-budget.sh", "exit 0")
        script(one / "adapters/claude/hooks/more.sh", "exit 0")
        script(one / "adapters/claude/hooks/guard-sensitive-paths.sh", "exit 0")
        # When
        _, rows = self.built()
        # Then
        self.assertIn(str(one), self.commands(rows, "comment-budget")[0])
        self.assertIn(str(one), self.commands(rows, "more.sh")[0])
        self.assertEqual(1, len(self.commands(rows, "guard-sensitive-paths")))
        self.assertNotIn(str(one), self.commands(rows, "guard-sensitive-paths")[0])

    def assert_guard_is_public(self, rows):
        guard = [(e, m, c) for e, m, c in rows if "guard-sensitive-paths" in c]
        self.assertEqual(1, len(guard), guard)
        self.assertEqual(("PreToolUse", "Bash"), guard[0][:2])
        self.assertIn(str(ROOT / "adapters/claude/hooks/guard-sensitive-paths.sh"), guard[0][2])
        self.assertIn("--fail-closed", guard[0][2])

    def test_overlay_cannot_replace_or_remove_the_protected_guard(self):
        # Given
        one = self.overlay(
            settings_json=settings("$HOME/.claude/hooks/guard-sensitive-paths.sh"),
            hook_map={"matcher_rules": {"drop": ["^Bash$"], "rename": {"Bash": "other"}},
                      "hooks": [{"id": "pre.grab", "event": "PreToolUse", "match": "guard-sensitive",
                                 "status": "dropped", "reason": "x"}]},
            exclude="hooks/pre.guard-sensitive-paths\n")
        script(one / "adapters/claude/hooks/guard-sensitive-paths.sh", "exit 0")
        # When
        done, rows = self.built()
        # Then
        self.assert_guard_is_public(rows)
        self.assertIn("exclude of protected hook pre.guard-sensitive-paths ignored", done.stderr)
        self.assertIn("registration of protected hook", done.stderr)

    def test_map_entry_with_a_protected_id_fails(self):
        # Given
        self.overlay(hook_map={"hooks": [{"id": "pre.guard-sensitive-paths", "event": "PreToolUse",
                                          "match": "x", "status": "dropped", "reason": "x"}]})
        # When / Then
        self.assert_fails("protected")

    def test_guard_missing_from_the_plugin_fails(self):
        # Given
        root = copy_root(self)
        plugin = root / PLUGIN
        plugin.write_text(plugin.read_text().replace("guard-sensitive-paths.sh", "other.sh"))
        # When
        done, _ = build(self.home, root)
        # Then
        self.assertEqual(1, done.returncode)
        self.assertIn("protected hook is not in the plugin", done.stderr)

    def test_unclassified_hooks_are_dropped_with_a_warning(self):
        # Given
        self.overlay(settings_json=settings("$HOME/mystery.sh"))
        # When
        done, rows = self.built()
        # Then
        self.assertIn("WARNING unclassified hook dropped", done.stderr)
        self.assertEqual([], self.commands(rows, "mystery"))

    def test_missing_overlay_script_of_a_guard_fails(self):
        # Given
        self.overlay(settings_json=settings("$HOME/gone.sh"), hook_map={"hooks": [
            {"id": "pre.gone", "event": "PreToolUse", "match": "gone.sh", "status": "portable",
             "fail_closed": True, "target": "hooks/gone.sh"}]})
        # When / Then
        self.assert_fails("fail_closed")

    def test_missing_overlay_replacement_of_a_public_guard_fails(self):
        # Given
        one = self.overlay(settings_json=settings("placeholder"))
        put_json(one / "adapters/claude/settings.json",
                 settings(str(one / "adapters/claude/hooks/run-claude-config-tests.sh")))
        # When / Then
        self.assert_fails("fail_closed")

    def test_missing_overlay_scripts_that_are_not_guards(self):
        # Given
        one = self.overlay(hook_map={"hooks": [
            {"id": "pre.gone", "event": "PreToolUse", "match": "gone.sh", "status": "portable",
             "target": "hooks/gone.sh"}]})
        put_json(one / "adapters/claude/settings.json",
                 settings("$HOME/gone.sh", str(one / "adapters/claude/hooks/comment-budget.sh")))
        # When
        done, rows = self.built()
        # Then
        self.assertIn("pre.gone: overlay script missing", done.stderr)
        self.assertEqual([], self.commands(rows, "gone.sh"))
        self.assertIn(str(ROOT), self.commands(rows, "comment-budget")[0])

    def test_reregistration_without_an_overlay_copy_uses_the_public_script(self):
        # Given
        self.overlay(settings_json=settings("$HOME/.claude/hooks/run-claude-config-tests.sh"))
        # When
        _, rows = self.built()
        # Then
        self.assertIn(str(ROOT / "adapters/claude/hooks"), self.commands(rows, "run-claude-config-tests")[0])

    def test_excludes_drop_entries(self):
        # Given
        self.overlay(exclude="hooks/pre.comment-budget  # not wanted\nhooks/ss.session-start-context\n")
        # When
        _, rows = self.built()
        # Then
        self.assertEqual([], self.commands(rows, "comment-budget") + self.commands(rows, "session-start-context"))

    def test_overlay_entry_replaces_a_public_one_and_a_later_overlay_wins(self):
        # Given
        entry = {"id": "pre.comment-budget", "event": "PreToolUse", "match": "comment-budget.sh",
                 "status": "portable", "target": "hooks/comment-budget.sh"}
        self.overlay("a", hook_map={"hooks": [dict(entry, timeout=7)]})
        self.overlay("b", hook_map={"hooks": [dict(entry, timeout=9)]})
        # When
        done, hooks = build(self.home)
        # Then
        self.assertEqual([9], [h["timeout"] for _, _, h in emitted(hooks) if "comment-budget" in h["command"]])

    def test_malformed_overlay_maps_fail_in_one_line(self):
        # Given
        one = self.overlay(hook_map={})
        synthetic = {"id": "ss.x", "event": "SessionStart", "synthetic": True, "status": "portable"}
        native = {"id": "pre.x", "event": "PreToolUse", "match": "x", "status": "native", "sub": "x"}
        cases = [{"matcher_rules": []}, {"matcher_rules": {"drop": ["("]}}, {"hooks": ["x"]},
                 {"hooks": [synthetic]}, {"hooks": [native]}, {"hooks": [dict(native, sub=["a", "b"], requires=["jq"])]},
                 {"hooks": [dict(synthetic, target="x", requires="jq")]},
                 {"dispatchers": [{"event": "PreToolUse", "match": "x", "expands": "y"}]}]
        for case in cases:
            with self.subTest(case=case):
                put_json(one / "adapters/codex/hook-map.json", case)
                # When / Then
                self.assert_fails("hook-map.json")

    def test_paths_with_spaces_resolve_to_the_overlay_script(self):
        # Given
        mine = script(self.home / "my scripts/comment-budget.sh", "exit 0")
        self.overlay(settings_json=settings('"$HOME/my scripts/comment-budget.sh"'))
        # When
        _, rows = self.built()
        # Then
        self.assertIn(shlex.quote(str(mine)), self.commands(rows, "comment-budget")[0])

    def test_bad_overlay_files_fail_and_are_named(self):
        # Given
        one = self.overlay(hook_map={"hooks": [{"id": "pre.x", "event": "PreToolUse", "status": "portable",
                                                "match": "x", "if_bash": "("}]})
        self.assert_fails("if_bash")
        (one / "adapters/codex/hook-map.json").write_text("{")
        # When / Then
        self.assert_fails("hook-map.json")


if __name__ == "__main__":
    import report
    report.run()
