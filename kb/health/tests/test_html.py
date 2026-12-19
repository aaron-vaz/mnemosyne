"""Tests for kb/health/html.py. Only the kb dir goes on sys.path; the real monitor dir is never touched."""
import os
import re
import stat
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))
from health import cli, health, html  # noqa: E402
from health.tests import test_cli, test_health  # noqa: E402

EVIL = '<script>alert(1)</script>"onload=alert(1) javascript:x http://x HTTPS://y //z\x00\x07\x1b[2J'


def hostile():
    card = {"id": EVIL, "title": EVIL, "level": EVIL, "reasons": [EVIL, "card-error", 5, None, {"a": 1}],
            "figures": {EVIL: EVIL, "n": 3}}
    return {"version": 1, "generated": EVIL, "level": EVIL, "cards": [card],
            "usage": {"days": EVIL, "searches": EVIL, "searches_by_kind": {EVIL: EVIL}},
            "pushes": {"days": EVIL, "session": EVIL, "repush": EVIL, EVIL: EVIL}, EVIL: EVIL}


class UrlAsserts:
    def assertNoUrl(self, text):
        self.assertNotIn("http://", text.lower())
        self.assertNotIn("https://", text.lower())
        self.assertNotIn("url=", text.lower())
        self.assertNotRegex(text, r"(?i)\b(src|href)\s*=")

    def assertRefreshOnce(self, text):
        self.assertEqual(1, text.count("http-equiv"))
        self.assertEqual(['<meta http-equiv="refresh" content="300">'], re.findall(r"<meta[^>]*>", text.replace('<meta charset="utf-8">', "")))
        self.assertEqual(300, html.REFRESH_SECONDS)


class RenderTests(UrlAsserts, unittest.TestCase):
    def assertSafe(self, text):
        self.assertNotIn("<script", text.lower())
        self.assertNoUrl(text)
        self.assertRefreshOnce(text)
        self.assertNotIn("http", text.replace('http-equiv="refresh"', "").lower())
        self.assertNotRegex(text, r"(?i)\son[a-z]+\s*=")
        self.assertNotRegex(text, r"(?i)<(link|img|iframe)")

    def test_normal_snapshot(self):
        # Given
        snap = test_cli.snapshot("warn", [test_cli.card("hooks", "ok"), test_cli.card("recording", "warn", ["log-stale"])])
        snap["cards"][1]["figures"] = {"rows_7d": 4}
        snap["pushes"]["repush"] = 9
        # When
        text = html.render(snap)
        # Then
        self.assertTrue(text.startswith("<!DOCTYPE html>"))
        self.assertIn("Mnemosyne", text)
        self.assertIn(health.TITLES["recording"], text)
        self.assertIn(health.REASON_TEXT["log-stale"], text)
        self.assertIn('class="badge warn"', text)
        self.assertLess(text.index(health.TITLES["hooks"]), text.index(health.TITLES["recording"]))
        self.assertIn("Reinjections after compaction", text)
        self.assertSafe(text)

    def test_reinjections_are_not_in_the_session_table(self):
        # Given
        snap = test_cli.snapshot("ok")
        snap["pushes"]["repush"] = 77
        # When
        text = html.render(snap)
        # Then
        sessions = text.split("<h3>Pushes", 1)[1].split("</table>", 1)[0]
        self.assertNotIn("77", sessions)
        self.assertIn("77", text)

    def test_unknown_reason_shows_escaped_code(self):
        # Given
        snap = test_cli.snapshot("bad", [test_cli.card("hooks", "bad", ["made-up<b>"])])
        # When
        text = html.render(snap)
        # Then
        self.assertIn("made-up&lt;b&gt;", text)

    def test_hostile_snapshot(self):
        # When
        text = html.render(hostile())
        # Then
        self.assertSafe(text)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", text)
        self.assertIn("&quot;onload=", text)
        self.assertIn(health.REASON_TEXT["card-error"], text)
        self.assertNotRegex(text, "[\x00-\x08\x0b-\x1f\x7f]")
        classes = set(re.findall(r'class="([^"]*)"', text))
        for value in classes:
            for name in value.split():
                self.assertIn(name, {"badge", "neutral", "ok", "warn", "bad", "unknown", "muted"})
        self.assertIn('class="badge unknown"', text)

    def test_level_whitelist(self):
        for level, expected in (("neutral", "neutral"), ("ok", "ok"), ("warn", "warn"), ("bad", "bad"),
                                ("OK", "unknown"), ("ok bad", "unknown"), (None, "unknown"), (["ok"], "unknown")):
            self.assertIn('class="badge %s"' % expected, html.render({"level": level}), level)

    def test_garbage_does_not_raise(self):
        for snap in (None, {}, [], "text", 5, {"cards": None}, {"cards": "abc"}, {"cards": [None, 1, "x", [], {}]},
                     {"cards": [{"reasons": "abc", "figures": [1, 2], "title": None, "level": 3}]},
                     {"usage": [], "pushes": None}, {"usage": {"searches_by_kind": []}, "pushes": {"days": None}},
                     {"cards": [{"reasons": [[], {}], "figures": {"a": {"b": [1]}}}]}):
            text = html.render(snap)
            self.assertIn("Mnemosyne", text)
            self.assertSafe(text)

    def test_self_contained(self):
        # When
        text = html.render(test_cli.snapshot("ok"))
        # Then
        self.assertEqual(1, text.count("<style>"))
        self.assertNotIn("@import", text)
        self.assertNotIn("url(", text)
        self.assertNotIn("//", text)


def full_snapshot():
    snap = test_cli.snapshot("warn", [test_cli.card("hooks", "ok"), test_cli.card("kb-store", "warn", ["audit-warnings"])])
    snap["cards"][1]["figures"] = {"stale_marked": 4, "unfiled": 2}
    snap["reason_text"] = {"audit-warnings": "Custom sentence for audit."}
    snap["usage30"] = {"days": 30, "pushes_per_day": list(range(30)), "searches_per_day": [1] * 30,
                       "push_latency_ms": {"median": 120, "p95": 900, "n": 40, "budget": 3000},
                       "push_usefulness": {"pushed": 10, "opened_30min": 4, "ratio": 0.4},
                       "search_compliance": {"sessions_pushed": 5, "searched_30min": 3, "ratio": 0.6},
                       "searches_per_session": 2.5}
    snap["kb"] = {"available": True, "total": 50, "active": 45, "by_type": {"feedback": 20, "project": 25},
                  "added_per_week": list(range(12)), "added_unknown_date": 3, "never_surfaced_30d": 7, "never_surfaced_90d": 5}
    snap["reviewer_runs"] = [{"started": "2026-01-01T00:00:00Z", "duration_s": 61, "sessions": 3, "proposals": 2,
                              "failed": 1, "status": "ok"}]
    snap["reviewer_repeat_failures"] = 2
    return snap


def full_insights():
    return {"version": 1, "generated": "2026-01-01T00:00:00Z", "days": 30,
            "top_queries": [{"query": "deploy", "n": 9}], "top_reads": [{"slug": "open-entry", "private": True, "n": 4}],
            "never_surfaced_90d": [{"slug": "old-entry", "private": False}, {"slug": "secret-entry", "private": True}]}


class SectionTests(UrlAsserts, unittest.TestCase):
    def assertSafe(self, text):
        self.assertNotIn("<script", text.lower())
        self.assertNoUrl(text)
        self.assertNotIn("http", text.replace('http-equiv="refresh"', "").lower())

    def test_section_order_and_content(self):
        # When
        text = html.render(full_snapshot(), full_insights())
        # Then
        positions = [text.index(h) for h in ("<h2>Health</h2>", "<h2>Usage (30 d)</h2>", "<h2>Knowledge base</h2>", "<h2>Reviewer</h2>")]
        self.assertEqual(sorted(positions), positions)
        self.assertIn("kb/mnemosyne status", text)
        self.assertIn("Custom sentence for audit.", text)
        self.assertIn("Top queries", text)
        self.assertIn("deploy", text)
        self.assertIn("open-entry (private)", text)
        self.assertIn("old-entry", text)
        self.assertNotIn("old-entry (private)", text)
        self.assertIn("secret-entry (private)", text)
        self.assertIn("Stale entries marked", text)
        self.assertIn("Sessions that failed more than once: 2", text)
        self.assertIn("Push usefulness", text)
        self.assertIn("40%", text)
        self.assertIn("Pushes (", text)
        self.assertSafe(text)

    def test_per_day_bars_count(self):
        # When
        text = html.render(full_snapshot(), full_insights())
        usage = text.split('<section id="usage">', 1)[1].split("</section>", 1)[0]
        # Then
        self.assertEqual(60, usage.count('class="bar"'))
        self.assertEqual(12, text.split('<section id="kb">', 1)[1].count('class="bar"'))

    def test_reason_text_falls_back_to_health_text(self):
        # Given
        snap = test_cli.snapshot("warn", [test_cli.card("recording", "warn", ["log-stale"])])
        # When
        text = html.render(snap)
        # Then
        self.assertIn(health.REASON_TEXT["log-stale"], text)

    def test_hostile_insights_are_escaped(self):
        # Given
        insights = full_insights()
        insights["top_queries"] = [{"query": EVIL, "n": 1}, {"query": 5, "n": 1}, "x", None]
        insights["top_reads"] = [{"slug": '<script>"&', "private": True, "n": EVIL}]
        insights["never_surfaced_90d"] = [{"slug": EVIL, "private": "yes"}, 7]
        # When
        text = html.render(full_snapshot(), insights)
        # Then
        self.assertSafe(text)
        self.assertIn("&lt;script&gt;&quot;&amp; (private)", text)
        self.assertNotRegex(text, "[\x00-\x08\x0b-\x1f\x7f]")

    def test_insights_missing(self):
        for insights in (None, {}, [], "x", {"version": 2, "top_queries": []}, {"version": 1, "top_queries": "x"}):
            # When
            text = html.render(full_snapshot(), insights)
            # Then
            self.assertGreaterEqual(text.count("not available yet"), 3, insights)
            self.assertIn("Stale entries marked", text)
            self.assertIn("Push usefulness", text)
            self.assertSafe(text)

    def test_old_snapshot_without_new_keys(self):
        # Given
        snap = test_cli.snapshot("ok")
        # When
        text = html.render(snap, full_insights())
        # Then
        for heading in ("Usage (30 d)", "Knowledge base", "Reviewer"):
            self.assertIn("<h2>%s</h2>" % heading, text)
        self.assertGreaterEqual(text.count("not available yet"), 3)
        self.assertSafe(text)

    def test_hostile_new_keys_do_not_raise(self):
        # Given
        junk = [None, 5, "x", [], {}, [None, "a", {}], {"a": [1]}, True, float("nan")]
        for value in junk:
            snap = full_snapshot()
            for key in ("usage30", "kb", "reviewer_runs", "reviewer_repeat_failures", "reason_text"):
                snap[key] = value
            # When
            text = html.render(snap, {"version": 1, "top_queries": value, "top_reads": value, "never_surfaced_90d": value})
            # Then
            self.assertIn("<h2>Reviewer</h2>", text)
            self.assertSafe(text)
        snap = full_snapshot()
        snap["usage30"]["pushes_per_day"] = [EVIL, None, -3, float("inf"), 2]
        snap["kb"]["by_type"] = {EVIL: EVIL, "ok": 3}
        snap["reviewer_runs"] = [{"started": EVIL, "status": EVIL, "sessions": EVIL}, None, "x"]
        self.assertSafe(html.render(snap, full_insights()))


class ReportEndToEnd(UrlAsserts, test_cli.CliBase):
    def test_report_writes_real_html_private(self):
        # Given
        self.say("status.txt", test_health.STATUS_OK.format(last=test_health.iso(-3600), result="ok"))
        old = os.umask(0o022)
        self.addCleanup(os.umask, old)
        report = os.path.join(self.monitor, "report.html")
        # When
        code, out, _ = self.run_cli("report")
        # Then
        self.assertEqual((0, report + "\n"), (code, out))
        self.assertEqual(0o600, stat.S_IMODE(os.stat(report).st_mode))
        with open(report) as handle:
            text = handle.read()
        self.assertIn("Mnemosyne", text)
        self.assertIn(health.TITLES["hooks"], text)
        self.assertNotIn("<script", text.lower())
        self.assertNoUrl(text)
        self.assertRefreshOnce(text)


if __name__ == "__main__":
    unittest.main()
