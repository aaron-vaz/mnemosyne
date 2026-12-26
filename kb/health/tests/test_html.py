"""Tests for kb/health/html.py. Only the kb dir goes on sys.path; the real monitor dir is never touched."""
import base64
import hashlib
import json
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


ALLOWED_CLASSES = {"marks", "badge", "neutral", "ok", "warn", "bad", "unknown", "muted", "card", "edge", "row", "grow", "grid", "tile", "healthy", "dot",
                   "k", "v", "gauge", "chips", "chip", "strip", "seg", "bars", "bar", "axis", "stack", "legend", "tag", "hbar", "timeline",
                   "blk", "diff", "add", "del", "hdr", "proposal", "icon", "title", "tabs", "tab-input", "tab-bar", "tab", "count", "panel", "page-msg", "not-markable", "t0", "t1", "t2", "t3", "t4", "t5"}


def hostile():
    card = {"id": EVIL, "title": EVIL, "level": EVIL, "reasons": [EVIL, "card-error", 5, None, {"a": 1}],
            "figures": {EVIL: EVIL, "n": 3}}
    return {"version": 1, "generated": EVIL, "level": EVIL, "cards": [card],
            "usage": {"days": EVIL, "searches": EVIL, "searches_by_kind": {EVIL: EVIL}},
            "pushes": {"days": EVIL, "session": EVIL, "repush": EVIL, EVIL: EVIL}, EVIL: EVIL}


ASSET = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))), "docs", "assets", "mnemosyne.svg")
NAMESPACE = "http://www.w3.org/2000/svg"


SCRIPT_RE = re.compile(r"<script(?: type=\"application/json\" id=\"marks-data\")?>.*?</script>", re.DOTALL)
CSP_RE = re.compile(r'<meta http-equiv="Content-Security-Policy" content="[^"]*">')


def without_page_script(text):
    """The page without its CSP meta, its one inline script and its one JSON block: the shell the old invariants still hold for."""
    return SCRIPT_RE.sub("", CSP_RE.sub("", text)).replace(html.PAGE_MSG, "")


TAB_RADIO_RE = re.compile(r'<input type="radio" name="tab" id="tab-[a-z]+" class="tab-input"(?: checked)?>')


PAGE_INPUT_RE = re.compile(r'<input type="radio" name="proposal-(?:filter|pick)" value="[a-z0-9]+"(?: checked)?>|<input type="checkbox" data-mark-id="[A-Za-z0-9._-]+" data-mark-decision="(?:accept|reject)">|<input type="file" id="marks-load" accept="[^"]*">')


def without_tab_radios(text):
    """The text without the tab radios and the page's own controls (proposal filter and pick radios, mark checkboxes, the file input)."""
    return PAGE_INPUT_RE.sub("", TAB_RADIO_RE.sub("", text))


def columns(text, nth=0):
    """The (before, after) inner HTML of the nth diff-split block."""
    found = re.findall(r'<div class="diff-split"><pre class="diff diff-before">(.*?)</pre><pre class="diff diff-after">(.*?)</pre></div>', text, re.DOTALL)
    return found[nth]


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
        text = without_icon(without_page_script(text))
        self.assertNotIn("http://", text.lower())
        self.assertNotIn("https://", text.lower())
        self.assertNotIn("url=", text.lower())
        self.assertNotRegex(text, r"(?i)\b(src|href)\s*=")

    def assertRefreshOnce(self, text):
        has_rows = 'class="master-detail"' in text
        text = without_icon(without_page_script(text))
        self.assertEqual(0 if has_rows else 1, text.count("http-equiv"))
        self.assertEqual([] if has_rows else ['<meta http-equiv="refresh" content="300">'], re.findall(r"<meta[^>]*>", text.replace('<meta charset="utf-8">', "")))
        self.assertEqual(300, html.REFRESH_SECONDS)


class RenderTests(UrlAsserts, unittest.TestCase):
    def assertSafe(self, text):
        self.assertNoUrl(text)
        self.assertRefreshOnce(text)
        text = without_icon(without_page_script(text))
        self.assertNotIn("<script", text.lower())
        self.assertNotIn("http", text.replace('http-equiv="refresh"', "").lower())
        self.assertNotRegex(text, r"(?i)\son[a-z]+\s*=")
        self.assertNotRegex(without_tab_radios(text), r"(?i)<(link|img|iframe|form|input|svg)")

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
        text = without_icon(without_page_script(html.render(test_cli.snapshot("ok"))))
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
        text = without_icon(without_page_script(text))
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
        usage = text.split('<section id="usage" class="panel">', 1)[1].split("</section>", 1)[0]
        # Then
        self.assertEqual(60, usage.count('class="bar"'))
        self.assertEqual(12, text.split('<section id="kb" class="panel">', 1)[1].count('class="bar"'))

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


HASH = "ab" * 32


def queue_item(**over):
    item = {"id": "m1a2b3c4-1", "hash": HASH, "source": "monitor", "kind": "shorten", "store": "private", "targets": [{"slug": "a-rule", "private": True}],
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
        self.assertIn("Usage upkeep (retag, rewrite, merge, gap) starts when the events log covers 30 days (about 2026-02-01)", text)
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
        for tag in ("<form", "<input", "<a "):
            self.assertNotIn(tag, without_tab_radios(text).lower())
        self.assertSafe(text)

    def test_no_coverage_line_at_thirty_days(self):
        # Given
        queue = sample_queue()
        queue["coverage_days"] = 30
        # When
        text = html.render(test_cli.snapshot("ok"), None, queue)
        # Then
        self.assertNotIn("starts when the events log covers", text)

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
        self.assertNotIn("kb-learn review", without_page_script(text))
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


class TabTests(UrlAsserts, unittest.TestCase):
    NAMES = ["health", "usage", "kb", "reviewer", "proposals"]
    TITLES = ["Health", "Usage", "Knowledge base", "Reviewer", "Proposals"]

    def render(self, queue=None, **over):
        return html.render(full_snapshot(), full_insights(), queue, **over)

    def test_five_radios_and_labels_in_order(self):
        # When
        text = self.render()
        # Then
        radios = re.findall(r'<input type="radio" name="tab" id="(tab-[a-z]+)" class="tab-input"[^>]*>', text)
        labels = re.findall(r'<label for="(tab-[a-z]+)" class="tab" data-tab="([a-z]+)"><kbd>(\d)</kbd> ([^<]*)', text)
        self.assertEqual(["tab-" + n for n in self.NAMES], radios)
        self.assertEqual([("tab-" + n, n, str(i + 1), t) for i, (n, t) in enumerate(zip(self.NAMES, self.TITLES))], [(a, b, c, d.strip()) for a, b, c, d in labels])

    def test_exactly_one_radio_is_checked_and_it_is_health(self):
        # When
        text = self.render()
        # Then
        self.assertEqual(['<input type="radio" name="tab" id="tab-health" class="tab-input" checked>'], re.findall(r'<input[^>]* checked>', text))

    def test_panels_sit_inside_main_after_the_radios(self):
        # When
        text = self.render(sample_queue())
        # Then
        main = text.index("<main>")
        self.assertLess(text.index('id="tab-proposals"'), main)
        self.assertLess(text.index("</nav>"), main)
        end = text.index("</main>")
        previous = main
        for name in self.NAMES:
            marker = '<section id="%s" class="panel">' % name
            self.assertEqual(1, text.count(marker), name)
            self.assertTrue(previous < text.index(marker) < end, name)
            previous = text.index(marker)

    def test_header_and_strip_stay_above_the_tabs(self):
        # When
        text = self.render()
        # Then
        tabs = text.index('<div class="tabs">')
        self.assertLess(text.index("<header>"), tabs)
        self.assertLess(text.index('<div class="strip">'), tabs)

    def test_proposals_count(self):
        for queue, expected in ((None, None), ({"version": 1, "items": []}, None), ({"version": 1, "items": [], "waiting": 0}, None),
                                ({"version": 1, "items": [queue_item()]}, 1), ({"version": 1, "items": [queue_item(), "junk", 5]}, 1),
                                ({"version": 1, "items": [queue_item()], "waiting": 7}, 7), ({"version": 1, "items": [], "waiting": 3.9}, 3),
                                ({"version": 1, "items": [queue_item()], "waiting": 0}, 1),
                                ({"version": 1, "items": [queue_item()], "waiting": "1<script>"}, 1),
                                ({"version": 1, "items": [], "waiting": "1<script>"}, None), ({"version": 1, "items": [], "waiting": True}, None),
                                ({"version": 1, "items": [], "waiting": float("nan")}, None), ({"version": 1, "items": [], "waiting": -4}, None),
                                ({"version": 2, "items": [queue_item()], "waiting": 5}, None), ({"version": 1, "items": [], "waiting": 10 ** 30}, 10 ** 30)):
            # When
            text = self.render(queue)
            # Then
            label = re.search(r'for="tab-proposals" class="tab" data-tab="proposals"><kbd>5</kbd> Proposals(.*?)</label>', text).group(1)
            self.assertEqual("" if expected is None else '<span class="count"> %d</span>' % expected, label, queue)

    def test_hostile_text_stays_escaped_inside_the_panels(self):
        # Given
        queue = {"version": 1, "items": [queue_item(title=EVIL, reason_text=EVIL)], "waiting": "1<script>"}
        # When
        text = html.render(hostile(), {"version": 1, "top_queries": [{"query": EVIL, "n": 1}]}, queue)
        # Then
        main = text[text.index("<main>"):text.index("</main>")]
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", main)
        self.assertNotIn("<script", main.lower())
        self.assertNotIn("<script", without_page_script(text).lower())

    def test_no_tab_markup_is_disabled(self):
        # When
        text = self.render(sample_queue())
        # Then
        tabs = text[text.index('<div class="tabs">'):text.index("<main>")]
        self.assertNotIn("disabled", tabs)
        self.assertNotIn("hidden", tabs)

    def test_tab_css_needs_no_script(self):
        # Then
        for name in self.NAMES:
            self.assertIn("#tab-%s:checked ~ main #%s" % (name, name), html.STYLE)
            self.assertIn("#tab-%s:focus-visible ~ .tab-bar label[for=tab-%s]" % (name, name), html.STYLE)
        self.assertIn(".panel { display: none; }", html.STYLE)
        self.assertNotIn("display: none", html.STYLE.split(".tab-input")[1].split("\n")[0])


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
        before, after = columns(text)
        self.assertEqual('<span class="hdr">--- a/x.md</span>\n<span class="hdr">+++ b/x.md</span>\n<span class="hdr">@@ -1 +1 @@</span>\n<span class="del">----</span>\n same', before)
        self.assertEqual('<span class="hdr">--- a/x.md</span>\n<span class="hdr">+++ b/x.md</span>\n<span class="hdr">@@ -1 +1 @@</span>\n<span class="add">+++ evil</span>\n same', after)

    def test_a_joined_prune_diff_marks_every_file_header_and_no_content_line(self):
        # Given
        diff = ["--- a/kb/x.md", "+++ b/kb/x.md", "@@ -1,2 +1,3 @@", " keep", "----", "+added", "+++ evil",
                "--- a/kb/y.md", "+++ b/kb/y.md", "@@ -4 +4,2 @@", "-old", "+new", "+++ also",
                "rename kb/z.md -> kb/archive/z.md"]
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [queue_item(change={"fields": [], "diff": diff})]})
        # Then
        before, after = columns(text)
        self.assertEqual('<span class="hdr">--- a/kb/x.md</span>\n<span class="hdr">+++ b/kb/x.md</span>\n<span class="hdr">@@ -1,2 +1,3 @@</span>\n'
                         ' keep\n<span class="del">----</span>\n'
                         '<span class="hdr">--- a/kb/y.md</span>\n<span class="hdr">+++ b/kb/y.md</span>\n<span class="hdr">@@ -4 +4,2 @@</span>\n'
                         '<span class="del">-old</span>\n<span class="hdr">rename kb/z.md -&gt; kb/archive/z.md</span>', before)
        self.assertEqual('<span class="hdr">--- a/kb/x.md</span>\n<span class="hdr">+++ b/kb/x.md</span>\n<span class="hdr">@@ -1,2 +1,3 @@</span>\n'
                         ' keep\n<span class="add">+added</span>\n<span class="add">+++ evil</span>\n'
                         '<span class="hdr">--- a/kb/y.md</span>\n<span class="hdr">+++ b/kb/y.md</span>\n<span class="hdr">@@ -4 +4,2 @@</span>\n'
                         '<span class="add">+new</span>\n<span class="add">+++ also</span>\n'
                         '<span class="hdr">rename kb/z.md -&gt; kb/archive/z.md</span>', after)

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
        self.assertEqual(("l1\nl2 ", "&lt;b&gt;x&lt;/b&gt;\ny"), columns(text))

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
        self.assertIn("Fix: <code>kb/search-kb.sh --refresh-semantic</code>", text)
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
            kb = text.split('<section id="kb" class="panel">', 1)[1].split("</section>", 1)[0]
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
        self.assertEqual(4, text.split('<section id="usage" class="panel">', 1)[1].split("</section>", 1)[0].count('class="card tile"'))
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
        self.assertEqual(1, text.lower().count("<script>"))
        self.assertNoUrl(text)
        self.assertRefreshOnce(text)


HOSTILE_TEXT = "</script><img src=x onerror=alert(1)><!-- \u2028 \u2029 & ]]>"


def script_text(text):
    found = re.findall(r"<script>(.*?)</script>", text, re.DOTALL)
    assert len(found) == 1, "expected exactly one executable script"
    return found[0]


def json_block(text):
    found = re.findall(r'<script type="application/json" id="marks-data">(.*?)</script>', text, re.DOTALL)
    assert len(found) == 1, "expected exactly one JSON block"
    return found[0]


def marks_queue():
    eligible = queue_item(id="m1a2b3c4-1", title=HOSTILE_TEXT, reason_text=HOSTILE_TEXT, note=HOSTILE_TEXT,
                          evidence=[{"turn": 1, "quote": HOSTILE_TEXT}])
    public = queue_item(id="m1a2b3c4-2", store="public")
    leak = queue_item(id="m1a2b3c4-3", flags=["leak"])
    judge = queue_item(id="m1a2b3c4-4", flags=["judge_leak"])
    terminal = queue_item(id="m1a2b3c4-5", flags=["needs_terminal"])
    nohash = queue_item(id="m1a2b3c4-6", hash="not-a-hash")
    badid = queue_item(id=HOSTILE_TEXT)
    return {"version": 1, "items": [eligible, public, leak, judge, terminal, nohash, badid]}


class MarksPageTests(UrlAsserts, unittest.TestCase):
    def render(self):
        return html.render(test_cli.snapshot("ok"), None, marks_queue())

    def test_csp_pins_the_one_inline_script(self):
        # When
        text = self.render()
        # Then
        script = script_text(text)
        digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
        expected = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; script-src 'sha256-%s'; base-uri 'none'; form-action 'none'" % digest)
        self.assertEqual(['<meta http-equiv="Content-Security-Policy" content="%s">' % expected], re.findall(r'<meta http-equiv="Content-Security-Policy"[^>]*>', text))
        self.assertLess(text.index("Content-Security-Policy"), text.index("<style>"))
        self.assertLess(text.index("Content-Security-Policy"), text.index("<script"))
        self.assertNotIn("unsafe-eval", text)
        self.assertEqual(1, len(re.findall(r"<script(?![^>]*application/json)", text)))
        self.assertEqual(2, text.count("<script"))
        self.assertEqual(1, text.count('type="application/json"'))

    def test_the_script_has_no_dangerous_api(self):
        # When
        script = script_text(self.render())
        # Then
        for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "fetch(", "XMLHttpRequest",
                     "WebSocket", "sendBeacon", "indexedDB", "localStorage", "sessionStorage", "import(", "importScripts", "http", "setTimeout(\"", " onclick"):
            self.assertNotIn(word, script)
        self.assertNotIn("</script", script.lower())
        self.assertNotIn("<!--", script)

    def test_hostile_text_stays_escaped_and_cannot_close_a_block(self):
        # When
        text = self.render()
        # Then
        block = json_block(text)
        self.assertNotIn("<", block)
        self.assertNotIn(">", block)
        self.assertNotIn("&", block)
        self.assertNotIn("\u2028", text)
        self.assertNotIn("\u2029", text)
        self.assertEqual([{"id": "m1a2b3c4-1", "hash": HASH, "eligible": True}], json.loads(block))
        shell = without_page_script(text)
        self.assertNotIn("</script><img", shell)
        self.assertNotIn("<img", shell.lower())
        self.assertNotIn("<!--", shell)
        self.assertEqual(shell.count("onerror="), shell.count("&lt;img src=x onerror=alert(1)&gt;"))
        self.assertIn("&lt;/script&gt;&lt;img", shell)

    def test_checkboxes_only_for_eligible_private_items(self):
        # When
        text = self.render()
        # Then
        shell = without_page_script(text)
        self.assertEqual(["accept", "reject", "accept", "reject"], re.findall(r'<input type="checkbox" data-mark-id="[^"]*" data-mark-decision="(\w+)">', shell))
        self.assertEqual({"m1a2b3c4-1"}, set(re.findall(r'data-mark-id="([^"]*)"', shell)))
        self.assertEqual(['m1a2b3c4-1', 'm1a2b3c4-1'], re.findall(r'data-mark-row="([^"]*)"', shell))
        self.assertEqual(2, shell.count('data-mark-state="m1a2b3c4-1"'))
        self.assertEqual(1, text.count("Done reviewing</button>"))
        for pid in ("m1a2b3c4-2", "m1a2b3c4-3", "m1a2b3c4-4", "m1a2b3c4-5", "m1a2b3c4-6"):
            self.assertIn("kb-learn review accept -- %s" % pid, text)
            self.assertIn("kb-learn review reject -- %s" % pid, text)
            self.assertNotIn('"%s"' % pid, shell)
        self.assertEqual([m for m in json.loads(json_block(text))], [{"id": "m1a2b3c4-1", "hash": HASH, "eligible": True}])

    def test_ineligible_items_keep_command_and_reason_without_a_checkbox(self):
        # Given
        items = [queue_item(id="m1a2b3c4-2", store="public", reason_text="public reason"), queue_item(id="m1a2b3c4-3", flags=["leak"], reason_text="leak reason"),
                 queue_item(id="m1a2b3c4-4", flags=["judge_leak"]), queue_item(id="m1a2b3c4-5", flags=["needs_terminal"])]
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": items})
        # Then
        shell = without_page_script(text)
        self.assertNotIn("checkbox", shell)
        self.assertNotIn("data-mark-row", shell)
        self.assertNotIn('id="marks-bar"', shell)
        self.assertIn("public reason", shell)
        self.assertIn("leak reason", shell)
        for word in ("leak?", "judge leak?", "needs terminal"):
            self.assertIn(word, shell)
        for pid in ("m1a2b3c4-2", "m1a2b3c4-3", "m1a2b3c4-4", "m1a2b3c4-5"):
            self.assertIn("kb-learn review accept -- %s" % pid, shell)
            self.assertNotIn('data-mark-state="%s"' % pid, shell)

    def test_no_disabled_attribute_anywhere(self):
        # Given
        none = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [queue_item(store="public")]})
        # When
        pages = [self.render(), none, html.render(test_cli.snapshot("ok"), None, sample_queue()), html.render(test_cli.snapshot("ok"))]
        # Then
        for text in pages:
            self.assertNotRegex(without_page_script(text).lower(), r"disabled")

    def test_the_footer_exists_only_with_an_eligible_row(self):
        # Given
        none = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [queue_item(store="public")]})
        # When
        text = self.render()
        # Then
        for needle in ('id="marks-bar"', 'id="marks-pick"', 'id="marks-done"', 'id="marks-msg"', 'id="marks-help"', 'id="marks-fallback"', 'id="marks-diagnosis"', 'id="marks-load"', 'id="marks-download"'):
            self.assertEqual(1, text.count(needle), needle)
            self.assertNotIn(needle, none)
        self.assertIn('<footer class="marks-bar" id="marks-bar" hidden>', text)
        self.assertIn('<button type="button" id="marks-pick" class="primary">Pick review-marks.json</button>', text)
        self.assertIn('<button type="button" id="marks-done">Done reviewing</button>', text)
        self.assertGreater(text.index('id="marks-bar"'), text.index("</main>"))
        self.assertIn("1 Pick review-marks.json (type the path with Ctrl+L on Linux, ~/.local/state/mnemosyne/monitor/review-marks.json) &middot; 2 tick Approve or Reject &middot; 3 Done reviewing", text)

    def test_the_footer_shows_only_on_the_proposals_tab(self):
        # Given
        text = self.render()
        shell = without_page_script(text)
        # When
        tabs = shell[shell.index('<div class="tabs">'):shell.index("</main>")]
        # Then
        self.assertRegex(html.STYLE, r"(?m)^\.marks-bar \{ display: none;")
        self.assertIn("#tab-proposals:checked ~ .marks-bar { display: flex; }", html.STYLE)
        self.assertNotIn("marks-bar", tabs)
        footer_at = shell.index('id="marks-bar"')
        self.assertGreater(footer_at, shell.index("</main>"))
        self.assertLess(footer_at, shell.index("</div>", shell.index("</main>")))
        self.assertLess(shell.index('id="tab-proposals"'), footer_at)

    def test_the_marks_path_is_shown_escaped(self):
        # When
        text = html.render(test_cli.snapshot("ok"), None, marks_queue(), marks_path="/x/<script>&'\"")
        # Then
        shell = without_page_script(text)
        self.assertEqual(2, shell.count("/x/&lt;script&gt;&amp;&#x27;&quot;"))
        self.assertNotIn("/x/<script>", text)
        self.assertEqual(1, len(re.findall(r"<script(?![^>]*application/json)", text)))
        self.assertIn("(type the path with Ctrl+L on Linux, /x/&lt;script&gt;", shell)

    def test_list_items_and_articles_share_indexes_and_sources(self):
        # Given
        items = [queue_item(id="s1a2b3c4-1", source="session"), queue_item(id="m1a2b3c4-2"), queue_item(id="x1a2b3c4-3", source=HOSTILE_TEXT), queue_item(id="m1a2b3c4-4", store="public")]
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": items})
        # Then
        listed = re.findall(r'<li data-proposal-index="(\d+)" data-source="(\w+)"(?: data-mark-id="[^"]*")?><label class="pick"><input type="radio" name="proposal-pick" value="(\d+)">', text)
        articles = re.findall(r'<article class="card proposal" data-proposal-index="(\d+)" data-source="(\w+)">', text)
        self.assertEqual([("0", "session", "0"), ("1", "monitor", "1"), ("2", "other", "2"), ("3", "monitor", "3")], listed)
        self.assertEqual([(i, s) for i, s, _ in listed], articles)
        self.assertEqual(['<ol class="proposal-list" id="proposal-list" hidden>'], re.findall(r'<ol[^>]*>', text))
        self.assertEqual(3, re.findall(r'<li [^>]*>.*?</li>', text).__str__().count('data-mark-state="'))
        self.assertEqual(['<div class="proposal-filter" id="proposal-filter" hidden>'], re.findall(r'<div class="proposal-filter"[^>]*>', text))

    def test_filter_counts(self):
        # Given
        items = [queue_item(source="session"), queue_item(id="m1a2b3c4-2", source="session"), queue_item(id="m1a2b3c4-3"), queue_item(id="m1a2b3c4-4", source="other")]
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": items})
        # Then
        self.assertEqual([("all", "All (4)"), ("session", "From sessions (2)"), ("monitor", "Upkeep (1)")],
                         re.findall(r'<input type="radio" name="proposal-filter" value="(\w+)"(?: checked)?> ([^<]*)</label>', text))
        self.assertEqual(1, text.count('name="proposal-filter" value="all" checked'))

    def test_hostile_text_stays_inside_list_labels_articles_and_diff_columns(self):
        # Given
        item = queue_item(title=HOSTILE_TEXT, reason_text=HOSTILE_TEXT, change={"fields": [{"name": HOSTILE_TEXT, "before": HOSTILE_TEXT, "after": HOSTILE_TEXT}],
                                                                              "diff": [HOSTILE_TEXT, "-" + HOSTILE_TEXT, "+" + HOSTILE_TEXT]},
                          evidence=[{"turn": 1, "quote": HOSTILE_TEXT}])
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [item]})
        # Then
        shell = without_page_script(text)
        self.assertNotIn("<img", shell.lower())
        self.assertNotIn("<!--", shell)
        self.assertEqual(1, len(re.findall(r"<script(?![^>]*application/json)", text)))
        self.assertEqual(1, len(re.findall(r"<li data-proposal-index", shell)))
        self.assertEqual(1, len(re.findall(r"<article ", shell)))
        self.assertEqual(2, len(re.findall(r'<div class="diff-split">', shell)))
        for before, after in re.findall(r'<div class="diff-split"><pre class="diff diff-before">(.*?)</pre><pre class="diff diff-after">(.*?)</pre></div>', shell, re.DOTALL):
            self.assertNotIn("<img", before + after)
            self.assertIn("&lt;img", before + after)

    def test_a_quote_in_an_id_gets_no_row_no_command_and_no_attribute_break(self):
        # Given
        item = queue_item(id='m1a2b3c4-1" onfocus="x')
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [item]})
        # Then
        shell = without_page_script(text)
        self.assertNotIn("data-mark-id", shell)
        self.assertNotIn("kb-learn review", shell)
        self.assertNotIn('onfocus="', shell)
        self.assertEqual([], json.loads(json_block(text)))

    def test_no_eligible_item_means_no_controls(self):
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [queue_item(store="public")]})
        # Then
        self.assertEqual(4, text.count("<button"))
        self.assertNotIn('id="marks-bar"', text)
        self.assertNotIn("data-mark-row", without_page_script(text))
        self.assertEqual([], json.loads(json_block(text)))
        self.assertEqual(1, len(re.findall(r"<script(?![^>]*application/json)", text)))

    def test_duplicate_ids_get_one_row(self):
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [queue_item(), queue_item(hash="cd" * 32)]})
        # Then
        self.assertEqual([{"id": "m1a2b3c4-1", "hash": HASH, "eligible": True}], json.loads(json_block(text)))
        self.assertEqual(4, without_page_script(text).count("data-mark-decision"))
        self.assertEqual(2, without_page_script(text).count("data-mark-row"))
        self.assertEqual(1, without_page_script(text).count('<li data-proposal-index="0" data-source="monitor" data-mark-id'))
        self.assertEqual(1, without_page_script(text).count('class="list-marker"'))
        self.assertEqual(2, without_page_script(text).count("<article"))

    def test_the_page_reads_without_the_script(self):
        # When
        text = self.render()
        stripped = SCRIPT_RE.sub("", text)
        # Then
        self.assertIn("Proposals", stripped)
        self.assertIn("&lt;/script&gt;", stripped)
        self.assertIn("kb-learn review accept -- m1a2b3c4-1", stripped)
        self.assertEqual(0, len(re.findall(r"<script", stripped)))
        benign = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [queue_item()]})
        self.assertNoUrl(benign)
        nodes = re.findall(r'<(?:p|div|footer|ol)[^>]*(?:data-mark-row|id="marks-bar"|id="proposal-list"|id="proposal-filter")[^>]*>', stripped)
        self.assertEqual(4, len(nodes))
        for node in nodes:
            self.assertIn(" hidden", node)
        self.assertEqual(7, len(re.findall(r"<article ", stripped)))
        for node in re.findall(r"<article [^>]*>", stripped):
            self.assertNotIn("hidden", node)
            self.assertNotIn("selected", node)
        self.assertNotRegex(without_page_script(benign), r"(?i)\son[a-z]+\s*=")

    def test_not_markable_reasons_show_for_public_each_flag_and_bad_hash(self):
        # Given
        items = [queue_item(id="m1a2b3c4-2", store="public"), queue_item(id="m1a2b3c4-3", flags=["leak"]),
                 queue_item(id="m1a2b3c4-4", flags=["judge_leak"]), queue_item(id="m1a2b3c4-5", flags=["needs_terminal"]),
                 queue_item(id="m1a2b3c4-6", hash="nope"), queue_item(id="m1a2b3c4-7", store="public", flags=["leak", "needs_terminal"])]
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": items})
        # Then
        notes = re.findall(r'<p class="not-markable">([^<]*)</p>', text)
        self.assertEqual(["Not markable here: public entry", "Not markable here: possible leak",
                          "Not markable here: judge flagged a leak", "Not markable here: needs the terminal",
                          "Not markable here: no valid id or hash", "Not markable here: public entry, possible leak, needs the terminal"], notes)

    def test_eligible_rows_have_no_not_markable_note(self):
        # When
        text = self.render()
        # Then
        ineligible = len(re.findall(r'data-proposal-index="\d+" data-source', text)) // 2 - 1
        self.assertEqual(ineligible, len(re.findall(r'<p class="not-markable">Not markable here:', text)))
        self.assertEqual(ineligible, len(re.findall(r'class="list-marker" title="Not markable here:', text)))
        self.assertEqual(2, len(re.findall(r'data-mark-row="', text)))
        eligible = re.search(r'<article[^>]*data-proposal-index="0".*?</article>', text, re.DOTALL).group(0)
        self.assertNotIn("Not markable", eligible)

    def test_page_msg_is_once_before_the_tabs_with_or_without_eligible_rows(self):
        for queue in (marks_queue(), {"version": 1, "items": [queue_item(store="public")]}, None):
            # When
            text = html.render(test_cli.snapshot("ok"), None, queue)
            # Then
            self.assertEqual(1, text.count('id="page-msg"'))
            self.assertEqual(1, text.count(html.PAGE_MSG))
            self.assertIn("The page script did not run.", html.PAGE_MSG)
            self.assertLess(text.index('</header>'), text.index('id="page-msg"'))
            self.assertLess(text.index('id="page-msg"'), text.index('<div class="tabs">'))
            self.assertIn(".js #page-msg.error { display: block;", text)
            self.assertIn(".js #page-msg { display: none; }", text)

    def test_body_has_marks_class_iff_the_footer(self):
        # When
        with_rows = html.render(test_cli.snapshot("ok"), None, marks_queue())
        without = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [queue_item(store="public")]})
        # Then
        self.assertIn('<body class="has-marks">', with_rows)
        self.assertIn('id="marks-bar"', with_rows)
        self.assertNotIn("has-marks\"", without)
        self.assertNotIn('id="marks-bar"', without)
        self.assertNotRegex(with_rows, r"body\.has-marks \{[^}]*padding-bottom")

    def test_master_detail_fills_the_viewport_without_sticky(self):
        # Then
        master = re.search(r"\.js \.master-detail \{[^}]*\}", html.STYLE).group(0)
        self.assertNotIn("sticky", master)
        self.assertIn("height: var(--md-h, calc(100vh - 18rem))", master)
        self.assertNotRegex(html.STYLE, r"(?m)^\.master-detail[^{]*\{[^}]*sticky")
        self.assertRegex(html.STYLE, r"\.js \.proposal-head \{[^}]*position: sticky; top: 0")
        self.assertEqual(1, len(re.findall(r"\.js \.proposal-list \{[^}]*height: 100%; min-height: 0; overflow: auto", html.STYLE)))
        self.assertRegex(html.STYLE, r"\.js \.proposal-details \{[^}]*height: 100%; min-height: 0; overflow-x: hidden; overflow-y: auto")
        self.assertNotRegex(html.STYLE, r"body\.has-marks \{[^}]*padding-bottom: var\(--footer-h\)")
        self.assertRegex(html.STYLE, r"\.js \.proposal-list \{[^}]*overscroll-behavior: contain")
        self.assertRegex(html.STYLE, r"\.js \.proposal-details \{[^}]*overscroll-behavior: contain")
        self.assertRegex(html.STYLE, r"\.js \.master-detail \{ margin-bottom: 0; \}")
        self.assertRegex(html.STYLE, r"\.js body \{ margin-bottom: 0; \}")
        self.assertRegex(html.STYLE, r"\.proposal-list \.mark-state \{ display: none; \}")

    def test_focus_bar_holds_the_navigation_and_starts_hidden(self):
        # When
        text = self.render()
        # Then
        nav = re.search(r'<div class="focus-nav" id="focus-nav" hidden>.*?</div>', text, re.DOTALL).group(0)
        for ident, key in (("focus-prev", "K"), ("focus-next", "J"), ("focus-unmarked", "N"), ("focus-list", "L")):
            self.assertRegex(nav, r'<button type="button" id="%s"[^>]*>[A-Za-z ]+<kbd>%s</kbd></button>' % (ident, key))
        self.assertIn('<progress id="focus-progress" max="1" value="0"></progress>', nav)
        self.assertIn('id="focus-text" role="status"', nav)
        self.assertIn('aria-expanded="false" aria-controls="proposal-list"', nav)
        self.assertLess(text.index('class="proposals-bar"'), text.index('class="focus-bar"'))
        self.assertLess(text.index('class="focus-bar"'), text.index('class="master-detail"'))
        self.assertEqual(1, text.count('id="focus-nav"'))
        self.assertNotIn("disabled", without_page_script(text))
        self.assertNotIn("<progress", text.replace(nav, ""))

    def test_no_focus_bar_without_proposals(self):
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": []})
        missing = html.render(test_cli.snapshot("ok"), None, None)
        # Then
        for page in (text, missing):
            self.assertNotIn('id="focus-nav"', page)
            self.assertNotIn('class="master-detail"', page)

    def test_the_detail_ticks_carry_the_key_hints_and_the_footer_lists_the_keys(self):
        # When
        text = self.render()
        # Then
        head = re.search(r'<header class="proposal-head">.*?</header>', text, re.DOTALL).group(0)
        self.assertRegex(head, r'data-mark-decision="accept"> Approve<kbd>A</kbd></label>')
        self.assertRegex(head, r'data-mark-decision="reject"> Reject<kbd>R</kbd></label>')
        nav = re.search(r'<div class="focus-nav".*?</div>', text, re.DOTALL).group(0)
        for hint in ("Previous<kbd>K</kbd>", "Next<kbd>J</kbd>", "Next unmarked<kbd>N</kbd>", "List<kbd>L</kbd>"):
            self.assertIn(hint, nav)
        help_line = re.search(r'<p id="marks-help">.*?</p>', text, re.DOTALL).group(0)
        for words in ("1 Pick review-marks.json", "2 tick Approve or Reject", "3 Done reviewing"):
            self.assertIn(words, help_line)
        self.assertNotIn("keys:", help_line)
        self.assertNotIn("J or Right", help_line)
        self.assertLess(len(help_line), 200)

    def test_the_page_never_refreshes_while_the_queue_has_a_proposal(self):
        # Given
        unmarkable = {"version": 1, "items": [queue_item(store="public")]}
        # When
        with_unmarkable = html.render(test_cli.snapshot("ok"), None, unmarkable)
        with_markable = self.render()
        empty = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": []})
        missing = html.render(test_cli.snapshot("ok"), None, None)
        # Then
        for text in (with_unmarkable, with_markable):
            self.assertNotIn('http-equiv="refresh"', text)
        for text in (empty, missing):
            self.assertIn('<meta http-equiv="refresh" content="300">', text)

    def test_a_long_title_is_clamped_in_the_sticky_header_and_shown_in_full_below_it(self):
        # Given
        long_title = "A very long proposal title that would fill a short pane " + "word " * 20
        queue = {"version": 1, "items": [queue_item(title=long_title.strip()), queue_item(id="m1a2b3c4-2", title="Short title")]}
        # When
        text = html.render(test_cli.snapshot("ok"), None, queue)
        # Then
        heads = re.findall(r'<header class="proposal-head"><h3 title="([^"]*)">.*?</header>(<p class="full-title">[^<]*</p>)?', text, re.DOTALL)
        self.assertEqual(long_title.strip(), heads[0][0])
        self.assertEqual('<p class="full-title">%s</p>' % long_title.strip(), heads[0][1])
        self.assertEqual("Short title", heads[1][0])
        self.assertEqual("", heads[1][1])
        self.assertRegex(html.STYLE, r"\.js \.proposal-head h3 \{[^}]*-webkit-line-clamp: 2")
        self.assertRegex(html.STYLE, r"\.full-title \{ display: none;")
        self.assertIn(".js .full-title { display: block; }", html.STYLE)

    def test_a_narrow_window_has_a_static_footer_so_it_never_covers_the_proposal(self):
        # Then
        self.assertIn("@media (max-width: 39.99rem) { .marks-bar { position: static; } }", html.STYLE)
        self.assertRegex(html.STYLE, r"(?m)^\.marks-bar \{[^}]*position: sticky")

    def test_the_script_and_the_css_share_one_narrow_breakpoint(self):
        # Then
        self.assertIn("(max-width: 59.99rem)", html.page_script())
        self.assertIn("@media (max-width: 59.99rem)", html.STYLE)
        self.assertNotIn("NARROW_PX", html.page_script())

    def test_every_proposal_is_large_and_stacked_without_the_script(self):
        # Then
        shown = re.search(r"(?m)^\.proposal \{[^}]*\}", html.STYLE).group(0)
        self.assertRegex(shown, r"font-size: 1\.15rem; line-height: 1\.6")
        self.assertNotIn("display: none", shown)
        self.assertEqual(1, len(re.findall(r"\.js \.proposal \{ display: none; \}", html.STYLE)))
        self.assertIn(".js .master-detail:not(.drawer-open) .proposal-list { display: none; }", html.STYLE)
        self.assertRegex(html.STYLE, r"@media \(min-width: 60rem\) \{ \.js \.master-detail\.drawer-open \{ grid-template-columns: minmax\(280px, 360px\)")
        self.assertRegex(html.STYLE, r"@media \(max-width: 59\.99rem\) \{ \.js \.master-detail\.drawer-open \.proposal-list \{ position: absolute")

    def test_the_script_fits_the_limit_and_an_oversized_one_is_refused(self):
        # Given
        with tempfile.TemporaryDirectory() as directory:
            big = os.path.join(directory, "big.js")
            with open(big, "w", encoding="utf-8") as handle:
                handle.write("x" * (html.SCRIPT_MAX_BYTES + 1))
            # When
            with mock.patch.object(html, "SCRIPT_PATH", big):
                with self.assertRaises(ValueError):
                    html.page_script()
        # Then
        self.assertLessEqual(len(html.page_script()), html.SCRIPT_MAX_BYTES)

    def test_article_puts_the_change_before_the_reason(self):
        # When
        item = queue_item(id="m1a2b3c4-9", reason_text="A new rule.", change={"fields": [{"name": "description", "before": "", "after": "Pin it"}], "diff": []})
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [item]})
        article = re.search(r'<article.*?</article>', text, re.DOTALL).group(0)
        # Then
        self.assertLess(article.index("diff-split"), article.index("A new rule."))
        self.assertLess(article.index("</header>"), article.index("diff-split"))
        self.assertLess(article.index("A new rule."), article.index("id m1a2b3c4-9"))

    def test_ticks_sit_in_the_detail_header_and_list_rows(self):
        # When
        text = self.render()
        # Then
        article = re.search(r'<article[^>]*data-proposal-index="0".*?</article>', text, re.DOTALL).group(0)
        self.assertTrue(article.startswith('<article class="card proposal" data-proposal-index="0" data-source="monitor"><header class="proposal-head">'))
        head = re.search(r'<header class="proposal-head">.*?</header>', article, re.DOTALL).group(0)
        self.assertEqual(2, head.count('type="checkbox"'))
        self.assertIn('data-mark-row="m1a2b3c4-1"', head)
        self.assertLess(article.index("</header>"), article.index("<p>"))
        row = re.search(r'<li data-proposal-index="0".*?</li>', text, re.DOTALL).group(0)
        self.assertIn('data-mark-id="m1a2b3c4-1"', row.split(">", 1)[0])
        pick = re.search(r'<label class="pick">.*?</label>', row, re.DOTALL).group(0)
        self.assertNotIn("checkbox", pick)
        self.assertEqual(2, row.count('type="checkbox"'))
        self.assertIn('class="list-marks" data-mark-row="m1a2b3c4-1" hidden', row)
        other = re.search(r'<li data-proposal-index="1".*?</li>', text, re.DOTALL).group(0)
        self.assertNotIn("checkbox", other)
        self.assertNotIn("data-mark-id", other)
        self.assertIn('<span class="list-marker" title="Not markable here: ', other)

    def test_bar_holds_counts_and_filter_and_empty_note_is_hidden(self):
        # When
        text = self.render()
        # Then
        bar = re.search(r'<div class="proposals-bar">.*?</div>', text, re.DOTALL).group(0)
        self.assertIn("waiting", bar)
        focus = re.search(r'<div class="focus-bar">.*?<div class="master-detail">', text, re.DOTALL).group(0)
        self.assertIn('id="proposal-filter" hidden', focus)
        self.assertEqual(1, text.count('<p class="proposal-empty" id="proposal-empty" hidden>No proposals match this filter.</p>'))
        self.assertLess(text.rindex("</article>"), text.index('id="proposal-empty"'))
        self.assertNotIn("disabled", without_page_script(text))

    def test_hostile_text_stays_escaped_in_list_title_and_header(self):
        # Given
        item = queue_item(id="m1a2b3c4-2", store="public", title=HOSTILE_TEXT)
        # When
        text = html.render(test_cli.snapshot("ok"), None, {"version": 1, "items": [item]})
        # Then
        shell = without_page_script(text)
        self.assertNotIn("<img src=x", shell)
        self.assertRegex(shell, r'<span class="list-marker" title="Not markable here: public entry">')
        self.assertIn("&lt;/script&gt;", re.search(r'<header class="proposal-head">.*?</header>', shell, re.DOTALL).group(0))

    def test_the_script_file_is_inlined_verbatim(self):
        # When
        script = script_text(self.render())
        # Then
        with open(html.SCRIPT_PATH, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), script)


if __name__ == "__main__":
    unittest.main()
