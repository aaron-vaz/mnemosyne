"""Tests of rules/build_rules.py. Run through run.sh, which provides the fake HOME."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CODEX_DIR = HERE.parents[1]
ROOT = CODEX_DIR.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent / "lib"), str(CODEX_DIR)]
import check_rules
import codexlib
import report

CODEX = shutil.which("codex")

OVERLAY_PERMISSIONS = {
    "allow": ["Bash(deploytool list *)", "Bash(deploytool version)", "Bash(~/bin/deploytool *)", "Bash(git clean -f*)"],
    "ask": ["Bash(git commit*)", "Bash(deploytool release:*)", "Bash(deploytool run | tee *)"],
    "deny": [
        "Bash(sudo *)",
        "Bash(deploytool destroy *)",
        "Bash(deploytool wipe)",
        "Bash(rm -rf $HOME/data)",
        "Bash(othertool drop*)",
    ],
}
OVERLAY_UNMAPPED = {
    "Bash(deploytool version)",
    "Bash(~/bin/deploytool *)",
    "Bash(git clean -f*)",
    "Bash(deploytool run | tee *)",
    "Bash(othertool drop*)",
}


NARROWED = {
    "allow": ["Bash(rm *)", "Bash(find *)", "Bash(tool store *)", "Bash(git push *)", "Bash(othertool list *)"],
    "ask": ["Bash(tool store rm * --recursive)", "Bash(git push * --force*)"],
    "deny": ["Bash(find * -delete)", "Bash(othertool wipe * now)"],
}
# rm is narrowed by the base deny of "rm -rf /home/*/".
NARROWED_COMMANDS = (
    "rm -rf /home/bob/",
    "find . -delete",
    "tool store rm s3://b/x --recursive",
    "git push origin main --force",
)


class BuildCase(unittest.TestCase):
    """Fake HOME, overlay fixtures and the generator run; no tests of its own."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()

    def overlay(self, content, name="10-team"):
        path = self.home / ".config/mnemosyne/overlays" / name / "adapters/claude/settings.json"
        path.parent.mkdir(parents=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return path

    def run_build(self, out="out"):
        command = [sys.executable, "-I", "-B", str(CODEX_DIR / "rules/build_rules.py")]
        command += ["--root", str(ROOT), "--home", str(self.home), "--out", str(self.tmp / out)]
        return subprocess.run(command, capture_output=True, text=True)

    def build(self, out="out"):
        result = self.run_build(out)
        self.assertEqual(0, result.returncode, result.stderr)
        rules = self.tmp / out / "rules"
        return (rules / "default.rules").read_text(), (rules / "unmapped.md").read_text()

    def samples(self, name):
        for line in (HERE / name).read_text().splitlines():
            expected, command = line.split("\t")[:2]
            yield expected, command.replace("{HOME}", str(self.home))

class RulesTest(BuildCase):
    def assert_samples(self, text, name):
        rules = check_rules.load(text)
        for expected, command in self.samples(name):
            with self.subTest(command=command):
                self.assertEqual(expected, check_rules.decide(rules, command))

    def assert_coverage(self, text, unmapped):
        permissions = codexlib.merged_settings(ROOT, self.home)["permissions"]
        entries = [e for key in ("allow", "ask", "deny") for e in permissions.get(key, [])]
        sources = re.findall(r"^# src: (.*)$", text, re.M)
        rows = re.findall(r"^\| (?:allow|ask|deny) \| `(.*)` \|", unmapped, re.M)
        rows = [row.replace("\\|", "|") for row in rows]
        self.assertEqual(sorted(entries), sorted(sources + rows))
        self.assertEqual(len(sources), len(check_rules.load(text)))

    def assert_examples(self, text):
        for rule in check_rules.load(text):
            for example in rule["match"]:
                self.assertTrue(check_rules.matches(rule, check_rules.shlex.split(example)), example)
            for example in rule["not_match"]:
                self.assertFalse(check_rules.matches(rule, check_rules.shlex.split(example)), example)

    def test_repo_settings(self):
        # Given
        # no overlay
        # When
        text, unmapped = self.build()
        # Then
        self.assert_samples(text, "samples-base.tsv")
        self.assert_coverage(text, unmapped)
        self.assert_examples(text)
        self.assertIn("adapters/codex/rules/build_rules.py", text)
        self.assertIn("adapters/codex/rules/build_rules.py", unmapped)
        denied = codexlib.merged_settings(ROOT, self.home)["permissions"]["deny"]
        globbed = [e for e in denied if e.startswith("Bash(") and "/*/" in e]
        self.assertTrue(globbed)
        for entry in globbed:
            with self.subTest(entry=entry):
                self.assertIn(f"| deny | `{entry}` | path glob", unmapped)
        self.assertIn("| allow | `Bash(~/.claude/scripts/*)` | home-relative command", unmapped)
        decisions = [rule["decision"] for rule in check_rules.load(text)]
        self.assertEqual(sorted(decisions, key=check_rules.STRICTNESS.get, reverse=True), decisions)

    def test_idempotent_and_writes_only_two_files(self):
        # Given
        first = self.build("a")
        # When
        second = self.build("b")
        # Then
        self.assertEqual(first, second)
        files = sorted(str(p.relative_to(self.tmp / "a")) for p in (self.tmp / "a").rglob("*") if p.is_file())
        self.assertEqual(["rules/default.rules", "rules/unmapped.md"], files)

    def test_overlay_is_unioned(self):
        # Given
        self.overlay({"permissions": OVERLAY_PERMISSIONS})
        # When
        text, unmapped = self.build()
        # Then
        self.assert_samples(text, "samples-overlay.tsv")
        self.assert_coverage(text, unmapped)
        self.assert_examples(text)
        self.assertEqual(1, text.count("# src: Bash(sudo *)\n"))
        for entry in OVERLAY_UNMAPPED:
            with self.subTest(entry=entry):
                escaped = entry.replace("|", "\\|")
                self.assertIn(f"| `{escaped}` |", unmapped)

    def test_an_allow_does_not_outrank_an_unmapped_deny_or_ask(self):
        # Given
        self.overlay({"permissions": NARROWED})
        # When
        text, unmapped = self.build()
        # Then
        rules = check_rules.load(text)
        for command in NARROWED_COMMANDS:
            with self.subTest(command=command):
                self.assertNotEqual("allow", check_rules.decide(rules, command))
        self.assertEqual("allow", check_rules.decide(rules, "othertool list x"))
        self.assert_coverage(text, unmapped)
        self.assertIn("| allow | `Bash(git push *)` | not emitted: the ask entry", unmapped)

    def test_an_allow_does_not_outrank_a_partly_expanded_ask(self):
        # Given the base ask "git push --force*", whose rule misses a value glued to the flag
        self.overlay({"permissions": {"allow": ["Bash(git push *)"]}})
        # When
        text, _ = self.build()
        # Then
        self.assertNotEqual("allow", check_rules.decide(check_rules.load(text), "git push --force-with-lease=a:b"))

    def test_an_overlay_deny_counts_as_covered_in_both_spellings(self):
        # Given
        self.overlay({"permissions": {"deny": ["Read(~/.tok)", f"Read({self.home}/.tok2)"]}})
        config = self.home / ".config/mnemosyne/overlays/10-team/adapters/codex/config.toml"
        config.parent.mkdir(parents=True)
        config.write_text(f'[permissions.claude-parity.filesystem]\n"${{HOME}}/.tok2" = "deny"\n'
                          f'"{self.home}/.tok" = "deny"\n')
        # When
        _, unmapped = self.build()
        # Then
        for name in (".tok)", ".tok2)"):
            row = next(line for line in unmapped.splitlines() if name in line)
            self.assertIn("covered by the permission profile", row)

    def test_read_denies_name_the_layer_that_covers_them(self):
        # Given
        # no overlay
        # When
        _, unmapped = self.build()
        # Then
        rows = {line.split("`")[1]: line for line in unmapped.splitlines() if line.startswith("| deny | `Read(")}
        for entry, layer in (("Read(~/.ssh/**)", "covered by the permission profile"),
                             ("Read(~/.netrc)", "covered by the permission profile"),
                             ("Read(~/.aws/**)", "only by the guard hook"),
                             ("Read(~/.git-credentials)", "only by the guard hook"),
                             ("Read(**/.env)", "NOT covered"),
                             ("Read(**/.env.local)", "NOT covered")):
            with self.subTest(entry=entry):
                self.assertIn(layer, rows[entry])

    def test_broken_overlay_fails_and_names_the_file(self):
        cases = {
            "10-json": "{ not json",
            "20-type": {"permissions": {"deny": "Bash(sudo *)"}},
            "30-line": {"permissions": {"deny": ["Bash(x)\nprefix_rule()"]}},
        }
        for name, content in cases.items():
            with self.subTest(name=name):
                # Given
                path = self.overlay(content, name)
                # When
                result = self.run_build()
                # Then
                self.assertNotEqual(0, result.returncode)
                self.assertIn(str(path), result.stderr)
                self.assertTrue(result.stderr.startswith("build-rules: "), result.stderr)
                self.assertFalse((self.tmp / "out").exists())
                shutil.rmtree(self.home / ".config")


@unittest.skipUnless(CODEX, "codex not on PATH")
class CodexTest(BuildCase):
    """The same generated files, judged by codex itself (it also verifies match and not_match on load)."""

    def decision(self, rules, argv):
        codex_home = self.tmp / "codex-home"
        codex_home.mkdir(exist_ok=True)
        environment = dict(os.environ, HOME=str(self.home), CODEX_HOME=str(codex_home))
        command = [CODEX, "execpolicy", "check", "--pretty", "--rules", str(rules), "--", *argv]
        result = subprocess.run(command, capture_output=True, text=True, env=environment)
        self.assertEqual(0, result.returncode, result.stderr)
        return json.loads(result.stdout).get("decision", "none")

    def assert_codex(self, name):
        rules = self.tmp / "out/rules/default.rules"
        for expected, command in self.samples(name):
            # execpolicy check takes one argv, not a shell script.
            if len(check_rules.segments(command)) > 1 or "&" in command or "|" in command:
                continue
            with self.subTest(command=command):
                self.assertEqual(expected, self.decision(rules, check_rules.shlex.split(command)))

    def test_repo_settings(self):
        # Given
        self.build()
        # When
        # each sample is checked
        # Then
        self.assert_codex("samples-base.tsv")

    def test_narrowed_allows_are_not_allowed_by_codex(self):
        # Given
        self.overlay({"permissions": NARROWED})
        self.build()
        # When
        rules = self.tmp / "out/rules/default.rules"
        # Then
        for command in NARROWED_COMMANDS:
            with self.subTest(command=command):
                self.assertNotEqual("allow", self.decision(rules, command.split()))

    def test_overlay_is_unioned(self):
        # Given
        self.overlay({"permissions": OVERLAY_PERMISSIONS})
        self.build()
        # When
        # each sample is checked
        # Then
        self.assert_codex("samples-overlay.tsv")


if __name__ == "__main__":
    report.run()
