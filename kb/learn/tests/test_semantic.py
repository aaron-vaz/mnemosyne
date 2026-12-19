"""Tests for the kb-learn semantic client. Run: python3 -I kb/learn/tests/test_semantic.py

The backend is a fake python script in a temp dir; no model, no venv and no real KB are touched.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
LEARN = os.path.dirname(HERE)
sys.path.insert(0, LEARN)

import semantic  # noqa: E402


def good(extra_entries=(), queries=()):
    return {"method": "embedding", "model": "fake", "queries": list(queries), "entries": [
        {"slug": "alpha-note", "store": "public",
         "neighbours": [{"slug": "beta-note", "store": "private", "cosine": 0.75}]},
        {"slug": "beta-note", "store": "private",
         "neighbours": [{"slug": "alpha-note", "store": "public", "cosine": 0.75}]}] + list(extra_entries)}


class SemanticClientTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.kb = os.path.join(self.tmp, "kb")
        os.makedirs(self.kb)
        with open(os.path.join(self.kb, "kb_semantic.py"), "w") as handle:
            handle.write("")
        self.log = os.path.join(self.tmp, "calls.json")

    def fake(self, body):
        """An executable script run as the backend python; `body` is Python source."""
        path = os.path.join(self.tmp, "fake-python")
        with open(path, "w") as handle:
            handle.write("#!{}\n{}".format(sys.executable, body))
        os.chmod(path, stat.S_IRWXU)
        return path

    def printing(self, payload, extra=""):
        script = ("import json, sys\nstdin = sys.stdin.read()\n"
                  "json.dump({{'argv': sys.argv, 'stdin': stdin}}, open({!r}, 'w'))\n{}"
                  "sys.stdout.write({!r})\n").format(self.log, extra, payload)
        return self.fake(script)

    def call(self, python, queries=(), timeout=20):
        env = {"KB_SEMANTIC_PYTHON": python, "PATH": os.environ.get("PATH", "")}
        return semantic.similarity(self.kb, os.path.join(self.kb, "private"), queries, env, timeout)

    def test_good_json_becomes_the_signals_dict(self):
        # Given
        payload = good(queries=[{"query": "retry backoff", "matches": [
            {"slug": "alpha-note", "store": "public", "cosine": 0.5}]}])
        python = self.printing(json.dumps(payload))

        # When
        result = self.call(python, ["retry backoff"])

        # Then
        self.assertEqual("embedding", result["method"])
        self.assertEqual({("alpha-note", "public", "beta-note", "private"): 0.75}, result["pairs"])
        self.assertEqual([("beta-note", "private", 0.75)], result["neighbours"][("alpha-note", "public")])
        self.assertEqual({"retry backoff": [("alpha-note", "public", 0.5)]}, result["queries"])

    def test_queries_go_on_stdin_not_argv(self):
        # Given
        python = self.printing(json.dumps(good()))
        secret = "needle phrase from a transcript"

        # When
        result = self.call(python, [secret])

        # Then
        self.assertIsNotNone(result)
        with open(self.log) as handle:
            seen = json.load(handle)
        self.assertEqual({"queries": [secret]}, json.loads(seen["stdin"]))
        self.assertNotIn(secret, " ".join(seen["argv"]))
        self.assertEqual(["similar"], seen["argv"][2:3])

    def test_failures_give_none(self):
        # Given
        cases = {
            "not json": self.printing("this is not json"),
            "non-finite": self.printing(json.dumps(good()).replace("0.75", "NaN", 1)),
            "bad slug": self.printing(json.dumps(good([{"slug": "../x", "store": "public", "neighbours": []}]))),
            "bad store": self.printing(json.dumps(good([{"slug": "gamma-note", "store": "other", "neighbours": []}]))),
            "cosine out of range": self.printing(json.dumps(good()).replace("0.75", "1.5", 1)),
            "cosine bool": self.printing(json.dumps(good()).replace("0.75", "true", 1)),
            "extra key": self.printing(json.dumps(dict(good(), extra=1))),
            "wrong method": self.printing(json.dumps(dict(good(), method="words"))),
            "unknown query": self.printing(json.dumps(good(queries=[{"query": "nobody asked", "matches": []}]))),
            "exit 3": self.printing(json.dumps(good()), "sys.exit(3)\n"),
        }
        for label, python in cases.items():
            # When
            result = self.call(python, ["asked"])

            # Then
            self.assertIsNone(result, label)

    def test_huge_output_gives_none(self):
        # Given
        python = self.fake("import sys\nsys.stdin.read()\nsys.stdout.write('x' * (3 * 1024 * 1024))\n")

        # When
        result = self.call(python)

        # Then
        self.assertIsNone(result)

    def test_timeout_gives_none_and_kills_the_child(self):
        # Given
        python = self.fake("import sys, time\nsys.stdin.read()\ntime.sleep(60)\n")
        started = time.monotonic()

        # When
        result = self.call(python, timeout=1)

        # Then
        self.assertIsNone(result)
        self.assertLess(time.monotonic() - started, 20)

    def test_missing_python_or_script_gives_none(self):
        # Given
        python = self.printing(json.dumps(good()))
        os.remove(os.path.join(self.kb, "kb_semantic.py"))

        # When
        no_script = self.call(python)
        no_python = self.call(os.path.join(self.tmp, "absent"))

        # Then
        self.assertIsNone(no_script)
        self.assertIsNone(no_python)

    def test_bad_queries_give_none_without_running(self):
        # Given
        python = self.printing(json.dumps(good()))

        # When
        results = [self.call(python, queries) for queries in (["x"] * 51, [""], ["y" * 121], [3])]

        # Then
        self.assertEqual([None] * 4, results)
        self.assertFalse(os.path.exists(self.log))

    def test_python_resolves_from_semantic_home(self):
        # Given
        environ = {"KB_SEMANTIC_HOME": "/opt/kb-home"}

        # When
        path = semantic.semantic_python(environ)

        # Then
        self.assertEqual("/opt/kb-home/venv/bin/python", path)


if __name__ == "__main__":
    unittest.main()
