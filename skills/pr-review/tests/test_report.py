from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from prreview import report, results, sanitise

MARKER = "m4rk"
TOKEN = "gh" + "p_" + "z9" * 20
HOSTILE = "x\n# FORGED\n```\n| a | <img src=y> <x-y> " + chr(64) + "victim " + TOKEN


def line_text(side, path, line):
    return "code"


def pass_result(name, status="ok", findings=(), cost=0.5):
    parsed = None
    if status == "ok":
        body = {"findings": list(findings), "files_examined": [HOSTILE], "verdict": "ready", "confidence": 90,
                "briefing": HOSTILE}
        text = f"BEGIN-{MARKER}\n{json.dumps(body)}\nEND-{MARKER}"
        parsed = results.parse_output(text, MARKER, name, line_text)
    return {"name": name, "status": status, "reason": HOSTILE, "model": "sonnet", "cost_usd": cost,
            "duration_s": 2.0, "parsed": parsed}


def review(passes, hostile=HOSTILE):
    prepared = {
        "changed": [{"path": hostile, "old_path": None, "dropped": None, "reviewable": True, "test": False,
                     "hunks": {"old": [], "new": []}}],
        "not_read": [{"path": hostile, "reason": hostile}], "dropped": [{"path": hostile, "reason": hostile}],
        "stripped": [hostile], "base_docs": [{"path": hostile, "file": hostile, "reason": hostile}],
        "untracked": [hostile], "warnings": [hostile], "repo": hostile, "base_ref": hostile, "base_sha": "b",
        "head_tree": "t", "unnamed": [],
    }
    pipeline = {"min_confidence": 50, "max_findings": 20, "passes": {p["name"]: {} for p in passes}}
    merged = results.merge(passes, prepared, pipeline, line_text, [(403, hostile)])
    return sanitise.clean(merged, [])


def outside_fences(markdown):
    out, fence = [], None
    for line in markdown.split("\n"):
        ticks = re.match(r"`{3,}", line)
        if fence is None and ticks:
            fence = ticks.group()
        elif fence is None:
            out.append(line)
        elif line == fence:
            fence = None
    return out, fence


class RenderTest(unittest.TestCase):
    def test_hostile_strings_cannot_leave_their_place(self):
        # Given
        item = {"path": HOSTILE, "line": 1, "side": "new", "severity": "blocking", "confidence": 90,
                "category": HOSTILE[:90], "title": HOSTILE, "body": HOSTILE}
        data = review([pass_result("main", findings=[item])])
        # When
        json.dumps(data).encode("utf-8")
        markdown = report.render(data)
        # Then
        lines, open_fence = outside_fences(markdown)
        self.assertIsNone(open_fence)
        self.assertEqual([], [line for line in lines if line.startswith(("# FORGED", "```", "| a"))])
        for line in lines:
            line = re.sub(r"(`+).*?\1", "", line)
            self.assertNotRegex(line, r"(?<!\\)<")
        self.assertNotIn(TOKEN, markdown)
        self.assertNotIn(chr(64) + "victim", markdown)
        self.assertIn("outside the diff", markdown)

    def test_incomplete_run_never_reads_as_no_findings(self):
        # Given
        data = review([pass_result("main"), pass_result("tests", "over_budget", cost=None)], "a.py")
        # When
        markdown = report.render(data)
        # Then
        self.assertIn("REVIEW INCOMPLETE", markdown)
        self.assertIn("NOT a clean result", markdown)
        self.assertIn("tests (over_budget)", markdown)
        self.assertNotIn("\nNo findings.\n", markdown)
        self.assertIn("Total cost of the passes: unknown (known part: 0.50 USD)", markdown)

    def test_paths_are_readable_code_spans(self):
        # Given
        data = review([pass_result("main")], "my_file.py")
        # When
        markdown = report.render(data)
        # Then
        self.assertIn("- Not covered: `my_file.py`", markdown)

    def test_unread_test_file_is_reported(self):
        # Given
        data = review([pass_result("main")], "a.py")
        data["coverage"].update(missing=[], missing_tests=["tests/test_a.py"])
        # When
        markdown = report.render(data)
        # Then
        self.assertIn("- Not covered (test file): `tests/test_a.py`", markdown)
        self.assertNotIn("\nNo findings.\n", markdown)

    def test_failed_run_says_so(self):
        # Given
        data = review([pass_result("main", "failed")], "a.py")
        # When
        markdown = report.render(data)
        # Then
        self.assertIn("RUN FAILED", markdown)
        self.assertIn("Verdict: **not_ready**", markdown)
        self.assertIn("Confidence: none", markdown)


if __name__ == "__main__":
    unittest.main()
