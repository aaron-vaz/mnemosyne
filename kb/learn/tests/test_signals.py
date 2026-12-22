"""Tests for the upkeep signals. Run: python3 -I kb/learn/tests/test_signals.py

Pure functions over invented rows and entries: no log, KB or network is read.
"""
from __future__ import annotations

import calendar
import os
import random
import re
import sys
import time
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
LEARN = os.path.dirname(HERE)
KB = os.path.dirname(LEARN)
sys.path.insert(0, LEARN)

import review  # noqa: E402
import signals  # noqa: E402

NOW = calendar.timegm((2026, 12, 19, 12, 0, 0))
DAY = 86400


def row(age_s, event, kind, status="ok", actor="agent", session="s00", slugs=(), detail="", n=0):
    return {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - age_s)), "v": "1", "event": event,
        "kind": kind, "actor": actor, "harness": "", "session": session, "agent": "", "project": "",
        "status": status, "ms": 0, "n": n, "slugs": list(slugs), "detail": detail,
    }


def ready_rows(coverage=40, sessions=20):
    """Enough sessions spread over distinct days; a log of 90 days or more also has a row on 30 distinct days."""
    rows = [row(coverage * DAY, "search", "list", session="s99")]
    spacing = min(DAY * 6 // 10, (coverage * DAY - 7200) // max(sessions, 1))
    for number in range(sessions):
        rows.append(row(3600 + number * spacing, "search", "semantic", session="s%02d" % number))
    if coverage >= signals.NEVER_SURFACED_DAYS:
        rows.extend(row((13 + number) * DAY, "search", "list", session="-") for number in range(32))
    return rows


def entry(slug, store="private", description="a short description", body_chars=100, **extra):
    base = {
        "slug": slug, "store": store, "rel": "rules/%s.md" % slug, "name": slug, "title": slug,
        "description": description, "tags": [], "type": "feedback", "status": "active", "critical": False,
        "date": "", "body_chars": body_chars,
    }
    base.update(extra)
    base["words"] = frozenset(review._content_words("%s %s %s" % (base["name"], base["description"], base["slug"])))
    return base


def pushes(token, count=10, sessions=5, kind="session", start=7200):
    return [row(start + number * 60, "push", kind, session="p%02d" % (number % sessions), slugs=[token])
            for number in range(count)]


def kinds_of(found):
    return [item["kind"] for item in found]


class GateTests(unittest.TestCase):
    def test_gate_table(self):
        cases = [
            ("young log", ready_rows(coverage=10), False, False),
            ("few sessions", ready_rows(sessions=19), False, False),
            ("ready", ready_rows(), True, False),
            ("old log", ready_rows(coverage=95), True, True),
        ]
        for label, rows, usage, prune in cases:
            with self.subTest(label):
                # Given
                # rows from the table
                # When
                result = signals.gate(rows, NOW)
                # Then
                self.assertEqual(usage, result["usage_ready"])
                self.assertEqual(prune, result["prune_ready"])

    def test_one_old_row_is_not_enough_for_prune(self):
        # Given
        rows = [row(100 * DAY, "search", "list", session="s99")]
        # When
        result = signals.gate(rows, NOW)
        # Then
        self.assertEqual(100, result["coverage_days"])
        self.assertFalse(result["prune_ready"])
        self.assertFalse(result["usage_ready"])

    def test_prune_needs_sessions_and_days_in_the_window(self):
        cases = [
            ("enough", ready_rows(coverage=95), True),
            ("few sessions", ready_rows(coverage=95, sessions=19), False),
            ("few days", [row(95 * DAY, "search", "list", session="s99")] + [
                row(3600 + n, "search", "semantic", session="s%02d" % n) for n in range(20)], False),
        ]
        for label, rows, prune in cases:
            with self.subTest(label):
                # Given
                # rows from the table
                # When
                result = signals.gate(rows, NOW)
                # Then
                self.assertEqual(prune, result["prune_ready"])

    def test_usage_needs_distinct_days(self):
        # Given
        rows = [row(40 * DAY, "search", "list", session="s99")]
        rows += [row(3600 + n, "search", "semantic", session="s%02d" % n) for n in range(20)]
        # When
        result = signals.gate(rows, NOW)
        # Then
        self.assertEqual(1, result["usage_days"])
        self.assertFalse(result["usage_ready"])

    def test_future_rows_count_for_nothing(self):
        # Given
        rows = [row(-n * DAY, "search", "semantic", session="s%02d" % n) for n in range(1, 40)]
        # When
        result = signals.gate(rows, NOW)
        # Then
        self.assertEqual(0, result["coverage_days"])
        self.assertEqual(0, result["usage_sessions"])
        self.assertEqual(0, result["usage_days"])
        self.assertFalse(result["usage_ready"])
        self.assertFalse(result["prune_ready"])

    def test_hook_rows_are_not_usage_sessions(self):
        # Given
        rows = [row(3600 + n, "push", "session", actor="hook", session="h%02d" % n) for n in range(30)]
        rows.append(row(40 * DAY, "push", "session", actor="hook", session="h99"))
        # When
        result = signals.gate(rows, NOW)
        # Then
        self.assertEqual(0, result["usage_sessions"])
        self.assertFalse(result["usage_ready"])
        self.assertEqual(40, result["coverage_days"])


class ShortenTests(unittest.TestCase):
    def test_needs_no_log(self):
        # Given
        entries = [entry("long-one", description="x" * 301), entry("edge", description="x" * 300)]
        # When
        found = signals.candidates([], entries, NOW)
        # Then
        self.assertEqual(["shorten"], kinds_of(found))
        self.assertEqual("long_description", found[0]["reason"])
        self.assertEqual([{"slug": "long-one", "store": "private"}], found[0]["targets"])
        self.assertEqual(301, found[0]["signals"]["description_chars"])
        self.assertEqual(list(signals.SIGNAL_KEYS), list(found[0]["signals"]))
        self.assertEqual("none", found[0]["signals"]["similarity_method"])

    def test_archived_excluded_and_cap_and_order(self):
        # Given
        entries = [entry("old", description="x" * 400, status="archived")]
        entries += [entry("e%d" % n, description="x" * (310 + n)) for n in range(7)]
        # When
        found = signals.candidates([], entries, NOW)
        # Then
        self.assertEqual(["e6", "e5", "e4", "e3", "e2"], [item["targets"][0]["slug"] for item in found])

    def test_a_young_log_still_proposes_shorten_and_no_usage_kind(self):
        # Given
        rows = ready_rows(coverage=10) + pushes("quiet:p")
        entries = [entry("quiet", body_chars=2000, description="y" * 350)]
        # When
        found = signals.candidates(rows, entries, NOW)
        # Then
        self.assertEqual(["shorten"], kinds_of(found))

    def test_kinds_filter(self):
        # Given
        entries = [entry("long-one", description="x" * 350)]
        # When
        found = signals.candidates([], entries, NOW, kinds=["prune"])
        # Then
        self.assertEqual([], found)


class PushedNotOpenedTests(unittest.TestCase):
    def setUp(self):
        self.rows = ready_rows()

    def test_private_entry_gets_retag_and_rewrite(self):
        # Given
        entries = [entry("quiet", body_chars=2000)]
        rows = self.rows + pushes("quiet:p")
        # When
        found = signals.candidates(rows, entries, NOW)
        # Then
        self.assertEqual(["retag", "rewrite"], kinds_of(found))
        for item in found:
            self.assertEqual("pushed_not_opened", item["reason"])
            self.assertEqual(10, item["signals"]["pushes"])
            self.assertEqual(5, item["signals"]["push_sessions"])
            self.assertEqual(0, item["signals"]["opens"])
            self.assertEqual(30, item["signals"]["window_days"])
        self.assertEqual("none", found[0]["signals"]["similarity_method"])

    def test_public_entries(self):
        # Given
        entries = [entry("short-pub", "public"), entry("long-pub", "public", body_chars=1500)]
        rows = self.rows + pushes("short-pub") + pushes("long-pub")
        # When
        found = signals.candidates(rows, entries, NOW)
        # Then
        self.assertEqual([("rewrite", "long-pub")], [(i["kind"], i["targets"][0]["slug"]) for i in found])

    def test_negative_table(self):
        cases = [
            ("critical", [entry("quiet", critical=True, body_chars=2000)], pushes("quiet:p")),
            ("repush", [entry("quiet", body_chars=2000)], pushes("quiet:p", kind="repush")),
            ("too few pushes", [entry("quiet", body_chars=2000)], pushes("quiet:p", count=9)),
            ("too few sessions", [entry("quiet", body_chars=2000)], pushes("quiet:p", sessions=4)),
            ("dash session", [entry("quiet", body_chars=2000)],
             [dict(item, session="-") for item in pushes("quiet:p")]),
            ("hook actor", [entry("quiet", body_chars=2000)],
             [dict(item, actor="hook") for item in pushes("quiet:p")]),
            ("opened", [entry("quiet", body_chars=2000)],
             pushes("quiet:p") + [row(7000, "open", "full", session="p00", slugs=["quiet:p"])]),
            ("wrong store token", [entry("quiet", body_chars=2000)], pushes("quiet")),
        ]
        for label, entries, extra in cases:
            with self.subTest(label):
                # Given
                rows = self.rows + extra
                # When
                found = signals.candidates(rows, entries, NOW)
                # Then
                self.assertEqual([], found)

    def test_open_outside_join_window_does_not_count(self):
        # Given
        entries = [entry("quiet", body_chars=2000)]
        late = row(1000, "open", "full", session="p00", slugs=["quiet:p"])
        rows = self.rows + pushes("quiet:p", count=20) + [late]
        # When
        found = signals.candidates(rows, entries, NOW)
        # Then
        self.assertEqual(["retag", "rewrite"], kinds_of(found))
        self.assertEqual(0, found[0]["signals"]["opens"])

    def test_one_open_in_twenty_still_qualifies(self):
        # Given
        entries = [entry("quiet")]
        opened = row(7100, "open", "full", session="p00", slugs=["quiet:p"])
        rows = self.rows + pushes("quiet:p", count=20, sessions=20) + [opened]
        # When
        found = signals.candidates(rows, entries, NOW)
        # Then
        self.assertEqual(["retag"], kinds_of(found))
        self.assertEqual(1, found[0]["signals"]["opens"])

    def test_usage_gate_blocks(self):
        # Given
        entries = [entry("quiet", body_chars=2000)]
        rows = ready_rows(coverage=10) + pushes("quiet:p")
        # When
        found = signals.candidates(rows, entries, NOW)
        # Then
        self.assertEqual([], found)


class QueryTests(unittest.TestCase):
    def setUp(self):
        self.rows = ready_rows()
        self.pod = entry("pod-restart-notes", description="how to handle kubernetes pod restart loops")

    def misses(self, text, count=3, sessions=2, event="search", kind="fts", status="empty"):
        return [row(5000 + n * 60, event, kind, status=status, session="q%d" % (n % sessions), detail=text)
                for n in range(count)]

    def test_zero_result_retags_private_entry(self):
        # Given
        rows = self.rows + self.misses("Kubernetes   pod RESTART")
        # When
        found = signals.candidates(rows, [self.pod], NOW)
        # Then
        self.assertEqual(["retag"], kinds_of(found))
        item = found[0]
        self.assertEqual("zero_result_query", item["reason"])
        self.assertEqual([{"text": "kubernetes pod restart", "count": 3}], item["queries"])
        self.assertEqual(3, item["signals"]["searches_empty"])
        self.assertEqual(2, item["signals"]["query_sessions"])
        self.assertEqual("words", item["signals"]["similarity_method"])
        self.assertEqual(1.0, item["signals"]["overlap"])

    def test_missed_open_retags(self):
        # Given
        rows = self.rows + self.misses("pod restart notes", count=2, event="open", kind="full")
        # When
        found = signals.candidates(rows, [self.pod], NOW)
        # Then
        self.assertEqual(["retag"], kinds_of(found))
        self.assertEqual("missed_open", found[0]["reason"])

    def test_public_target_never_query_retagged(self):
        # Given
        public = dict(self.pod, store="public")
        rows = self.rows + self.misses("kubernetes pod restart")
        # When
        found = signals.candidates(rows, [public], NOW)
        # Then
        self.assertEqual([], found)

    def test_not_a_miss_table(self):
        cases = [
            ("semantic ok-0 rows", self.misses("kubernetes pod restart", kind="semantic", status="ok")),
            ("hybrid rows", self.misses("kubernetes pod restart", kind="hybrid", status="ok")),
            ("list rows", self.misses("kubernetes pod restart", kind="list")),
            ("hook actor", [dict(item, actor="hook") for item in self.misses("kubernetes pod restart")]),
            ("hits", self.misses("kubernetes pod restart", status="ok")),
            ("below count", self.misses("kubernetes pod restart", count=2)),
            ("one session", self.misses("kubernetes pod restart", sessions=1)),
            ("one missed open", self.misses("pod restart", count=1, event="open", kind="full")),
            ("old", [dict(item, ts=row(40 * DAY, "search", "fts")["ts"]) for item in self.misses("kubernetes pod restart")]),
        ]
        for label, extra in cases:
            with self.subTest(label):
                # Given
                rows = self.rows + extra
                # When
                found = signals.candidates(rows, [self.pod], NOW)
                # Then
                self.assertEqual([], found)

    def test_dash_session_counts_search_not_session(self):
        # Given
        rows = self.rows + self.misses("kubernetes pod restart", sessions=1)
        rows = [dict(item, session="-") if item["event"] == "search" and item["detail"] else item for item in rows]
        # When
        found = signals.candidates(rows, [self.pod], NOW)
        # Then
        self.assertEqual([], found)

    def test_embedding_path(self):
        # Given
        rows = self.rows + self.misses("totally different words")
        near = {"queries": {"totally different words": [("pod-restart-notes", "private", 0.7)]}}
        far = {"queries": {"totally different words": [("pod-restart-notes", "private", 0.59)]}}
        # When
        hit = signals.candidates(rows, [self.pod], NOW, similarity=near)
        miss = signals.candidates(rows, [self.pod], NOW, similarity=far)
        words = signals.candidates(rows, [self.pod], NOW)
        # Then
        self.assertEqual(["retag"], kinds_of(hit))
        self.assertEqual("embedding", hit[0]["signals"]["similarity_method"])
        self.assertEqual(0.7, hit[0]["signals"]["overlap"])
        self.assertEqual(["gap"], kinds_of(miss))
        self.assertEqual("embedding", miss[0]["signals"]["similarity_method"])
        self.assertEqual(["gap"], kinds_of(words))

    def test_a_query_the_backend_never_saw_is_no_gap(self):
        # Given
        rows = self.rows + self.misses("quantum widget calibration")
        unseen = {"queries": {"another sent query": []}}
        seen = {"queries": {"quantum widget calibration": []}}
        # When
        dropped = signals.candidates(rows, [self.pod], NOW, similarity=unseen)
        kept = signals.candidates(rows, [self.pod], NOW, similarity=seen)
        # Then
        self.assertEqual([], dropped)
        self.assertEqual(["gap"], kinds_of(kept))

    def test_gap_when_nothing_matches(self):
        # Given
        rows = self.rows + self.misses("Quantum   Widget calibration")
        # When
        found = signals.candidates(rows, [self.pod], NOW)
        # Then
        self.assertEqual(["gap"], kinds_of(found))
        item = found[0]
        self.assertEqual("zero_result_query", item["reason"])
        self.assertEqual("quantum widget calibration", item["query"])
        self.assertEqual([], item["targets"])
        self.assertEqual([], item["queries"])
        self.assertEqual(3, item["signals"]["searches_empty"])

    def test_gap_for_missed_open_and_query_length(self):
        # Given
        long_text = "word " * 60
        rows = self.rows + self.misses("ghost-slug-name", count=2, event="open", kind="full")
        rows += self.misses(long_text)
        # When
        found = signals.candidates(rows, [self.pod], NOW, kinds=["gap"])
        # Then
        self.assertEqual(["gap", "gap"], kinds_of(found))
        self.assertEqual({"missed_open", "zero_result_query"}, set(item["reason"] for item in found))
        for item in found:
            self.assertLessEqual(len(item["query"]), 120)

    def test_gap_matches_public_entry_too(self):
        # Given
        public = dict(self.pod, store="public")
        rows = self.rows + self.misses("kubernetes pod restart")
        # When
        found = signals.candidates(rows, [public], NOW, kinds=["gap"])
        # Then
        self.assertEqual([], found)

    def test_repeated_queries_lists_texts(self):
        # Given
        rows = self.rows + self.misses("Alpha  Beta") + self.misses("rare", count=1)
        # When
        found = signals.repeated_queries(rows, NOW)
        # Then
        self.assertEqual(["alpha beta"], found)

    def test_gap_needs_usage_gate(self):
        # Given
        rows = ready_rows(coverage=10) + self.misses("quantum widget")
        # When
        found = signals.candidates(rows, [self.pod], NOW)
        # Then
        self.assertEqual([], found)


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.rows = ready_rows()
        self.a = entry("deploy-checklist", description="steps to deploy the service safely", date="2026-01-01")
        self.b = entry("deploy-steps", description="steps to deploy the service carefully", date="2026-02-01")

    def co_opens(self, first, second, sessions=3, only_first=0):
        out = []
        for number in range(sessions):
            out.append(row(4000 + number, "open", "full", session="c%d" % number, slugs=[first, second]))
        for number in range(only_first):
            out.append(row(4000 + number, "open", "full", session="d%d" % number, slugs=[first]))
        return out

    def test_words_path(self):
        # Given
        rows = self.rows + self.co_opens("deploy-checklist:p", "deploy-steps:p")
        # When
        found = signals.candidates(rows, [self.a, self.b], NOW)
        # Then
        self.assertEqual(["merge"], kinds_of(found))
        item = found[0]
        self.assertEqual("co_opened_similar", item["reason"])
        self.assertEqual([{"slug": "deploy-checklist", "store": "private"},
                          {"slug": "deploy-steps", "store": "private"}], item["targets"])
        self.assertEqual(3, item["signals"]["co_open_sessions"])
        self.assertEqual("words", item["signals"]["similarity_method"])
        self.assertGreaterEqual(item["signals"]["overlap"], signals.MERGE_MIN_OVERLAP)

    def test_keep_is_the_more_opened_then_older(self):
        # Given
        rows = self.rows + self.co_opens("deploy-steps:p", "deploy-checklist:p", only_first=1)
        # When
        found = signals.candidates(rows, [self.a, self.b], NOW)
        # Then
        self.assertEqual("deploy-steps", found[0]["targets"][0]["slug"])
        # Given
        rows = self.rows + self.co_opens("deploy-steps:p", "deploy-checklist:p")
        # When
        found = signals.candidates(rows, [self.a, self.b], NOW)
        # Then
        self.assertEqual("deploy-checklist", found[0]["targets"][0]["slug"])

    def test_negative_table(self):
        unrelated = entry("garden-notes", description="tomatoes and compost schedule")
        cases = [
            ("two sessions", [self.a, self.b], self.co_opens("deploy-checklist:p", "deploy-steps:p", sessions=2)),
            ("low share", [self.a, self.b],
             self.co_opens("deploy-checklist:p", "deploy-steps:p")
             + [row(4000, "open", "full", session="z%d" % n, slugs=["deploy-steps:p"]) for n in range(3)]
             + [row(4000, "open", "full", session="y%d" % n, slugs=["deploy-checklist:p"]) for n in range(3)]),
            ("low overlap", [self.a, unrelated], self.co_opens("deploy-checklist:p", "garden-notes:p")),
            ("dash session", [self.a, self.b],
             [dict(item, session="-") for item in self.co_opens("deploy-checklist:p", "deploy-steps:p")]),
            ("hook actor", [self.a, self.b],
             [dict(item, actor="hook") for item in self.co_opens("deploy-checklist:p", "deploy-steps:p")]),
            ("retire critical", [self.a, dict(self.b, critical=True, date="2026-03-01")],
             self.co_opens("deploy-checklist:p", "deploy-steps:p")),
        ]
        for label, entries, extra in cases:
            with self.subTest(label):
                # Given
                rows = self.rows + extra
                # When
                found = signals.candidates(rows, entries, NOW, kinds=["merge"])
                # Then
                self.assertEqual([], found)

    def test_public_and_private_pair_never_merged(self):
        # Given
        public = dict(self.a, store="public")
        private = self.b
        for opened in ("deploy-checklist", "deploy-steps"):
            with self.subTest(opened):
                rows = self.rows + self.co_opens(opened, "deploy-steps:p" if opened == "deploy-checklist" else "deploy-checklist")
                # When
                found = signals.candidates(rows, [public, private], NOW, kinds=["merge"])
                # Then
                self.assertEqual([], found)

    def test_two_public_entries_merge(self):
        # Given
        first = dict(self.a, store="public")
        second = dict(self.b, store="public")
        rows = self.rows + self.co_opens("deploy-checklist", "deploy-steps")
        # When
        found = signals.candidates(rows, [first, second], NOW, kinds=["merge"])
        # Then
        self.assertEqual(["merge"], kinds_of(found))
        self.assertEqual("public", found[0]["targets"][1]["store"])

    def test_embedding_path(self):
        # Given
        unrelated = entry("garden-notes", description="tomatoes and compost schedule")
        rows = self.rows + self.co_opens("deploy-checklist:p", "garden-notes:p")
        key = ("deploy-checklist", "private", "garden-notes", "private")
        # When
        hit = signals.candidates(rows, [self.a, unrelated], NOW, similarity={"pairs": {key: 0.86}})
        near = signals.candidates(rows, [self.a, unrelated], NOW, similarity={"pairs": {key: 0.84}})
        none = signals.candidates(rows, [self.a, unrelated], NOW, similarity={"pairs": {}})
        # Then
        self.assertEqual(["merge"], kinds_of(hit))
        self.assertEqual("embedding", hit[0]["signals"]["similarity_method"])
        self.assertEqual(0.86, hit[0]["signals"]["overlap"])
        self.assertEqual([], near)
        self.assertEqual([], none)

    def test_embedding_ignores_word_overlap(self):
        # Given
        rows = self.rows + self.co_opens("deploy-checklist:p", "deploy-steps:p")
        # When
        found = signals.candidates(rows, [self.a, self.b], NOW, similarity={"pairs": {}})
        # Then
        self.assertEqual([], found)


class PruneTests(unittest.TestCase):
    def setUp(self):
        self.rows = ready_rows(coverage=100)
        self.old = entry("2026-01-05-old-note", type="project", date="2026-01-05")

    def test_prune_candidate(self):
        # When
        found = signals.candidates(self.rows, [self.old], NOW)
        # Then
        self.assertEqual(["prune"], kinds_of(found))
        self.assertEqual("never_surfaced", found[0]["reason"])
        self.assertEqual(90, found[0]["signals"]["window_days"])
        self.assertEqual(100, found[0]["signals"]["coverage_days"])

    def test_slug_date_prefix_dates_an_entry(self):
        # Given
        dated_by_name = dict(self.old, date="")
        # When
        found = signals.candidates(self.rows, [dated_by_name], NOW, kinds=["prune"])
        # Then
        self.assertEqual(["prune"], kinds_of(found))

    def test_negative_table(self):
        cases = [
            ("undated", dict(self.old, date="", name="old-note", slug="old-note")),
            ("bad date", dict(self.old, date="2026-13-45", name="old-note", slug="old-note")),
            ("critical", dict(self.old, critical=True)),
            ("user type", dict(self.old, type="user")),
            ("plan type", dict(self.old, type="plan")),
            ("archived", dict(self.old, status="archived")),
            ("too young", dict(self.old, date="2026-10-01", name="x", slug="x")),
        ]
        for label, target in cases:
            with self.subTest(label):
                # Given
                # target from the table
                # When
                found = signals.candidates(self.rows, [target], NOW, kinds=["prune"])
                # Then
                self.assertEqual([], found)

    def test_surfaced_entries_are_kept(self):
        # Given
        for extra in (
            row(20 * DAY, "push", "session", actor="hook", slugs=["2026-01-05-old-note:p"]),
            row(20 * DAY, "open", "full", slugs=["2026-01-05-old-note:p"]),
            row(20 * DAY, "search", "fts", slugs=["2026-01-05-old-note:p"], n=1),
        ):
            # When
            found = signals.candidates(self.rows + [extra], [self.old], NOW, kinds=["prune"])
            # Then
            self.assertEqual([], found)

    def test_surfacing_in_the_other_store_does_not_protect(self):
        # Given
        rows = self.rows + [row(20 * DAY, "open", "full", slugs=["2026-01-05-old-note"])]
        # When
        found = signals.candidates(rows, [self.old], NOW, kinds=["prune"])
        # Then
        self.assertEqual(["prune"], kinds_of(found))

    def test_surfaced_long_ago_is_still_never_surfaced(self):
        # Given
        rows = self.rows + [row(95 * DAY, "open", "full", slugs=["2026-01-05-old-note:p"])]
        # When
        found = signals.candidates(rows, [self.old], NOW, kinds=["prune"])
        # Then
        self.assertEqual(["prune"], kinds_of(found))

    def test_coverage_gate(self):
        # Given
        rows = ready_rows(coverage=60)
        # When
        found = signals.candidates(rows, [self.old], NOW)
        # Then
        self.assertEqual([], found)

    def test_cap_is_ten(self):
        # Given
        entries = [dict(self.old, slug="n%02d" % n, name="2026-01-05-n%02d" % n) for n in range(12)]
        # When
        found = signals.candidates(self.rows, entries, NOW)
        # Then
        self.assertEqual(10, len(found))


class OrderTests(unittest.TestCase):
    def test_kind_order_and_determinism(self):
        # Given
        rows = ready_rows(coverage=100)
        rows += pushes("quiet:p")
        rows += [row(5000 + n * 60, "search", "fts", status="empty", session="q%d" % (n % 2), detail="orbit zebra")
                 for n in range(3)]
        entries = [
            entry("quiet", body_chars=2000, description="y" * 350),
            entry("2026-01-05-old-note", type="project", date="2026-01-05"),
        ]
        # When
        first = signals.candidates(rows, entries, NOW)
        shuffled = list(rows)
        random.Random(3).shuffle(shuffled)
        second = signals.candidates(shuffled, list(reversed(entries)), NOW)
        # Then
        self.assertEqual(["shorten", "retag", "rewrite", "prune", "gap"], kinds_of(first))
        self.assertEqual(first, second)
        for item in first:
            self.assertEqual(set(signals.SIGNAL_KEYS), set(item["signals"]))
            self.assertNotIn("_strength", item)
            self.assertIn(item["reason"], signals.REASONS)

    def test_retag_cap(self):
        # Given
        rows = ready_rows()
        entries = []
        for number in range(7):
            rows += pushes("e%d:p" % number, count=10 + number)
            entries.append(entry("e%d" % number))
        # When
        found = signals.candidates(rows, entries, NOW, kinds=["retag"])
        # Then
        self.assertEqual(["e6", "e5", "e4", "e3", "e2"], [item["targets"][0]["slug"] for item in found])


class ConstantTests(unittest.TestCase):
    def test_description_cap_is_pinned(self):
        # Given
        with open(os.path.join(KB, "audit-kb.sh"), encoding="utf-8") as handle:
            found = re.search(r"^MAX_DESC_CHARS=([0-9]+)", handle.read(), re.M)
        # When
        audit = int(found.group(1))
        # Then
        self.assertEqual(300, audit)
        self.assertEqual(audit, review.MAX_DESCRIPTION)
        self.assertEqual(audit, signals.SHORT_DESCRIPTION_MAX)
        self.assertLess(signals.SHORTEN_TARGET_CHARS, audit)

    def test_constants(self):
        # Given
        # module constants
        # When
        names = (signals.KINDS, signals.REASONS, signals.SIGNAL_KEYS)
        # Then
        self.assertEqual(("shorten", "retag", "rewrite", "merge", "prune", "gap"), names[0])
        self.assertEqual(6, len(names[1]))
        self.assertEqual(11, len(names[2]))
        self.assertEqual("similarity_method", names[2][-1])
        self.assertEqual(0.85, signals.MERGE_MIN_COSINE)
        self.assertEqual(0.6, signals.RETAG_MATCH_COSINE)
        self.assertEqual(1500, signals.REWRITE_MIN_BODY_CHARS)
        self.assertEqual(30, signals.USAGE_MIN_COVERAGE_DAYS)
        self.assertEqual(("feedback", "project", "knowledge", "reference"), signals.PRUNE_TYPES)


if __name__ == "__main__":
    unittest.main()
