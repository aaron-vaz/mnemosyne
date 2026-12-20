"""Tests for kb/health/html.py. Only the kb dir goes on sys.path; the real monitor dir is never touched."""
import os
import re
import stat
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "learn"))
from health import cli, health, html  # noqa: E402
import review_queue  # noqa: E402
from health.tests import test_cli, test_health  # noqa: E402

EVIL = '<script>alert(1)</script>"onload=alert(1) javascript:x http://x HTTPS://y //z\x00\x07\x1b[2J'


ALLOWED_CLASSES = {"badge", "neutral", "ok", "warn", "bad", "unknown", "muted", "card", "edge", "row", "grow", "grid", "tile", "healthy", "dot",
                   "k", "v", "gauge", "chips", "chip", "strip", "seg", "bars", "bar", "axis", "stack", "legend", "tag", "hbar", "timeline",
                   "blk", "diff", "add", "del", "hdr", "proposal", "icon", "title", "t0", "t1", "t2", "t3", "t4", "t5"}


def hostile():
    card = {"id": EVIL, "title": EVIL, "level": EVIL, "reasons": [EVIL, "card-error", 5, None, {"a": 1}],
            "figures": {EVIL: EVIL, "n": 3}}
    return {"version": 1, "generated": EVIL, "level": EVIL, "cards": [card],
            "usage": {"days": EVIL, "searches": EVIL, "searches_by_kind": {EVIL: EVIL}},
            "pushes": {"days": EVIL, "session": EVIL, "repush": EVIL, EVIL: EVIL}, EVIL: EVIL}


ASSET = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))), "docs", "assets", "mnemosyne.svg")
NAMESPACE = "http://www.w3.org/2000/svg"


def without_icon(text):
    """The text with the one allowed URL-like place removed: the favicon link and the inline icon, each exactly once."""
    link, inline = html.icon_link(), html.icon_inline()
    if not link or not inline:
        return text
    assert text.count(link) == 1, "favicon link not found exactly once"
    assert text.count(inline) == 1, "inline icon not found exactly once"
    return text.replace(link, "").replace(inline, "")


class UrlAsserts:
    def assertNoUrl(self, text):
        text = without_icon(text)
        self.assertNotIn("http://", text.lower())
        self.assertNotIn("https://", text.lower())
        self.assertNotIn("url=", text.lower())
        self.assertNotRegex(text, r"(?i)\b(src|href)\s*=")

    def assertRefreshOnce(self, text):
        text = without_icon(text)
        self.assertEqual(1, text.count("http-equiv"))
        self.assertEqual(['<meta http-equiv="refresh" content="300">'], re.findall(r"<meta[^>]*>", text.replace('<meta charset="utf-8">', "")))
        self.assertEqual(300, html.REFRESH_SECONDS)


class RenderTests(UrlAsserts, unittest.TestCase):
    def assertSafe(self, text):
        self.assertNoUrl(text)
        self.assertRefreshOnce(text)
        text = without_icon(text)
        self.assertNotIn("<script", text.lower())
        self.assertNotIn("http", text.replace('http-equiv="refresh"', "").lower())
        self.assertNotRegex(text, r"(?i)\son[a-z]+\s*=")
        self.assertNotRegex(text, r"(?i)<(link|img|iframe|button|form|input|svg)")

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
        self.assertLess(text.index('<h3 class="grow">%s' % health.TITLES["recording"]), text.index('</span>%s' % health.TITLES["hooks"]))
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
                self.assertIn(name, ALLOWED_CLASSES)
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
        text = without_icon(html.render(test_cli.snapshot("ok")))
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
    snap["kb"]["log_coverage_days"] = 120
    return snap


def full_insights():
    return {"version": 1, "generated": "2026-01-01T00:00:00Z", "days": 30,
            "top_queries": [{"query": "deploy", "n": 9}], "top_reads": [{"slug": "open-entry", "private": True, "n": 4}],
            "never_surfaced_90d": [{"slug": "old-entry", "private": False}, {"slug": "secret-entry", "private": True}]}


class SectionTests(UrlAsserts, unittest.TestCase):
    def assertSafe(self, text):
        self.assertNoUrl(text)
        text = without_icon(text)
        self.assertNotIn("<script", text.lower())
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
        self.assertIn('open-entry <span class="tag">private</span>', text)
        self.assertIn("old-entry</li>", text)
        self.assertIn('secret-entry <span class="tag">private</span>', text)
        self.assertIn("Stale entries marked", text)
        self.assertIn("Sessions that failed more than once: 2", text)
        self.assertIn("Push usefulness", text)
        self.assertIn("Fix: <code>kb/audit-kb.sh</code>", text)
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
        self.assertIn('&lt;script&gt;&quot;&amp; <span class="tag">private</span>', text)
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


def queue_item(**over):
    item = {"id": "m1a2b3c4-1", "source": "monitor", "kind": "shorten", "store": "private", "targets": [{"slug": "a-rule", "private": True}],
            "title": "a-rule", "reason": "long-description", "reason_text": "The description is long.", "numbers": {"description_chars": 400},
            "verdict": None, "flags": [], "note": "", "change": {"fields": [], "diff": [], "diff_truncated": False}, "evidence": []}
    item.update(over)
    return item


def sample_queue():
    session = queue_item(id="s1a2b3c4-1", source="session", kind="new", store="public", title="Pin the base", reason_text="A new rule.",
                         change={"fields": [{"name": "description", "before": "", "after": "Pin it"}], "diff": [], "diff_truncated": False},
                         evidence=[{"turn": 3, "quote": "never float it"}], flags=["needs_terminal", "leak", "mark_stale"], note="check me")
    shorten = queue_item(change={"fields": [], "diff": ["--- a/x.md", "+++ b/x.md", "@@ -1 +1 @@", "-old line", "+new line", " same"], "diff_truncated": False})
    prune = queue_item(id="m1a2b3c4-2", kind="prune", title="old-entry", flags=["needs_terminal"],
                       change={"fields": [], "diff": ["+salvage line", "rename rules/old.md -> archive/rules/old.md"], "diff_truncated": False})
    return {"version": 1, "generated": "2026-01-01T00:00:00Z", "waiting": 3, "filtered": 2, "invalid": 0, "truncated": False,
            "coverage_days": 12, "upkeep_ready_on": "2026-02-01", "marks_watcher": False, "items": [session, shorten, prune]}


class ProposalTests(UrlAsserts, unittest.TestCase):
    assertSafe = RenderTests.assertSafe

    def test_section_follows_reviewer_and_mirrors_the_pane(self):
        # Given
        snap = test_cli.snapshot("ok")
        # When
        text = html.render(snap, None, sample_queue())
        # Then
        self.assertLess(text.index('id="reviewer"'), text.index('id="proposals"'))
        self.assertIn("3 waiting &middot; 1 from sessions &middot; 2 upkeep &middot; 2 dropped by the judge", text)
        self.assertIn("Upkeep starts when the events log covers 30 days (about 2026-02-01)", text)
        self.assertIn("Pin the base", text)
        self.assertIn("needs terminal, leak?, marked, but changed since", text)
        self.assertIn("kb-learn review accept -- m1a2b3c4-1", text)
        self.assertIn("kb-learn review reject -- s1a2b3c4-1", text)
        self.assertIn("turn 3: never float it", text)
        self.assertIn('<span class="add">+new line</span>', text)
        self.assertIn('<span class="del">-old line</span>', text)
        self.assertIn('<span class="hdr">@@ -1 +1 @@</span>', text)
        self.assertIn('<span class="add">+salvage line</span>', text)
        self.assertIn("rename rules/old.md -&gt; archive/rules/old.md", text)
        self.assertIn("description_chars", text)
        for tag in ("<button", "<form", "<input", "<a ", "<script"):
            self.assertNotIn(tag, text.lower())
        self.assertSafe(text)

    def test_no_coverage_line_at_thirty_days(self):
        # Given
        queue = sample_queue()
        queue["coverage_days"] = 30
        # When
        text = html.render(test_cli.snapshot("ok"), None, queue)
        # Then
        self.assertNotIn("Upkeep starts", text)

    def test_hostile_item_is_escaped_everywhere(self):
        # Given
        item = queue_item(title=EVIL, reason_text=EVIL, note=EVIL, store=EVIL, kind=EVIL, source=EVIL, flags=[EVIL, "leak"],
                          numbers={EVIL: 1, "n": EVIL},
                          change={"fields": [{"name": EVIL, "before": EVIL, "after": EVIL}], "diff": [EVIL, "+" + EVIL, "-" + EVIL], "diff_truncated": False},
                          evidence=[{"turn": EVIL, "quote": EVIL}])
        queue = {"version": 1, "waiting": EVIL, "filtered": EVIL, "coverage_days": 1, "upkeep_ready_on": EVIL, "items": [item]}
        # When
        text = html.render(test_cli.snapshot("ok"), None, queue)
        # Then
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", text)
        self.assertSafe(text)

    def test_hostile_id_gets_no_command(self):
        # Given
        queue = {"version": 1, "items": [queue_item(id=EVIL)]}
        # When
        text = html.render(test_cli.snapshot("ok"), None, queue)
        # Then
        self.assertNotIn("kb-learn review", text)
        self.assertSafe(text)

    def test_missing_or_bad_queue_is_not_available(self):
        # Given
        bad = [None, [], "x", 5, {}, {"version": 2, "items": []}, {"version": 1, "items": "x"}, {"version": 1}]
        for queue in bad:
            # When
            text = html.render(test_cli.snapshot("ok"), None, queue)
            # Then
            self.assertIn("Proposals: not available yet", text)
            self.assertSafe(text)

    def test_bad_items_are_skipped_and_never_raise(self):
        # Given
        junk = [None, 5, "x", [], {}, {"change": 5, "numbers": 5, "flags": 5, "evidence": 5}, {"change": {"fields": [5, None], "diff": [5, None]}, "evidence": [5, {"quote": 5}]}]
        queue = {"version": 1, "items": junk + [queue_item()]}
        # When
        text = html.render(test_cli.snapshot("ok"), None, queue)
        # Then
        self.assertIn("kb-learn review accept -- m1a2b3c4-1", text)
        self.assertSafe(text)


class IconTests(unittest.TestCase):
    def test_inline_icon_equals_the_asset(self):
        # Given
        with open(ASSET, encoding="utf-8") as handle:
            asset = handle.read().strip()
        # When
        text = html.render(test_cli.snapshot("ok"))
        # Then
        self.assertTrue(asset.startswith("<svg"))
        self.assertEqual('<span class="icon">%s</span>' % asset, html.icon_inline())
        self.assertIn(html.icon_inline(), text)
        self.assertEqual(1, text.count(asset))
        self.assertIn('<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,', text)
        self.assertEqual(1, text.count(NAMESPACE))

    def test_data_uri_decodes_to_the_asset(self):
        # Given
        from urllib.parse import unquote
        with open(ASSET, encoding="utf-8") as handle:
            asset = handle.read().strip()
        link = html.icon_link()
        # When
        encoded = re.search(r'href="data:image/svg\+xml,([^"]*)"', link).group(1)
        # Then
        self.assertEqual(asset, unquote(encoded))
        self.assertNotIn("<", encoded)

    def test_a_second_url_is_refused(self):
        # Given
        text = html.render(test_cli.snapshot("ok"))
        case = RenderTests("test_normal_snapshot")
        case.assertSafe(text)
        for extra in ("<p>http://example.invalid</p>", '<a href="x">y</a>', '<img src="x">', '<link rel="stylesheet" href="x">',
                      "<p>" + NAMESPACE + "</p>"):
            polluted = text.replace("</body>", extra + "</body>")
            # When
            with self.assertRaises(AssertionError, msg=extra):
                case.assertSafe(polluted)

    def test_missing_asset_gives_no_icon_and_does_not_raise(self):
        # Given
        with tempfile.TemporaryDirectory() as tmp:
            for content in (None, "not svg", "<svg>" + "<script>x</script></svg>", "<svg xmlns=\"%s\"><a href=\"%s\"/></svg>" % (NAMESPACE, NAMESPACE)):
                path = os.path.join(tmp, "icon.svg")
                if content is not None:
                    with open(path, "w", encoding="utf-8") as handle:
                        handle.write(content)
                with mock.patch.object(html, "ICON_PATH", path), mock.patch.object(html, "_icon_cache", []):
                    # When
                    text = html.render(test_cli.snapshot("ok"))
                    # Then
                    self.assertEqual("", html.icon_link())
                    self.assertNotIn("<svg", text)
                    self.assertNotIn('rel="icon"', text)
                    self.assertIn("Mnemosyne", text)


class ReportFixesTests(unittest.TestCase):
    def test_sync_reason_codes_have_a_fix(self):
        # Given
        codes = {"sync-install-needed": "up", "sync-diverged": "kb/mnemosyne sync --dry-run", "sync-failing": "kb/mnemosyne sync --force --json",
                 "sync-never": "kb/mnemosyne sync --force", "sync-stuck": "kb/mnemosyne sync --dry-run", "in-progress": "kb/mnemosyne sync --dry-run"}
        # When
        found = {code: html.FIX.get(code) for code in codes}
        # Then
        self.assertEqual(codes, found)

    def test_last_run_tile_is_the_newest_run(self):
        # Given
        snap = full_snapshot()
        snap["reviewer_runs"] = [{"started": "2026-12-19T10:00:00Z", "status": "failed"}, {"started": "2026-12-01T10:00:00Z", "status": "ok"}]
        # When
        text = html.render(snap)
        # Then
        self.assertIn('<div class="k">Last run</div><div class="v">2026-12-19T10:00:00Z</div><div class="muted">failed</div>', text)
        self.assertIn("Last 20 runs (newest first)", text)

    def test_huge_numbers_never_raise(self):
        # Given
        snap = full_snapshot()
        snap["usage"].update({"search_hits": 1e308, "search_empty": 1e308, "opens": 5})
        snap["usage30"]["push_usefulness"]["ratio"] = 1e308
        snap["usage30"]["pushes_per_day"] = [1e308, 10 ** 400, 1]
        snap["kb"]["active"] = 10 ** 400
        snap["kb"]["total"] = 10 ** 400
        snap["kb"]["by_type"] = {"a": 10 ** 400, "b": 1e308, "c": 1}
        # When
        text = html.render(snap, full_insights())
        # Then
        self.assertIn("<html", text)
        self.assertEqual([], [w for w in re.findall(r"width:(-?\d+)%", text) if not 0 <= int(w) <= 100])

    def test_negative_counts_give_a_zero_width(self):
        # Given
        snap = full_snapshot()
        snap["kb"]["by_type"] = {"a": -5, "b": 10}
        # When
        text = html.render(snap)
        # Then
        self.assertEqual([], [w for w in re.findall(r"width:(-?\d+)%", text) if not 0 <= int(w) <= 100])
        self.assertIn('<th>a</th><td>0</td><td><span class="hbar" style="width:0%">', text)

    def test_bidi_zero_width_and_tag_characters_are_stripped(self):
        # Given
        title = "a\u202eb\u200bc\u2060d\u061ce\u180ef\U000e0041g"
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [queue_item(title=title)]})
        # Then
        self.assertIn("abcdefg", text)
        self.assertEqual("abcdefg", html.esc(title))

    def test_a_header_lookalike_inside_a_hunk_is_not_a_header(self):
        # Given
        diff = ["--- a/x.md", "+++ b/x.md", "@@ -1 +1 @@", "----", "+++ evil", " same"]
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [queue_item(change={"fields": [], "diff": diff})]})
        # Then
        self.assertIn('<span class="hdr">--- a/x.md</span>\n<span class="hdr">+++ b/x.md</span>\n<span class="hdr">@@ -1 +1 @@</span>\n'
                      '<span class="del">----</span>\n<span class="add">+++ evil</span>\n same', text)

    def test_a_joined_prune_diff_marks_every_file_header_and_no_content_line(self):
        # Given
        diff = ["--- a/kb/x.md", "+++ b/kb/x.md", "@@ -1,2 +1,3 @@", " keep", "----", "+added", "+++ evil",
                "--- a/kb/y.md", "+++ b/kb/y.md", "@@ -4 +4,2 @@", "-old", "+new", "+++ also",
                "rename kb/z.md -> kb/archive/z.md"]
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [queue_item(change={"fields": [], "diff": diff})]})
        # Then
        self.assertIn('<pre class="diff">'
                      '<span class="hdr">--- a/kb/x.md</span>\n<span class="hdr">+++ b/kb/x.md</span>\n<span class="hdr">@@ -1,2 +1,3 @@</span>\n'
                      ' keep\n<span class="del">----</span>\n<span class="add">+added</span>\n<span class="add">+++ evil</span>\n'
                      '<span class="hdr">--- a/kb/y.md</span>\n<span class="hdr">+++ b/kb/y.md</span>\n<span class="hdr">@@ -4 +4,2 @@</span>\n'
                      '<span class="del">-old</span>\n<span class="add">+new</span>\n<span class="add">+++ also</span>\n'
                      '<span class="hdr">rename kb/z.md -&gt; kb/archive/z.md</span></pre>', text)

    def test_a_malformed_hunk_header_keeps_signed_lines_as_content(self):
        # Given
        diff = ["--- a.md", "+++ b.md", "@@ -x +y @@", "----", "--- b.md", "rename a -> b"]
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [queue_item(change={"fields": [], "diff": diff})]})
        # Then
        self.assertIn('<span class="hdr">@@ -x +y @@</span>\n<span class="del">----</span>\n<span class="del">--- b.md</span>\n<span class="hdr">rename a -&gt; b</span>', text)

    def test_field_before_and_after_keep_their_lines(self):
        # Given
        field = {"name": "description", "before": "l1\nl2\x07", "after": "<b>x</b>\ny"}
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [queue_item(change={"fields": [field], "diff": []})]})
        # Then
        self.assertIn('<pre class="diff">l1\nl2 </pre>', text)
        self.assertIn('<pre class="diff">&lt;b&gt;x&lt;/b&gt;\ny</pre>', text)

    def test_the_queue_version_must_be_the_integer_one(self):
        for version in (True, 1.0, "1"):
            with self.subTest(version=version):
                # Given
                queue = {"version": version, "items": [queue_item()]}
                # When
                text = html.render(test_cli.snapshot("ok"), None, queue)
                # Then
                self.assertIn("Proposals: not available yet", text)

    def test_an_img_tag_in_the_icon_is_refused(self):
        # Given
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "icon.svg")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write('<svg xmlns="%s"><img/><circle r="1"/></svg>' % NAMESPACE)
            # When
            with mock.patch.object(html, "ICON_PATH", path), mock.patch.object(html, "_icon_cache", []):
                link, inline = html.icon_link(), html.icon_inline()
        # Then
        self.assertEqual(("", ""), (link, inline))


class IconGuardAndFixTests(unittest.TestCase):
    def test_unsafe_svg_variants_give_no_icon(self):
        # Given
        variants = ('onload="x()"', 'ONCLICK = "x()"', "<foreignObject/>", "<FOREIGNOBJECT/>", "<style>a{}</style>",
                    "<iframe/>", "<image/>", "<a>JavaScript:x</a>")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "icon.svg")
            for variant in variants:
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write('<svg xmlns="%s" %s></svg>' % (NAMESPACE, variant) if "=" in variant
                                 else '<svg xmlns="%s">%s</svg>' % (NAMESPACE, variant))
                # When
                with mock.patch.object(html, "ICON_PATH", path), mock.patch.object(html, "_icon_cache", []):
                    link, inline = html.icon_link(), html.icon_inline()
                # Then
                self.assertEqual(("", ""), (link, inline), variant)

    def test_every_reason_code_has_a_fix(self):
        # Given
        codes = set(health.REASON_TEXT)
        # When
        missing = codes - set(html.FIX)
        # Then
        self.assertEqual(set(), missing)
        self.assertEqual(set(), set(html.FIX) - codes)


class PaneV2Tests(unittest.TestCase):
    def test_strip_has_one_segment_per_card(self):
        # Given
        cards = [test_cli.card(c, "ok") for c in health.CARD_ORDER]
        cards[2] = test_cli.card("kb-store", "bad", ["audit-failed"])
        # When
        text = html.render(test_cli.snapshot("bad", cards))
        # Then
        self.assertEqual(8, text.count('<span class="seg '))
        self.assertIn('<span class="seg bad" title="KB store">', text)

    def test_attention_card_has_chips_and_fix(self):
        # Given
        card = test_cli.card("index", "warn", ["semantic-not-built"])
        card["figures"] = {"rows": 4}
        # When
        text = html.render(test_cli.snapshot("warn", [card, test_cli.card("hooks", "ok")]))
        # Then
        self.assertIn('class="card edge warn"', text)
        self.assertIn('<span class="chip">rows: 4</span>', text)
        self.assertIn("Fix: <code>kb/setup-semantic.sh</code>", text)
        self.assertIn("<h3>Needs attention</h3>", text)
        self.assertIn("<h3>Healthy</h3>", text)

    def test_every_reason_code_has_a_known_fix_or_the_default(self):
        # Given
        for code in health.REASON_TEXT:
            # When
            text = html.render(test_cli.snapshot("warn", [test_cli.card("hooks", "warn", [code])]))
            # Then
            self.assertIn("Fix: <code>%s</code>" % html.esc(html.FIX.get(code, html.DEFAULT_FIX)), text)
        for code in ("made-up", 5, None):
            text = html.render(test_cli.snapshot("warn", [test_cli.card("hooks", "warn", [code])]))
            self.assertIn("Fix: <code>kb/mnemosyne status</code>", text)

    def test_reach_is_na_until_the_log_covers_the_window(self):
        # Given
        for coverage, thirty, ninety in ((10, False, False), (30, True, False), (89, True, False), (90, True, True), (None, False, False)):
            snap = full_snapshot()
            snap["kb"]["log_coverage_days"] = coverage
            # When
            text = html.render(snap, full_insights())
            kb = text.split('<section id="kb">', 1)[1].split("</section>", 1)[0]
            # Then
            self.assertEqual(thirty, "<td>7</td>" in kb, coverage)
            self.assertEqual(ninety, "<td>5</td>" in kb, coverage)
            self.assertEqual(ninety, "old-entry" in kb, coverage)
            self.assertEqual(not ninety, "so reach shows n/a" in kb, coverage)
            self.assertEqual(not (thirty and ninety), "<td>n/a</td>" in kb, coverage)

    def test_usage_tiles_and_gauges(self):
        # When
        text = html.render(full_snapshot(), full_insights())
        # Then
        self.assertEqual(4, text.split('<section id="usage">', 1)[1].split("</section>", 1)[0].count('class="card tile"'))
        self.assertIn('<div class="gauge ok"><span style="width:40%"></span></div>', text)

    def test_widths_stay_in_range_for_hostile_numbers(self):
        # Given
        snap = full_snapshot()
        snap["usage30"]["push_latency_ms"] = {"median": 10 ** 9, "budget": 1}
        snap["usage30"]["push_usefulness"] = {"ratio": -4}
        snap["usage30"]["searches_per_session"] = float("inf")
        # When
        text = html.render(snap, full_insights())
        # Then
        for width in re.findall(r"width:(-?[0-9]+)%", text):
            self.assertTrue(0 <= int(width) <= 100, width)


class QueueContractTests(unittest.TestCase):
    def test_enums_and_caps_match_the_review_queue_export(self):
        # Given
        flags = ("needs_terminal", "leak", "judge_leak", "dup_suspect", "entry_changed", "new_tag", "mark_stale")
        # When
        words = tuple(k for k, _w in html.FLAG_WORDS)
        # Then
        self.assertEqual(("new", "update", "shorten", "retag", "rewrite", "merge", "prune", "gap"), html.KINDS)
        self.assertEqual(flags, words)
        self.assertEqual(review_queue.MAX_ITEMS, html.MAX_ITEMS)
        self.assertEqual(review_queue.MAX_DIFF_LINES, html.MAX_DIFF_LINES)
        self.assertEqual(review_queue.MAX_DIFF_LINE, html.MAX_LINE)
        self.assertEqual(review_queue.MAX_QUOTES, html.MAX_QUOTES)
        self.assertEqual(review_queue.MAX_FIELDS, html.MAX_FIELDS)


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
