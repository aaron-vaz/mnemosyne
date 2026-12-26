"""The adapter never lets through what guard-sensitive-paths.sh denies on its own."""
import json
import shlex
import shutil
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support
from support import ROOT, build, emitted, sh, temp_dir

GUARD = ROOT / "adapters" / "claude" / "hooks" / "guard-sensitive-paths.sh"

# {H} is the fake home, whose name holds regex characters.
DENIED = [
    "cat ~/.ssh/id_ed25519",
    "cat $HOME/.aws/credentials",
    "cat ${HOME}/.kube/config",
    "cat {H}/.netrc",
    'cat "{H}/.npmrc"',
    "cat '~/.pypirc'",
    'cat "$HOME/.git-credentials"',
    "cat ~/.docker/config.json",
    "ls ~/.config/gh",
    "ls {H}/Library/Keychains",
    "ls ~/Library",
    "cat ~/.gnupg/secring",
    "cd ~ && cat .ssh/id_rsa",
    "ls\ncat ~/.ssh/config",
    "tar cf x.tar .kube",
    "scp host:x .aws",
    "echo a; cat<~/.netrc",
]
ALLOWED = [
    "ls -la",
    "git status",
    "cat ./.npmrc",
    "echo Library",
    "cat ~/notes.ssh",
    "git push",
]


def parallel(function, cases):
    """[(case, function(case))]: each hook run starts several processes."""
    with ThreadPoolExecutor(8) as pool:
        return list(zip(cases, pool.map(function, cases)))


def denies(done):
    if done.returncode == 2:
        return True
    try:
        return json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    except (ValueError, KeyError):
        return False


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.home = temp_dir(self, "ho.me+(x)")
        done, hooks = build(self.home)
        self.assertEqual(0, done.returncode, done.stderr)
        self.command = next(h["command"] for _, _, h in emitted(hooks) if "guard-sensitive-paths" in h["command"])
        self.env = {"HOME": str(self.home)}

    def payload(self, command):
        return json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}})

    def direct(self, command):
        return sh(shlex.quote(str(GUARD)), self.payload(command), self.env)

    def adapted(self, command):
        return sh(self.command, self.payload(command), self.env, str(self.home))

    def fill(self, text):
        return text.replace("{H}", str(self.home))

    def test_string_commands_reach_codex_unchanged(self):
        # Given
        self.assertIsNotNone(shutil.which("jq"), "the guard needs jq")
        cases = [self.fill(case) for case in DENIED]
        # When
        results = parallel(lambda case: (self.direct(case), self.adapted(case)), cases)
        # Then
        for case, (direct, adapted) in results:
            with self.subTest(case=case):
                self.assertTrue(denies(direct), "the table case is not denied by the script")
                self.assertEqual((direct.returncode, direct.stdout), (adapted.returncode, adapted.stdout))

    def test_allowed_commands_stay_silent(self):
        # Given
        cases = [self.fill(case) for case in ALLOWED]
        # When
        results = parallel(lambda case: (self.direct(case), self.adapted(case)), cases)
        # Then
        for case, (direct, adapted) in results:
            with self.subTest(case=case):
                self.assertFalse(denies(direct))
                self.assertEqual((0, ""), (adapted.returncode, adapted.stdout))

    def test_list_commands_are_denied_like_the_script_denies_them(self):
        # Given
        cases = [["bash", "-lc", self.fill(case)] for case in DENIED]
        cases += [["cat", self.fill("{H}/.netrc")], ["cat", "~/.ssh/id_rsa"],
                  ["bash", "-c", 'cat "$0"', self.fill("{H}/.ssh/id_rsa")],
                  ["bash", "-c", 'cat "$1"', "x", "~/.aws/credentials"],
                  ["bash", "--init-file=~/.ssh/x", "-c", "ls"]]
        # When
        results = parallel(lambda case: (self.direct(case), self.adapted(case)), cases)
        # Then
        for case, (direct, adapted) in results:
            with self.subTest(case=case):
                self.assertTrue(denies(direct), "the table case is not denied by the script")
                self.assertTrue(denies(adapted), adapted.stdout + adapted.stderr)

    def test_missing_script_blocks_only_matching_commands(self):
        # Given
        command = self.command.replace(shlex.quote(str(GUARD)), shlex.quote(str(self.home / "gone.sh")))
        expected = [(self.fill(case), 2) for case in DENIED]
        expected += [(case, 0) for case in ("ls -la", "git status", "git push")]
        cases = [(shape, code) for case, code in expected for shape in (case, ["bash", "-lc", case])]
        # When
        results = parallel(lambda case: sh(command, self.payload(case[0]), self.env), cases)
        # Then
        for (shape, code), done in results:
            with self.subTest(case=shape):
                self.assertEqual(code, done.returncode, done.stderr)

    def test_commit_gate_filter_covers_what_the_gate_script_detects(self):
        # Given
        done, hooks = build(self.home)
        command = next(h["command"] for _, _, h in emitted(hooks) if "run-claude-config-tests" in h["command"])
        command = command.replace(shlex.quote(str(GUARD.parent / "run-claude-config-tests.sh")),
                                  shlex.quote(str(self.home / "gone.sh")))
        cases = ["git commit -m x", "(git commit)", "git --no-pager commit", 'git -C "a b" commit',
                 "git \\\n commit", "x=1 git commit", "if true; then git commit; fi", "sh -c 'git commit'"]
        expected = [(case, 2) for case in cases] + [("git status", 0), ("ls", 0)]
        # When
        results = parallel(lambda case: sh(command, self.payload(case[0]), self.env), expected)
        # Then
        for (case, code), result in results:
            with self.subTest(case=case):
                self.assertEqual(code, result.returncode, result.stderr)


if __name__ == "__main__":
    import report
    report.run()
