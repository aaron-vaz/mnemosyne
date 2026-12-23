"""Tests for review_outcome.py. The events log is always in a temp dir."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

KB_DIR = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, KB_DIR)
import kb_events  # noqa: E402

WRAPPER = os.path.join(KB_DIR, "mnemosyne")
NO_ENV = ("KB_EVENT_ACTOR", "KB_SESSION_ID", "KB_LEARN_CHILD", "CLAUDECODE", "KB_EVENTS_TS", "KB_EVENTS",
          "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE")


class OutcomeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.log = os.path.join(self.tmp, "mon", "events.log")
        self.env = {k: v for k, v in os.environ.items() if k not in NO_ENV}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", KB_EVENTS_LOG=self.log, KB_HEALTH_PYTHON=sys.executable)
        self.cwd = os.path.join(self.tmp, "plain")
        os.mkdir(self.cwd)

    def run_outcome(self, *args, cwd=None, **env):
        return subprocess.run([WRAPPER, "outcome"] + list(args), cwd=cwd or self.cwd, env=dict(self.env, **env),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=30)

    def rows(self):
        return kb_events.read_events(environ=self.env)[0]

    def table(self, *args):
        result = self.run_outcome("--stats", *args)
        self.assertEqual(0, result.returncode, result.stderr)
        return [line.split() for line in result.stdout.splitlines()[1:]]

    def test_records_one_row_per_nonzero_count_outside_usage(self):
        # Given
        # setup in setUp
        # When
        result = self.run_outcome("--blocking-fixed", "2", "--note-left", "3", "--note-fixed", "0",
                                  KB_SESSION_ID="s1", KB_EVENTS_TS="2026-01-02T03:04:05Z")
        # Then
        self.assertEqual(0, result.returncode, result.stderr)
        rows = self.rows()
        self.assertEqual([("review", "blocking-fixed", "ok", 2, "plain", [], "-"),
                          ("review", "note-left", "ok", 3, "plain", [], "-")],
                         [(r["event"], r["kind"], r["status"], r["n"], r["project"], r["slugs"], r["detail"])
                          for r in rows])
        self.assertEqual([], kb_events.usage_only(rows))

    def test_linked_worktree_reports_the_main_checkout_name(self):
        # Given
        main = os.path.join(self.tmp, "myrepo")
        tree = os.path.join(self.tmp, "myrepo-feature")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t", "-C"]
        for args in ([self.tmp, "init", "-q", main],
                     [main, "commit", "-q", "--allow-empty", "--no-verify", "-m", "x"],
                     [main, "worktree", "add", "-q", tree]):
            subprocess.run(git + args, env=self.env, check=True)
        # When
        self.run_outcome("--note-fixed", "1", cwd=tree)
        # Then
        self.assertEqual(["myrepo"], [r["project"] for r in self.rows()])

    def test_bad_arguments_write_nothing(self):
        # Given
        cases = ([], ["--blocking-fixed", "0"], ["--blocking-fixed", "-1"], ["--blocking-fixed", "1.5"],
                 ["--blocking-fixed", "+1"], ["--blocking-fixed", "x"], ["--note-fixed", "1", "--days", "3"],
                 ["--stats", "--note-fixed", "1"], ["--stats", "--days", "0"])
        for args in cases:
            # When
            result = self.run_outcome(*args)
            # Then
            self.assertEqual(2, result.returncode, args)
        self.assertFalse(os.path.exists(self.log))

    def test_says_when_nothing_is_written(self):
        # Given
        blocker = os.path.join(self.tmp, "file")
        open(blocker, "w").close()
        # When
        off = self.run_outcome("--note-fixed", "1", KB_EVENTS="off")
        failed = self.run_outcome("--note-fixed", "1", KB_EVENTS_LOG=os.path.join(blocker, "events.log"))
        # Then
        self.assertEqual(0, off.returncode)
        self.assertIn("nothing recorded", off.stdout)
        self.assertEqual(1, failed.returncode)
        self.assertIn("0 of 1 rows recorded", failed.stderr)
        self.assertFalse(os.path.exists(self.log))

    def test_stats_sums_and_filters(self):
        # Given
        old = time.strftime(kb_events.TS_FORMAT, time.gmtime(time.time() - 40 * 86400))
        self.run_outcome("--blocking-fixed", "3", "--blocking-rejected", "1", "--note-left", "2", "--project", "a")
        self.run_outcome("--blocking-fixed", "1", "--project", "b")
        self.run_outcome("--blocking-rejected", "4", "--project", "a", KB_EVENTS_TS=old)
        # When
        everything = self.table()
        recent = self.table("--days", "30", "--project", "a")
        # Then
        self.assertEqual([["blocking", "4", "5", "0", "44%"], ["note", "0", "0", "2", "n/a"]], everything)
        self.assertEqual([["blocking", "3", "1", "0", "75%"], ["note", "0", "0", "2", "n/a"]], recent)


if __name__ == "__main__":
    unittest.main()
