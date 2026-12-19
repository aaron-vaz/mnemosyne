"""Tests for kb/health/measures.py. Every fixture is invented; state lives in a temp dir, never in the real home."""
import calendar
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))
import kb_events  # noqa: E402
from health import health, measures  # noqa: E402

NOW = calendar.timegm((2026, 6, 15, 12, 0, 0))
MIDNIGHT = NOW - NOW % 86400
SESSION_A = "sessAAA1"
SESSION_B = "sessBBB2"
QUERY = "zz fixture query"
HEADER = "date\tstatus\tproject\ttags\tname\ttype\tdescription\tpath\tvisibility"


def at(days_ago, hour=0, minute=0):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(MIDNIGHT - days_ago * 86400 + hour * 3600 + minute * 60))


def day(days_ago):
    return time.strftime("%Y-%m-%d", time.gmtime(MIDNIGHT - days_ago * 86400))


def event(ts, name, kind, session="-", ms=0, slugs="-", detail="-", actor="agent", status="ok", n=0):
    cols = (ts, "1", name, kind, actor, "claude", session, "-", "zz-project", status, str(ms), str(n), slugs, detail)
    return "\t".join(cols) + "\n"


def index_row(date, status, name, kind, path, visibility="public"):
    return "\t".join((date, status, "zz-project", "t", name, kind, "d", path, visibility)) + "\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="measures-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.root = os.path.join(self.tmp, "root")
        self.log = os.path.join(self.tmp, "state", "monitor", "events.log")
        self.learn = os.path.join(self.home, ".local", "state", "mnemosyne", "learn")
        self.decoy = os.path.join(self.tmp, "decoy")
        for path in (self.home, os.path.join(self.root, "kb"), os.path.dirname(self.log), self.learn,
                     os.path.join(self.decoy, "mnemosyne", "learn")):
            os.makedirs(path)
        self.environ = {
            "HOME": self.home, "XDG_STATE_HOME": self.decoy, "KB_LEARN_STATE": os.path.join(self.decoy, "x"),
            "KB_EVENTS_LOG": self.log, "KB_HEALTH_ROOT": self.root, "PATH": os.defpath,
        }

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def events(self, *rows):
        self.write(self.log, "".join(rows))

    def index(self, *rows):
        self.write(os.path.join(self.root, "kb", "index.tsv"), HEADER + "\n" + "".join(rows))

    def ctx(self):
        ctx = health._Ctx(self.environ, NOW)
        ctx.rows, ctx.skipped = kb_events.read_events(days=None, environ=ctx.environ)
        return ctx

    def measures(self):
        return measures.collect_measures(self.ctx())


class UsageTest(Base):
    def setUp(self):
        super().setUp()
        beta = day(10) + "-beta"
        self.events(
            event(at(0, 10, 0), "push", "session", SESSION_A, 100, "alpha,%s:p" % beta),
            event(at(0, 8, 0), "push", "session", "-", 200, "gamma"),
            event(at(0, 9, 0), "push", "rule", SESSION_A, 50),
            event(at(2, 9, 0), "push", "session", SESSION_B, 4000, "alpha"),
            event(at(29, 9, 0), "push", "action", SESSION_B),
            event(at(30, 9, 0), "push", "action", SESSION_B),
            event(at(60, 9, 0), "push", "session", SESSION_B, 9000, "eps"),
            event(at(0, 10, 20), "open", "exact", SESSION_A, slugs="alpha"),
            event(at(0, 10, 45), "open", "exact", SESSION_A, slugs="%s:p" % beta),
            event(at(2, 9, 10), "open", "exact", SESSION_B, slugs="alpha"),
            event(at(0, 10, 10), "search", "fts", SESSION_A, detail=QUERY),
            event(at(0, 11, 0), "search", "fts", SESSION_A, detail=QUERY),
            event(at(2, 10, 0), "search", "fts", SESSION_B, detail="other"),
            event(at(3, 10, 0), "search", "fts", "-", detail="no-session"),
            event(at(0, 10, 5), "search", "fts", SESSION_A, detail="reviewer-only", actor="reviewer"),
            event(at(40, 10, 0), "search", "fts", SESSION_A, detail="too-old"),
        )

    def test_per_day_arrays_bucket_by_utc_day(self):
        # Given
        # events written in setUp
        # When
        usage = self.measures()["usage30"]

        # Then
        self.assertEqual(30, len(usage["pushes_per_day"]))
        self.assertEqual(30, len(usage["searches_per_day"]))
        self.assertEqual(3, usage["pushes_per_day"][29])
        self.assertEqual(1, usage["pushes_per_day"][27])
        self.assertEqual(1, usage["pushes_per_day"][0])
        self.assertEqual(5, sum(usage["pushes_per_day"]))
        self.assertEqual(2, usage["searches_per_day"][29])
        self.assertEqual(1, usage["searches_per_day"][27])
        self.assertEqual(1, usage["searches_per_day"][26])
        self.assertEqual(4, sum(usage["searches_per_day"]))

    def test_latency_median_and_p95_use_session_pushes_in_window(self):
        # Given
        # events written in setUp
        # When
        latency = self.measures()["usage30"]["push_latency_ms"]

        # Then
        self.assertEqual({"median": 200, "p95": 4000, "n": 3, "budget": health.SESSION_PUSH_BUDGET_MS}, latency)

    def test_latency_median_of_even_count_and_nearest_rank_p95(self):
        # Given
        rows = [event(at(1, 1, i), "push", "session", SESSION_A, ms) for i, ms in enumerate((10, 20, 30, 40))]
        rows += [event(at(1, 2, i), "push", "session", SESSION_A, 100 + i) for i in range(16)]
        self.events(*rows)

        # When
        latency = self.measures()["usage30"]["push_latency_ms"]

        # Then
        self.assertEqual(20, latency["n"])
        self.assertEqual(105, latency["median"])
        self.assertEqual(114, latency["p95"])

    def test_usefulness_counts_opens_within_30_minutes_in_the_same_session(self):
        # Given
        # events written in setUp
        # When
        usefulness = self.measures()["usage30"]["push_usefulness"]

        # Then
        self.assertEqual({"pushed": 3, "opened_30min": 2, "ratio": 0.667}, usefulness)

    def test_usefulness_ignores_an_open_from_another_session(self):
        # Given
        self.events(
            event(at(0, 10, 0), "push", "session", SESSION_A, 10, "alpha"),
            event(at(0, 10, 5), "open", "exact", SESSION_B, slugs="alpha"),
        )

        # When
        usefulness = self.measures()["usage30"]["push_usefulness"]

        # Then
        self.assertEqual({"pushed": 1, "opened_30min": 0, "ratio": 0.0}, usefulness)

    def test_search_compliance_uses_first_push_and_a_30_minute_window(self):
        # Given
        # events written in setUp
        # When
        compliance = self.measures()["usage30"]["search_compliance"]

        # Then
        self.assertEqual({"sessions_pushed": 2, "searched_30min": 1, "ratio": 0.5}, compliance)

    def test_searches_per_session_skips_rows_without_a_session(self):
        # Given
        # events written in setUp
        # When
        usage = self.measures()["usage30"]

        # Then
        self.assertEqual(1.5, usage["searches_per_session"])

    def test_no_events_gives_neutral_values(self):
        # Given
        self.events()

        # When
        usage = self.measures()["usage30"]

        # Then
        self.assertEqual([0] * 30, usage["pushes_per_day"])
        self.assertIsNone(usage["push_latency_ms"]["median"])
        self.assertIsNone(usage["push_usefulness"]["ratio"])
        self.assertIsNone(usage["search_compliance"]["ratio"])
        self.assertIsNone(usage["searches_per_session"])


class KbTest(Base):
    def setUp(self):
        super().setUp()
        beta = day(10) + "-beta"
        self.index(
            index_row(day(1), "active", "alpha", "feedback", "rules/alpha.md"),
            index_row("", "active", "beta", "project", "projects/x/%s.md" % beta, "private"),
            index_row("", "active", "gamma", "project", "projects/x/gamma.md"),
            index_row(day(20), "active", "delta", "reference", "rules/delta.md"),
            index_row(day(100), "active", "eps", "project", "projects/x/eps.md"),
            index_row(day(0), "stale", "zeta", "feedback", "rules/zeta.md"),
            index_row("2026-13-45", "active", "eta", "feedback", "rules/eta.md", "private"),
        )
        self.events(
            event(at(0, 10, 0), "push", "session", SESSION_A, 10, "alpha,%s:p" % beta),
            event(at(1, 8, 0), "push", "session", "-", 10, "gamma"),
            event(at(60, 9, 0), "push", "session", SESSION_B, 10, "eps"),
        )

    def test_counts_by_type_and_status(self):
        # Given
        # index written in setUp
        # When
        kb = self.measures()["kb"]

        # Then
        self.assertTrue(kb["available"])
        self.assertEqual(7, kb["total"])
        self.assertEqual(6, kb["active"])
        self.assertEqual({"feedback": 3, "project": 3, "reference": 1}, kb["by_type"])

    def test_counts_public_and_private_entries(self):
        # Given
        # index written in setUp
        # When
        kb = self.measures()["kb"]

        # Then
        self.assertEqual(5, kb["public"])
        self.assertEqual(2, kb["private"])

    def test_added_per_week_uses_the_date_column_then_the_file_name(self):
        # Given
        # index written in setUp
        # When
        kb = self.measures()["kb"]

        # Then
        self.assertEqual(12, len(kb["added_per_week"]))
        self.assertEqual([0] * 9 + [1, 1, 2], kb["added_per_week"])

    def test_entries_without_a_usable_date_are_counted_unknown(self):
        # Given
        # index written in setUp
        # When
        kb = self.measures()["kb"]

        # Then
        self.assertEqual(2, kb["added_unknown_date"])

    def test_never_surfaced_windows(self):
        # Given
        # index and events written in setUp
        # When
        kb = self.measures()["kb"]

        # Then
        self.assertEqual(3, kb["never_surfaced_30d"])
        self.assertEqual(2, kb["never_surfaced_90d"])

    def test_log_coverage_days_is_the_span_to_the_earliest_row(self):
        # Given
        # events written in setUp, the earliest is 60 days old

        # When
        kb = self.measures()["kb"]

        # Then
        self.assertEqual(60, kb["log_coverage_days"])
        self.assertIsInstance(kb["log_coverage_days"], int)

    def test_unknown_type_values_are_counted_as_other_and_never_copied(self):
        # Given
        hostile = "secret-description-pasted-here"
        self.index(index_row(day(1), "active", "alpha", "feedback", "rules/alpha.md"),
                   index_row(day(1), "active", "beta", hostile, "rules/beta.md", "private"),
                   index_row(day(1), "active", "gamma", "plan", "projects/x/gamma.md"))

        # When
        kb = self.measures()["kb"]

        # Then
        self.assertEqual({"feedback": 1, "other": 1, "plan": 1}, kb["by_type"])
        self.assertNotIn(hostile, json.dumps(kb))

    def test_same_slug_in_both_stores_is_surfaced_per_store(self):
        # Given
        self.index(index_row(day(1), "active", "twin", "feedback", "rules/twin.md"),
                   index_row(day(1), "active", "twin", "feedback", "rules/twin.md", "private"))
        self.events(event(at(0, 10, 0), "push", "session", SESSION_A, 10, "twin:p"))

        # When
        kb = self.measures()["kb"]

        # Then
        self.assertEqual(1, kb["never_surfaced_30d"])
        self.assertEqual(1, kb["never_surfaced_90d"])

    def test_missing_index_is_unavailable(self):
        # Given
        os.remove(os.path.join(self.root, "kb", "index.tsv"))

        # When
        kb = self.measures()["kb"]

        # Then
        self.assertEqual({"available": False}, kb)


class ReviewerTest(Base):
    def setUp(self):
        super().setUp()
        self.write(os.path.join(self.learn, "run.log.1"),
                   "2026-06-01T01:00:00Z run-start - reason=due\n"
                   "2026-06-01T01:00:05Z session-failed abcd1234 count=1 permanent=0\n"
                   "2026-06-01T01:02:00Z run-end - calls=3 failed=1 proposals=2 sessions=4 status=ok\n"
                   "2026-06-02T01:00:00Z run-start - reason=due\n")
        self.write(os.path.join(self.learn, "run.log"),
                   "2026-06-03T01:00:00Z run-start - reason=due\n"
                   "2026-06-03T01:00:05Z session-failed abcd1234 count=2 permanent=0\n"
                   "2026-06-03T01:00:06Z session-failed ffff0000 count=3 permanent=0\n"
                   "2026-06-03T01:00:07Z session-failed 11112222 count=1 permanent=0\n"
                   "garbage line\n"
                   "2026-06-03T01:01:30Z run-end - failed=3 proposals=0 sessions=1 status=weird\n"
                   "2026-06-04T01:00:00Z run-start - reason=due\n")
        self.write(os.path.join(self.decoy, "mnemosyne", "learn", "run.log"),
                   "2026-06-10T01:00:00Z run-start - reason=due\n")

    def test_runs_are_newest_first_with_duration_and_status(self):
        # Given
        # logs written in setUp
        # When
        runs = self.measures()["reviewer_runs"]

        # Then
        self.assertEqual(["2026-06-04T01:00:00Z", "2026-06-03T01:00:00Z", "2026-06-02T01:00:00Z",
                          "2026-06-01T01:00:00Z"], [run["started"] for run in runs])
        self.assertEqual("running", runs[0]["status"])
        self.assertIsNone(runs[0]["duration_s"])
        self.assertEqual({"started": "2026-06-03T01:00:00Z", "duration_s": 90, "sessions": 1, "proposals": 0,
                          "failed": 3, "status": "unknown"}, runs[1])
        self.assertEqual("unknown", runs[2]["status"])
        self.assertIsNone(runs[2]["duration_s"])
        self.assertEqual({"started": "2026-06-01T01:00:00Z", "duration_s": 120, "sessions": 4, "proposals": 2,
                          "failed": 1, "status": "ok"}, runs[3])

    def test_repeat_failures_count_distinct_sessions_with_count_two_or_more(self):
        # Given
        # logs written in setUp
        # When
        repeated = self.measures()["reviewer_repeat_failures"]

        # Then
        self.assertEqual(2, repeated)

    def test_runs_are_capped_at_20_and_repeats_only_come_from_kept_runs(self):
        # Given
        lines = ["2026-05-01T01:00:00Z run-start - reason=due\n",
                 "2026-05-01T01:00:01Z session-failed 99998888 count=5 permanent=0\n",
                 "2026-05-01T01:00:02Z run-end - failed=1 proposals=0 sessions=1 status=failed\n"]
        for number in range(1, 21):
            lines.append("2026-06-%02dT01:00:00Z run-start - reason=due\n" % number)
            lines.append("2026-06-%02dT01:00:09Z run-end - failed=0 proposals=0 sessions=0 status=ok\n" % number)
        self.write(os.path.join(self.learn, "run.log"), "".join(lines))
        os.remove(os.path.join(self.learn, "run.log.1"))

        # When
        result = self.measures()

        # Then
        self.assertEqual(20, len(result["reviewer_runs"]))
        self.assertEqual("2026-06-20T01:00:00Z", result["reviewer_runs"][0]["started"])
        self.assertEqual("2026-06-01T01:00:00Z", result["reviewer_runs"][-1]["started"])
        self.assertEqual(0, result["reviewer_repeat_failures"])

    def test_stop_lines_end_the_open_run_with_their_status(self):
        # Given
        self.write(os.path.join(self.learn, "run.log"),
                   "2026-06-05T01:00:00Z run-start - reason=due\n"
                   "2026-06-05T01:00:05Z session-failed abcd1234 count=1 permanent=0\n"
                   "2026-06-05T01:00:30Z run-failed - reason=spend failures=1\n"
                   "2026-06-06T01:00:00Z run-start - reason=due\n"
                   "2026-06-06T01:00:20Z auth-failed abcd1234\n"
                   "2026-06-07T01:00:00Z run-start - reason=due\n"
                   "2026-06-07T01:00:40Z run-interrupted -\n")
        os.remove(os.path.join(self.learn, "run.log.1"))

        # When
        runs = self.measures()["reviewer_runs"]

        # Then
        self.assertEqual({"started": "2026-06-07T01:00:00Z", "duration_s": 40, "sessions": 0, "proposals": 0,
                          "failed": 0, "status": "interrupted"}, runs[0])
        self.assertEqual({"started": "2026-06-06T01:00:00Z", "duration_s": 20, "sessions": 0, "proposals": 0,
                          "failed": 0, "status": "auth-failed"}, runs[1])
        self.assertEqual({"started": "2026-06-05T01:00:00Z", "duration_s": 30, "sessions": 0, "proposals": 0,
                          "failed": 1, "status": "failed"}, runs[2])

    def test_newest_auth_failed_run_is_not_running(self):
        # Given
        self.write(os.path.join(self.learn, "run.log"),
                   "2026-06-06T01:00:00Z run-start - reason=due\n"
                   "2026-06-06T01:00:20Z auth-failed abcd1234\n")
        os.remove(os.path.join(self.learn, "run.log.1"))

        # When
        runs = self.measures()["reviewer_runs"]

        # Then
        self.assertEqual(["auth-failed"], [run["status"] for run in runs])

    def test_a_non_ascii_digit_in_a_field_does_not_drop_the_other_runs(self):
        # Given
        self.write(os.path.join(self.learn, "run.log"),
                   "2026-06-05T01:00:00Z run-start - reason=due\n"
                   "2026-06-05T01:00:05Z session-failed abcd1234 count=\u00b2 permanent=0\n"
                   "2026-06-05T01:01:00Z run-end - failed=\u00b2 proposals=1 sessions=2 status=ok\n")
        os.remove(os.path.join(self.learn, "run.log.1"))

        # When
        result = self.measures()

        # Then
        self.assertEqual({"started": "2026-06-05T01:00:00Z", "duration_s": 60, "sessions": 2, "proposals": 1,
                          "failed": 0, "status": "ok"}, result["reviewer_runs"][0])
        self.assertEqual(0, result["reviewer_repeat_failures"])

    def test_no_logs_gives_neutral_values(self):
        # Given
        os.remove(os.path.join(self.learn, "run.log"))
        os.remove(os.path.join(self.learn, "run.log.1"))

        # When
        result = self.measures()

        # Then
        self.assertEqual([], result["reviewer_runs"])
        self.assertEqual(0, result["reviewer_repeat_failures"])


class SoftFailureAndPrivacyTest(Base):
    def test_a_failing_measure_gives_its_neutral_form(self):
        # Given
        ctx = self.ctx()
        ctx.rows = None

        # When
        result = measures.collect_measures(ctx)

        # Then
        self.assertEqual([0] * 30, result["usage30"]["pushes_per_day"])
        self.assertEqual(30, result["usage30"]["days"])
        self.assertEqual({"available": False}, result["kb"])
        self.assertEqual([], result["reviewer_runs"])
        self.assertEqual(0, result["reviewer_repeat_failures"])

    def test_collect_measures_holds_no_slug_query_path_project_or_session(self):
        # Given
        beta = day(10) + "-beta"
        self.events(
            event(at(0, 10, 0), "push", "session", SESSION_A, 10, "alpha,%s:p" % beta),
            event(at(0, 10, 10), "search", "fts", SESSION_A, detail=QUERY),
            event(at(0, 10, 20), "open", "exact", SESSION_A, slugs="alpha"),
        )
        self.index(index_row(day(1), "active", "alpha", "feedback", "rules/alpha.md"),
                   index_row("", "active", "beta", "project", "projects/zzpath/%s.md" % beta, "private"))
        self.write(os.path.join(self.learn, "run.log"),
                   "2026-06-03T01:00:00Z run-start - reason=due\n"
                   "2026-06-03T01:00:05Z session-failed abcd1234 count=2 permanent=0\n"
                   "2026-06-03T01:01:30Z run-end - failed=1 proposals=0 sessions=1 status=ok\n")

        # When
        text = json.dumps(self.measures())

        # Then
        for secret in ("alpha", beta, QUERY, SESSION_A, "zz-project", "zzpath", "abcd1234", "rules/"):
            self.assertNotIn(secret, text)


class InsightsTest(Base):
    def setUp(self):
        super().setUp()
        beta = day(10) + "-beta"
        self.beta = beta
        self.index(
            index_row(day(1), "active", "alpha", "feedback", "rules/alpha.md"),
            index_row("", "active", "beta", "project", "projects/x/%s.md" % beta, "private"),
            index_row(day(20), "active", "delta", "reference", "rules/delta.md"),
            index_row(day(100), "active", "eps", "project", "projects/x/eps.md"),
            index_row(day(0), "stale", "zeta", "feedback", "rules/zeta.md"),
            index_row("", "active", "eta", "feedback", "rules/eta.md", "private"),
        )
        self.events(
            event(at(0, 10, 0), "push", "session", SESSION_A, 10, "alpha"),
            event(at(60, 9, 0), "push", "session", SESSION_B, 10, "eps"),
            event(at(0, 10, 10), "search", "fts", SESSION_A, detail=QUERY),
            event(at(1, 10, 10), "search", "fts", SESSION_A, detail=QUERY),
            event(at(1, 11, 0), "search", "fts", SESSION_A, detail="a\x07b\x1bc"),
            event(at(2, 11, 0), "search", "fts", "-", detail="zzz"),
            event(at(2, 11, 5), "search", "fts", "-", detail="zzz"),
            event(at(2, 11, 6), "search", "fts", "-", detail="mmm"),
            event(at(2, 11, 7), "search", "fts", "-", detail="x" * 120),
            event(at(1, 11, 8), "search", "fts", SESSION_A, detail="reviewer-only", actor="reviewer"),
            event(at(40, 11, 0), "search", "fts", SESSION_A, detail="too-old"),
            event(at(0, 10, 20), "open", "exact", SESSION_A, slugs="alpha"),
            event(at(1, 10, 20), "open", "exact", SESSION_A, slugs="alpha,%s:p" % beta),
            event(at(1, 10, 21), "open", "exact", SESSION_B, slugs="alpha"),
        )

    def test_top_queries_sort_by_count_then_query_and_strip_control_chars(self):
        # Given
        # events written in setUp
        # When
        insights = measures.collect_insights(self.environ, NOW)

        # Then
        queries = [(item["query"], item["n"]) for item in insights["top_queries"]]
        self.assertEqual([(QUERY, 2), ("zzz", 2), ("abc", 1), ("mmm", 1), ("x" * 120, 1)], queries)

    def test_top_reads_carry_the_private_flag(self):
        # Given
        # events written in setUp
        # When
        insights = measures.collect_insights(self.environ, NOW)

        # Then
        self.assertEqual([{"slug": "alpha", "private": False, "n": 3},
                          {"slug": self.beta, "private": True, "n": 1}], insights["top_reads"])

    def test_same_slug_in_both_stores_is_matched_by_visibility(self):
        # Given
        self.index(index_row(day(1), "active", "twin", "feedback", "rules/twin.md"),
                   index_row(day(1), "active", "twin", "feedback", "rules/twin.md", "private"))
        self.events(event(at(1, 10, 0), "open", "exact", SESSION_A, slugs="twin:p"))

        # When
        insights = measures.collect_insights(self.environ, NOW)

        # Then
        self.assertEqual([{"slug": "twin", "private": True, "n": 1}], insights["top_reads"])
        self.assertEqual([{"slug": "twin", "private": False}], insights["never_surfaced_90d"])

    def test_header_fields(self):
        # Given
        # events written in setUp
        # When
        insights = measures.collect_insights(self.environ, NOW)

        # Then
        self.assertEqual(1, insights["version"])
        self.assertEqual(30, insights["days"])
        self.assertEqual("2026-06-15T12:00:00Z", insights["generated"])

    def test_never_surfaced_is_sorted_and_flags_private(self):
        # Given
        # events and index written in setUp
        # When
        insights = measures.collect_insights(self.environ, NOW)

        # Then
        self.assertEqual([{"slug": "delta", "private": False}, {"slug": "eta", "private": True}], insights["never_surfaced_90d"])

    def test_top_lists_are_capped_at_20_and_never_surfaced_at_500(self):
        # Given
        rows = [event(at(1, 1, i % 60), "search", "fts", SESSION_A, detail="q%02d" % i) for i in range(25)]
        rows += [event(at(1, 2, i % 60), "open", "exact", SESSION_A, slugs="r%02d" % i) for i in range(25)]
        self.events(*rows)
        self.index(*[index_row(day(1), "active", "e%03d" % i, "feedback", "rules/e%03d.md" % i) for i in range(520)])

        # When
        insights = measures.collect_insights(self.environ, NOW)

        # Then
        self.assertEqual(20, len(insights["top_queries"]))
        self.assertEqual(20, len(insights["top_reads"]))
        self.assertEqual(500, len(insights["never_surfaced_90d"]))
        self.assertEqual("e000", insights["never_surfaced_90d"][0]["slug"])

    def test_missing_files_give_empty_lists(self):
        # Given
        os.remove(self.log)
        os.remove(os.path.join(self.root, "kb", "index.tsv"))

        # When
        insights = measures.collect_insights(self.environ, NOW)

        # Then
        self.assertEqual([], insights["top_queries"])
        self.assertEqual([], insights["top_reads"])
        self.assertEqual([], insights["never_surfaced_90d"])


if __name__ == "__main__":
    unittest.main()
