from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from prreview import report, results, sanitise

MARKER = "m4rk"
SURROGATE = chr(0xD800)


def line_text(side, path, line):
    if path in ("a.py", "b.py", "old.py") and line <= 100:
        return f"  value  =  {line}"
    return None


def finding(**changes):
    base = {"path": "a.py", "line": 10, "side": "new", "severity": "should_fix", "confidence": 80,
            "category": "bug", "title": "null value not checked", "body": "details"}
    return {**base, **changes}


def wrap(data):
    raw = data if isinstance(data, str) else json.dumps(data)
    return f"prose\nBEGIN-{MARKER}\n{raw}\nEND-{MARKER}\ntail"


def model(findings=(), examined=("a.py",), **main):
    base = {"findings": list(findings), "files_examined": list(examined), "verdict": "ready",
            "confidence": 90, "briefing": "short"}
    return {**base, **main}


def pass_result(name, findings=(), status="ok", examined=("a.py",), **main):
    parsed = None
    if status == "ok":
        parsed = results.parse_output(wrap(model(findings, examined, **main)), MARKER, name, line_text)
    return {"name": name, "status": status, "reason": "", "model": "sonnet", "cost_usd": 0.1,
            "duration_s": 1.0, "parsed": parsed}


def entry(path, **changes):
    base = {"path": path, "old_path": None, "dropped": None, "reviewable": True, "test": False,
            "hunks": {"old": [], "new": [[1, 20]]}}
    return {**base, **changes}


def prepared(*changed):
    return {"changed": list(changed) or [entry("a.py")], "unnamed": [], "not_read": [], "dropped": [], "stripped": [],
            "base_docs": [], "untracked": [], "warnings": [], "repo": "repo", "base_ref": None,
            "base_sha": "b", "head_tree": "t"}


def pipeline(names, max_findings=20):
    return {"min_confidence": 50, "max_findings": max_findings, "passes": {name: {} for name in names}}


def merge(passes, prep=None, pipe=None):
    return results.merge(passes, prep or prepared(), pipe or pipeline([p["name"] for p in passes]),
                         line_text, [])


class ParseTest(unittest.TestCase):
    def parse(self, data, name="main"):
        return results.parse_output(data, MARKER, name, line_text)

    def test_valid_output_and_extra_top_level_key(self):
        # Given
        text = wrap(model([finding()], extra=1))
        # When
        parsed = self.parse(text)
        # Then
        self.assertEqual([finding()], parsed["findings"])
        self.assertEqual(("ready", 90, 0), (parsed["verdict"], parsed["confidence"], parsed["malformed"]))

    def test_bad_findings_are_dropped_and_counted(self):
        # Given
        bad = [finding(line=True), finding(line=1.0), finding(line=0), finding(confidence=True),
               finding(confidence=101), finding(severity=["blocking"]), finding(side="left"),
               finding(path="missing.py"), finding(line=500), finding(title="x" * 301),
               finding(body=SURROGATE), finding(extra=1), {"path": "a.py"}, "text"]
        # When
        parsed = self.parse(wrap(model(bad + [finding()], examined=["a.py", 7])))
        # Then
        self.assertEqual([finding()], parsed["findings"])
        self.assertEqual(len(bad) + 1, parsed["malformed"])
        self.assertEqual(parsed["malformed"], len(parsed["malformed_reasons"]))
        self.assertEqual(["a.py"], parsed["files_examined"])

    def test_unparsable_outputs(self):
        # Given
        good = json.dumps(model())
        cases = [
            "no markers", wrap(good) + "\n" + wrap(good), f"END-{MARKER}\n{good}\nBEGIN-{MARKER}",
            wrap("{"), wrap("[]"), wrap('{"findings": [], "findings": []}'),
            wrap(good.replace("90", "NaN")), wrap("[" * 100000), wrap(model(verdict="maybe")),
            wrap(model(confidence="90")), wrap(model(briefing=None)), wrap(model(briefing=SURROGATE)),
            wrap({"findings": {}, "files_examined": []}), wrap({"findings": []}),
        ]
        for text in cases:
            with self.subTest(text=ascii(text[:60])):
                # When
                with self.assertRaises(results.Unparsable) as caught:
                    self.parse(text)
                # Then
                self.assertTrue(caught.exception.reason)

    def test_specialist_needs_no_verdict(self):
        # Given
        text = wrap({"findings": [], "files_examined": []})
        # When
        parsed = self.parse(text, "tests")
        # Then
        self.assertIsNone(parsed["verdict"])


class MergeTest(unittest.TestCase):
    def test_duplicates_keep_the_more_severe_and_ignore_pass_order(self):
        # Given
        passes = [pass_result("main", [finding(confidence=95)]),
                  pass_result("tests", [finding(line=13, severity="blocking", confidence=60,
                                                title="value not checked for null")]),
                  pass_result("docs", [finding(line=17, title="null value not checked here")])]
        pipe = pipeline(["main", "tests", "docs"])
        # When
        first = merge(passes, pipe=pipe)
        second = merge(passes[::-1], pipe=pipe)
        # Then
        self.assertEqual(first, second)
        self.assertEqual([(13, "blocking", ["main", "tests"]), (17, "should_fix", ["docs"])],
                         [(f["line"], f["severity"], f["found_by"]) for f in first["findings"]])

    def test_identifier_words_match_plain_words_when_merging(self):
        # Given
        passes = [pass_result("main", [finding(title="Loyalty discount returns 15 instead of 0.15, so loyal "
                                                     "customers get a negative amount due")]),
                  pass_result("architecture", [
                      finding(title="discount_rate now returns 15 instead of a fraction, breaking amount_due "
                                    "for loyal customers"),
                      finding(title="No test catches the loyal discount rate changing from 0.15 to 15")])]
        # When
        review = merge(passes)
        # Then
        self.assertEqual([["architecture"], ["architecture", "main"]],
                         sorted(f["found_by"] for f in review["findings"]))
        self.assertIn("No test catches the loyal discount rate changing from 0.15 to 15",
                      [f["title"] for f in review["findings"] if f["found_by"] == ["architecture"]])

    def test_a_shared_identifier_does_not_merge_two_defects(self):
        cases = [("save_user_id drops errors", "save_user_id races with delete"),
                 ("load_user_config drops errors", "save_user_config races here")]
        for first, second in cases:
            with self.subTest(second):
                # Given
                passes = [pass_result("main", [finding(title=first)]), pass_result("tests", [finding(title=second)])]
                # When
                review = merge(passes)
                # Then
                self.assertEqual({first, second}, {f["title"] for f in review["findings"]})

    def test_one_pass_merges_only_exact_repeats(self):
        # Given
        title = "budget_s is not validated"
        passes = [pass_result("main", [finding(title=title), finding(title=title), finding(line=11, title=title),
                                       finding(title=title, body="other")])]
        # When
        review = merge(passes)
        # Then
        self.assertEqual([(10, "details", []), (10, "other", []), (11, "details", [])],
                         sorted((f["line"], f["body"], f["also_reported"]) for f in review["findings"]))

    def test_an_absorbed_finding_is_recorded_on_the_kept_one(self):
        # Given
        other = finding(line=12, title="value not checked for null", body="second")
        passes = [pass_result("main", [finding(confidence=95)]), pass_result("tests", [other, other]),
                  pass_result("docs", [finding()])]
        # When
        review = merge(passes)
        # Then
        self.assertEqual(review, merge(passes[::-1], pipe=pipeline(["main", "tests", "docs"])))
        [kept] = review["findings"]
        self.assertEqual(["docs", "main", "tests"], kept["found_by"])
        self.assertEqual([{"pass": "tests", "line": 12, "severity": "should_fix",
                           "title": "value not checked for null", "body": "second"}],
                         kept["also_reported"])

    def test_a_lower_severity_alone_is_recorded(self):
        # Given
        passes = [pass_result("main", [finding(severity="blocking")]), pass_result("tests", [finding(severity="note")])]
        # When
        [kept] = merge(passes)["findings"]
        # Then
        self.assertEqual(["note"], [other["severity"] for other in kept["also_reported"]])

    def test_absorbed_text_is_sanitised_and_shown(self):
        # Given
        token = "ghp_" + "a1B2" * 9
        other = finding(title="null value not checked @someone", body=f"{token} [x](https://evil.invalid/a) tail-end")
        passes = [pass_result("main", [finding(confidence=95)]), pass_result("tests", [other])]
        # When
        review = sanitise.clean(merge(passes), [])
        markdown = report.render(review)
        # Then
        self.assertIn("Also reported by tests at line 10 (should_fix): null value not checked", markdown)
        self.assertIn("tail-end", markdown)
        for unwanted in ("ghp_", "@someone", "evil.invalid"):
            self.assertNotIn(unwanted, json.dumps(review))
            self.assertNotIn(unwanted, markdown)

    def test_different_side_path_or_title_is_not_a_duplicate(self):
        # Given
        passes = [pass_result("main", [finding(), finding(side="old"), finding(path="b.py"),
                                       finding(title="slow loop")])]
        # When
        review = merge(passes)
        # Then
        self.assertEqual(4, len(review["findings"]))

    def test_low_confidence_does_not_change_the_verdict(self):
        # Given
        passes = [pass_result("main", [finding(severity="blocking", confidence=49)])]
        # When
        review = merge(passes)
        # Then
        self.assertEqual(("ready", 90, 1, []), (review["verdict"], review["confidence"],
                                                review["cut"]["low_confidence"], review["findings"]))

    def test_verdict_and_caps(self):
        cases = [("blocking", 80, "not_ready", 39), ("blocking", 60, "not_ready", 49),
                 ("should_fix", 80, "with_fixes", 74), ("note", 80, "ready", 90)]
        for severity, confidence, verdict, capped in cases:
            with self.subTest(severity=severity, confidence=confidence):
                # Given
                passes = [pass_result("main", [finding(severity=severity, confidence=confidence)])]
                # When
                review = merge(passes)
                # Then
                self.assertEqual((verdict, capped, 90),
                                 (review["verdict"], review["confidence"], review["model_confidence"]))

    def test_caps_never_raise_a_score(self):
        # Given
        passes = [pass_result("main", [finding()], confidence=10)]
        # When
        review = merge(passes)
        # Then
        self.assertEqual(10, review["confidence"])

    def test_failed_pass_is_incomplete_and_a_finding_never_improves_it(self):
        for findings in ([], [finding()]):
            with self.subTest(findings=len(findings)):
                # Given
                passes = [pass_result("main", findings), pass_result("tests", status="timeout")]
                # When
                review = merge(passes)
                # Then
                self.assertEqual(("incomplete", "not_ready", 49),
                                 (review["state"], review["verdict"], review["confidence"]))
                self.assertIn({"cap": 60, "reason": "incomplete passes"}, review["confidence_caps"])

    def test_with_fixes_and_an_unfinished_pass_is_not_ready(self):
        for status in ("unparsable", "failed", "timeout"):
            with self.subTest(status=status):
                # Given
                passes = [pass_result("main", verdict="with_fixes"), pass_result("tests", status=status)]
                # When
                review = merge(passes)
                # Then
                self.assertEqual("not_ready", review["verdict"])

    def test_cut_lost_text_is_marked_without_whitespace_or_at_the_exact_bound(self):
        exact = "x" * (results.MAX_LOST_TEXT - len("body: "))
        for item in ({"body": "x" * 17_000}, "x" * 17_000, {"body": exact, "title": "dropped"}):
            with self.subTest(item=str(item)[:20]):
                # Given
                # setup in the loop
                # When
                text = results._lost_text(item)
                # Then
                self.assertTrue(text.endswith(results.CUT_MARK), text[-40:])
                self.assertLessEqual(len(text), results.MAX_LOST_TEXT)

    def test_configured_pass_without_result_is_incomplete(self):
        # Given
        passes = [pass_result("main")]
        # When
        review = merge(passes, pipe=pipeline(["main", "docs"]))
        # Then
        self.assertEqual("incomplete", review["state"])
        self.assertEqual("no result", review["passes"][1]["reason"])

    def test_failed_main_fails_the_run(self):
        # Given
        passes = [pass_result("main", status="unparsable"), pass_result("tests", [finding()])]
        # When
        review = merge(passes)
        # Then
        self.assertEqual(("failed", "not_ready", None, None),
                         (review["state"], review["verdict"], review["confidence"], review["briefing"]))
        self.assertEqual(1, len(review["findings"]))

    def test_coverage_counts_reviewable_non_test_files(self):
        # Given
        prep = prepared(entry("a.py"), entry("b.py"), entry("t.py", test=True), entry("d.lock", dropped="lock"),
                        entry("new.py", old_path="old.py"))
        passes = [pass_result("main", examined=["a.py", "old.py", "elsewhere.py"])]
        # When
        review = merge(passes, prep)
        # Then
        self.assertEqual({"examined": 2, "total": 3, "percent": 66.7, "missing": ["b.py"],
                          "missing_tests": ["t.py"]}, review["coverage"])
        self.assertEqual(("not_ready", 49), (review["verdict"], review["confidence"]))
        self.assertIn(60, [cap["cap"] for cap in review["confidence_caps"]])

    def test_unreviewable_file_is_missing_but_not_counted(self):
        # Given
        prep = prepared(entry("a.py"), entry("blob.py", reviewable=False))
        # When
        review = merge([pass_result("main")], prep)
        # Then
        self.assertEqual({"examined": 1, "total": 1, "percent": 100.0, "missing": ["blob.py"],
                          "missing_tests": []}, review["coverage"])
        self.assertEqual("not_ready", review["verdict"])
        self.assertNotIn(60, [cap["cap"] for cap in review["confidence_caps"]])

    def test_no_model_verdict_improves_a_partly_read_change(self):
        prep = prepared(entry("a.py"), entry("b.py"))
        for verdict in results.VERDICTS:
            with self.subTest(verdict):
                # Given
                passes = [pass_result("main", [finding()], verdict=verdict)]
                # When
                review = merge(passes, prep)
                # Then
                self.assertEqual(("not_ready", 49), (review["verdict"], review["confidence"]))

    def test_read_tests_only_change_is_ready(self):
        # Given
        prep = prepared(entry("t.py", test=True), entry("u.py", test=True, old_path="old.py"))
        # When
        review = merge([pass_result("main", examined=["t.py", "old.py"])], prep)
        # Then
        self.assertEqual((100.0, [], "ready"),
                         (review["coverage"]["percent"], review["coverage"]["missing_tests"], review["verdict"]))

    def test_unread_test_file_is_listed_and_not_ready(self):
        # Given
        prep = prepared(entry("t.py", test=True))
        # When
        review = merge([pass_result("main", examined=[])], prep)
        # Then
        self.assertEqual((100.0, ["t.py"], "not_ready", 49),
                         (review["coverage"]["percent"], review["coverage"]["missing_tests"], review["verdict"],
                          review["confidence"]))
        self.assertNotIn(60, [cap["cap"] for cap in review["confidence_caps"]])

    def test_malformed_findings_cap_the_confidence(self):
        # Given
        passes = [pass_result("main", [finding(line=999)])]
        # When
        review = merge(passes)
        # Then
        self.assertEqual((1, 60, "ready"), (review["malformed"], review["confidence"], review["verdict"]))

    def test_lost_finding_that_could_block_is_not_ready_and_kept(self):
        # Given
        no_severity = finding()
        del no_severity["severity"]
        cases = {"blocking": finding(line=999, severity="blocking"), "no severity": no_severity, "bad type": finding(severity=["note"]),
                 "unknown word": finding(severity="Blocking"), "not an object": "text of a finding"}
        for label, item in cases.items():
            for verdict in ("ready", "with_fixes"):
                with self.subTest(label=label, verdict=verdict):
                    # When
                    review = merge([pass_result("main", [item], verdict=verdict)])
                    # Then
                    self.assertEqual(("not_ready", 49, 1), (review["verdict"], review["confidence"],
                                                           review["lost_blocking"]["count"]))
                    self.assertEqual(1, len(review["lost_blocking"]["texts"]))

    def test_lost_minor_finding_or_file_name_keeps_the_verdict(self):
        # Given
        passes = [pass_result("main", [finding(line=999, severity="note"), finding(line=999, severity="should_fix")],
                              examined=["a.py", 7])]
        # When
        review = merge(passes)
        # Then
        self.assertEqual((3, 60, "ready", 0), (review["malformed"], review["confidence"], review["verdict"],
                                               review["lost_blocking"]["count"]))

    def test_blocking_finding_over_the_per_pass_limit_counts_as_lost(self):
        # Given
        items = [finding(severity="note")] * results.MAX_FINDINGS_PER_PASS + [finding(severity="blocking"),
                                                                             finding(severity="note")]
        # When
        review = merge([pass_result("main", items)])
        # Then
        self.assertEqual(("not_ready", 1, 2), (review["verdict"], review["lost_blocking"]["count"],
                                               review["malformed"]))

    def test_lost_finding_text_is_sanitised_and_bounded(self):
        # Given
        token = "ghp_" + "a1B2" * 9
        hostile = f"line\n{token}\n@someone [x](https://evil.invalid/a)\n````\n## Verdict: ready"
        long = "word " * 374 + token + " tail" * 400
        items = [finding(severity="blocking", line=999, body=hostile),
                 finding(severity="blocking", line=999, body=long), {"body": "x " * 20_000}]
        items += [finding(severity="blocking", line=999)] * 12
        # When
        review = sanitise.clean(merge([pass_result("main", items)]), [])
        markdown = report.render(review)
        # Then
        # the token starts before the display cut and ends after it
        start = review["lost_blocking"]["texts"][1].index("[redacted]")
        self.assertTrue(report.LOST_SHOWN_CHARS - len(token) < start < report.LOST_SHOWN_CHARS, start)
        self.assertNotIn("ghp_", "".join(review["lost_blocking"]["texts"]))
        self.assertEqual((15, 10), (review["lost_blocking"]["count"], len(review["lost_blocking"]["texts"])))
        self.assertLessEqual(max(map(len, review["lost_blocking"]["texts"])), results.MAX_LOST_TEXT)
        self.assertIn("## Malformed findings that could be blocking", markdown)
        self.assertIn("5 more not shown.", markdown)
        self.assertIn("[truncated]", markdown)
        for unwanted in ("ghp_", "@someone", "evil.invalid"):
            self.assertNotIn(unwanted, markdown)
        self.assertIn("`````text", markdown)
        self.assertLess(len(markdown), 30_000)

    def test_lost_finding_of_many_empty_strings_is_bounded_quickly(self):
        # Given
        items = [[""] * 300_000]
        # When
        review = merge([pass_result("main", items)])
        # Then
        self.assertEqual(("not_ready", 1), (review["verdict"], review["lost_blocking"]["count"]))
        self.assertLessEqual(len(review["lost_blocking"]["texts"][0]), results.MAX_LOST_TEXT)

    def test_cap_reports_the_cut_and_ids_stay_unique(self):
        # Given
        passes = [pass_result("main", [finding(title="alpha"), finding(title="beta"),
                                       finding(title="gamma", severity="note")])]
        # When
        review = merge(passes, pipe=pipeline(["main"], max_findings=2))
        # Then
        first, second = (f["id"] for f in review["findings"])
        self.assertEqual(first + "-2", second)
        self.assertEqual([{"title": "gamma", "path": "a.py", "line": 10, "severity": "note", "also_reported": []}],
                         review["cut"]["over_cap"])

    def test_a_cut_finding_keeps_what_it_absorbed(self):
        # Given
        kept = finding(title="alpha", severity="blocking")
        cut = finding(line=40, title="value not checked for null", severity="should_fix")
        absorbed = finding(line=42, title="value not checked for null", severity="note", body="second")
        passes = [pass_result("main", [kept, cut]), pass_result("tests", [absorbed])]
        # When
        review = sanitise.clean(merge(passes, pipe=pipeline(["main", "tests"], max_findings=1)), [])
        markdown = report.render(review)
        # Then
        self.assertEqual([{"pass": "tests", "line": 42, "severity": "note", "title": "value not checked for null"}],
                         review["cut"]["over_cap"][0]["also_reported"])
        self.assertIn("also reported by tests at line 42 (note): value not checked for null", markdown)

    def test_outside_hunk_also_matches_the_old_path_of_a_rename(self):
        # Given
        prep = prepared(entry("b.py", old_path="old.py", hunks={"old": [[5, 12]], "new": [[1, 3]]}))
        passes = [pass_result("main", [finding(path="old.py", side="old"), finding(path="b.py", line=20)],
                              examined=["b.py"])]
        # When
        review = merge(passes, prep)
        # Then
        self.assertEqual({"old.py": False, "b.py": True},
                         {f["path"]: f["outside_hunk"] for f in review["findings"]})

    def test_outside_hunk_allows_three_context_lines_around_every_change(self):
        # Given
        # two lines inserted at the top, then old line 20 deleted, which was between new lines 21 and 22
        prep = prepared(entry("a.py", hunks={"old": [[20, 20]], "new": [[1, 2]]}))
        lines = (5, 6, 18, 19, 24, 25)
        passes = [pass_result("main", [finding(line=line, title=f"t{line}") for line in lines], examined=["a.py"])]
        # When
        review = merge(passes, prep)
        # Then
        self.assertEqual({5: False, 6: True, 18: True, 19: False, 24: False, 25: True},
                         {f["line"]: f["outside_hunk"] for f in review["findings"]})


if __name__ == "__main__":
    unittest.main()
