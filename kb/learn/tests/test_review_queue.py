"""Tests for the review queue export (review_queue.py). Run: python3 -I kb/learn/tests/test_review_queue.py

Everything runs in temp dirs: learn state, KB, HOME, XDG_STATE_HOME and the events log, so the monitor dir the
export writes to is a temp dir. No model, no real state.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
LEARN = os.path.dirname(HERE)
KB = os.path.dirname(LEARN)
sys.path.insert(0, LEARN)
sys.path.insert(0, KB)

import curate  # noqa: E402
import decide  # noqa: E402
import review  # noqa: E402
import review_queue as queue_mod  # noqa: E402

SESSION = "bbbb2222-0000-4000-8000-000000000002"
BATCH = "m3f9a01b"
NOW = 1767225600 + 45 * 86400

ENTRY = (
    "---\n"
    "name: {slug}\n"
    "description: {description}\n"
    "type: feedback\n"
    "tags: [{tags}]\n"
    "status: active\n"
    "---\n"
    "\n"
    "Body line one.\n"
)


def entry_bytes(slug, description="A plain description of the rule", tags="alpha, beta"):
    return ENTRY.format(slug=slug, description=description, tags=tags).encode("utf-8")


def read(path):
    with open(path, "rb") as fh:
        return fh.read()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def signals_for(**over):
    values = {"window_days": 30, "coverage_days": 40, "pushes": 5, "push_sessions": 3, "opens": 0,
              "co_open_sessions": 0, "searches_empty": 0, "query_sessions": 0, "description_chars": 250,
              "overlap": 0.0, "similarity_method": "none"}
    values.update(over)
    return values


def session_proposal(**over):
    base = {
        "type": "feedback", "title": "Run the formatter before each commit", "slug": "run-formatter",
        "description": "When committing code in a repo that has a formatter",
        "why": "The person fixed formatting by hand several times.",
        "how_to_apply": "Run the formatter and stage its changes before each commit.",
        "suggested_store": "private", "evidence": [{"turn": 1, "idx": 0, "quote": "always run the formatter"}],
        "kind": "new", "existing_slug": None, "existing_store": None, "dup_suspect": False,
        "dedupe_note": None, "leak_flag": False, "leak_reasons": [],
    }
    base.update(over)
    return base


class QueueCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="kb-queue-")
        self.addCleanup(self.tmp.cleanup)
        root = self.tmp.name
        self.batches = 0
        self.state = os.path.join(root, "state")
        os.mkdir(self.state, 0o700)
        self.kb = os.path.join(root, "kb")
        os.makedirs(os.path.join(self.kb, "entries", "rules"))
        os.makedirs(os.path.join(self.kb, "private", "rules"))
        self.monitor = os.path.join(root, "xdg", "mnemosyne", "monitor")
        self.environ = {"HOME": os.path.join(root, "home"), "XDG_STATE_HOME": os.path.join(root, "xdg"),
                        "KB_EVENTS_LOG": os.path.join(self.monitor, "events.log")}

    def path(self, store, slug):
        return os.path.join(self.kb, "entries" if store == "public" else "private", "rules", slug + ".md")

    def add(self, store, slug, data=None):
        with open(self.path(store, slug), "wb") as fh:
            fh.write(data if data is not None else entry_bytes(slug))
        return self.path(store, slug)

    def target(self, store, slug):
        return {"slug": slug, "store": store, "sha256": curate.file_sha256(self.path(store, slug)),
                "rel": "rules/%s.md" % slug}

    def stage_session(self, *proposals):
        review.stage(self.state, SESSION, list(proposals), "sonnet")

    def stage_upkeep(self, kind, targets, change, reason="long_description", **over):
        record = {"kind": kind, "targets": targets, "reason": reason, "signals": signals_for(), "change": change,
                  "note": "", "leak_flag": False, "leak_reasons": [], "private_input": False,
                  "model": "" if kind == "gap" else "sonnet", "batch": BATCH, "created_at": "2026-03-04T10:00:00Z"}
        record.update(over)
        self.batches += 1
        record["batch"] = "m%07x" % (0x3f9a01b + self.batches)
        with review.review_lock(self.state):
            return curate.stage_batch(self.state, [record])[0]

    def write_events(self, *epochs):
        os.makedirs(self.monitor, mode=0o700, exist_ok=True)
        lines = []
        for epoch in epochs:
            stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))
            lines.append("\t".join((stamp, "1", "search", "-", "agent", "-", "-", "-", "-", "ok", "1", "1", "-", "-")))
        with open(self.environ["KB_EVENTS_LOG"], "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    def build(self):
        return queue_mod.build(self.state, self.kb, now=NOW, environ=self.environ)

    def by_id(self, queue):
        return {item["id"]: item for item in queue["items"]}


class ItemTest(QueueCase):
    def test_session_new_and_update_items_carry_text_flags_and_hashes(self):
        # Given
        existing = self.add("public", "run-formatter-old")
        self.stage_session(
            session_proposal(),
            session_proposal(kind="update", existing_slug="run-formatter-old", existing_store="public",
                             slug="run-formatter-old", suggested_store="public", dup_suspect=True))
        sid = SESSION[:8]

        # When
        queue = self.build()

        # Then
        items = self.by_id(queue)
        new, update = items[sid + "-1"], items[sid + "-2"]
        self.assertEqual((queue["version"], queue["waiting"], queue["filtered"], queue["invalid"]), (1, 2, 0, 0))
        self.assertEqual((new["source"], new["kind"], new["store"], new["verdict"]), ("session", "new", "private", "unjudged"))
        self.assertEqual([f["name"] for f in new["change"]["fields"]], ["title", "description", "why", "how_to_apply"])
        self.assertEqual(new["flags"], [])
        self.assertEqual(new["evidence"], [{"turn": 1, "quote": "always run the formatter"}])
        self.assertEqual(new["targets"], [{"slug": "run-formatter", "private": True}])
        self.assertEqual(update["kind"], "update")
        self.assertEqual([f["name"] for f in update["change"]["fields"]], ["why", "how_to_apply"])
        self.assertEqual(update["flags"], ["dup_suspect", "needs_terminal"])
        self.assertEqual(update["targets"], [{"slug": "run-formatter-old", "private": False}])
        with open(os.path.join(self.state, "proposals", SESSION, "1.json"), "rb") as fh:
            self.assertEqual(new["hash"], sha(fh.read()))
        with open(os.path.join(self.state, "proposals", SESSION, "2.json"), "rb") as fh:
            record_bytes = fh.read()
        self.assertEqual(update["hash"], sha(record_bytes + sha(read(existing)).encode()))

    def test_judge_verdicts_drops_and_leaks(self):
        # Given
        self.stage_session(session_proposal(), session_proposal(slug="two"), session_proposal(slug="three"))
        created = decide.scan_staged(self.state)[0].record["created_at"]
        sid = SESSION[:8]

        def rec(verdict, leak=False):
            return {"created_at": created, "verdict": verdict, "reason": "ok" if verdict != "drop" else "one_off",
                    "ref_slug": None, "note": "fine", "confidence": "high", "leak": leak,
                    "revision": None, "model": "haiku", "judged_at": created, "attempts": 1}
        judge_records = {sid + "-1": rec("keep", True), sid + "-2": rec("drop")}
        with mock.patch.object(decide, "read_judgments", lambda state, quiet=False: (judge_records, None)):
            # When
            queue = self.build()

        # Then
        items = self.by_id(queue)
        self.assertEqual(queue["filtered"], 1)
        self.assertEqual(queue["waiting"], 2)
        self.assertNotIn(sid + "-2", items)
        self.assertEqual((items[sid + "-1"]["verdict"], items[sid + "-1"]["flags"]), ("keep", ["judge_leak"]))
        self.assertEqual(items[sid + "-1"]["reason"], "ok")
        self.assertTrue(items[sid + "-1"]["reason_text"])
        self.assertEqual(items[sid + "-3"]["verdict"], "unjudged")

    def test_upkeep_shorten_has_before_after_numbers_and_current_hash(self):
        # Given
        path = self.add("private", "one", entry_bytes("one", "A long description that is shorter soon"))
        target = self.target("private", "one")
        cid = self.stage_upkeep("shorten", [target], {"description": "Short."})
        record_path = os.path.join(self.state, "curation", "m%07x" % (0x3f9a01b + 1), "1.json")

        # When
        item = self.by_id(self.build())[cid]

        # Then
        self.assertEqual((item["source"], item["kind"], item["store"], item["verdict"]), ("monitor", "shorten", "private", None))
        self.assertEqual(item["change"]["fields"], [{"name": "description",
                                                     "before": "A long description that is shorter soon", "after": "Short."}])
        self.assertEqual(item["numbers"]["description_chars"], 250)
        self.assertNotIn("similarity_method", item["numbers"])
        self.assertEqual(item["flags"], [])
        self.assertEqual(item["reason_text"], decide.REASON_TEXT["long_description"])
        with open(record_path, "rb") as fh:
            record_bytes = fh.read()
        self.assertEqual(item["hash"], queue_mod.item_hash(record_bytes, [sha(read(path))]))
        self.assertEqual(item["hash"], sha(record_bytes + sha(read(path)).encode()))

    def test_hash_changes_when_the_target_file_changes_and_flags_the_entry(self):
        # Given
        path = self.add("private", "one")
        cid = self.stage_upkeep("shorten", [self.target("private", "one")], {"description": "Short."})
        before = self.by_id(self.build())[cid]
        with open(path, "ab") as fh:
            fh.write(b"A new line.\n")

        # When
        after = self.by_id(self.build())[cid]

        # Then
        self.assertNotEqual(before["hash"], after["hash"])
        self.assertNotIn("entry_changed", before["flags"])
        self.assertIn("entry_changed", after["flags"])

    def test_a_missing_target_hashes_as_zeros(self):
        # Given
        path = self.add("private", "one")
        target = self.target("private", "one")
        cid = self.stage_upkeep("shorten", [target], {"description": "Short."})
        os.remove(path)
        record_path = os.path.join(self.state, "curation", "m%07x" % (0x3f9a01b + 1), "1.json")

        # When
        item = self.by_id(self.build())[cid]

        # Then
        with open(record_path, "rb") as fh:
            self.assertEqual(item["hash"], sha(fh.read() + b"0" * 64))
        self.assertIn("entry_changed", item["flags"])

    def test_retag_flags_a_tag_the_store_does_not_use(self):
        # Given
        self.add("private", "one")
        self.add("private", "two", entry_bytes("two", tags="gamma"))
        cid = self.stage_upkeep("retag", [self.target("private", "one")], {"tags_add": ["gamma", "fresh"], "tags_remove": ["beta"]},
                                reason="missed_open")

        # When
        item = self.by_id(self.build())[cid]

        # Then
        self.assertEqual(item["change"]["fields"], [{"name": "tags", "before": "alpha, beta", "after": "alpha, gamma, fresh"}])
        self.assertIn("new_tag", item["flags"])

    def test_prune_with_salvage_lists_the_additions_first_and_the_archive_move(self):
        # Given
        self.add("private", "old")
        self.add("private", "keeper")
        salvage = [dict(self.target("private", "keeper"), addition="A fact worth keeping.")]
        cid = self.stage_upkeep("prune", [self.target("private", "old")], {"salvage": salvage}, reason="never_surfaced")

        # When
        item = self.by_id(self.build())[cid]

        # Then
        diff = item["change"]["diff"]
        self.assertIn("+A fact worth keeping.", [line for line in diff if "A fact worth keeping." in line])
        self.assertEqual(diff[-1], "rename rules/old.md -> archive/rules/old.md")
        first_plus = next(i for i, line in enumerate(diff) if "A fact worth keeping." in line)
        self.assertLess(first_plus, len(diff) - 1)
        self.assertFalse(item["change"]["diff_truncated"])
        self.assertEqual(item["store"], "private")
        self.assertNotIn("needs_terminal", item["flags"])

    def test_public_target_and_leak_flag_need_a_terminal_and_gap_has_a_query_field(self):
        # Given
        self.add("public", "pub")
        pub = self.stage_upkeep("shorten", [self.target("public", "pub")], {"description": "Short."})
        gap = self.stage_upkeep("gap", [], {"query": "how to rotate keys", "searches": 4, "sessions": 2},
                                reason="zero_result_query", leak_flag=True, leak_reasons=["pattern"])
        self.assertNotEqual(pub, gap)

        # When
        items = self.by_id(self.build())

        # Then
        self.assertEqual((items[pub]["store"], items[pub]["flags"]), ("public", ["needs_terminal"]))
        self.assertEqual(items[gap]["flags"], ["leak", "needs_terminal"])
        self.assertEqual(items[gap]["change"]["fields"][0]["after"], "how to rotate keys")
        self.assertEqual(items[gap]["targets"], [])

    def test_mark_stale_comes_from_the_marks_stale_file(self):
        # Given
        self.add("private", "one")
        cid = self.stage_upkeep("shorten", [self.target("private", "one")], {"description": "Short."})
        path = os.path.join(self.state, "marks-stale.json")

        # When
        results = []
        for text in ("[%s]" % json.dumps(cid), json.dumps({"x": cid}), "[1]", "not json"):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            results.append("mark_stale" in self.by_id(self.build())[cid]["flags"])

        # Then
        self.assertEqual(results, [True, False, False, False])

    def test_invalid_staged_files_are_counted_not_listed(self):
        # Given
        self.stage_session(session_proposal())
        with open(os.path.join(self.state, "proposals", SESSION, "2.json"), "w", encoding="utf-8") as fh:
            fh.write("{}")

        # When
        queue = self.build()

        # Then
        self.assertEqual((queue["waiting"], queue["invalid"], len(queue["items"])), (1, 1, 1))

    def test_no_command_string_in_the_output(self):
        # Given
        self.add("private", "old")
        self.add("private", "keeper")
        self.stage_session(session_proposal())
        salvage = [dict(self.target("private", "keeper"), addition="A fact.")]
        self.stage_upkeep("prune", [self.target("private", "old")], {"salvage": salvage}, reason="never_surfaced")

        # When
        text = queue_mod._dump(self.build())

        # Then
        for needle in ("kb-learn review", "review accept", "review reject", "kb-learn accept", "$ "):
            self.assertNotIn(needle, text)


class HeaderTest(QueueCase):
    def test_coverage_ready_date_and_watcher(self):
        # Given
        self.write_events(NOW - 10 * 86400, NOW - 86400)

        # When
        with mock.patch.object(queue_mod.schedule, "marks_watcher_installed", lambda environ=None: True):
            queue = self.build()

        # Then
        self.assertEqual(queue["coverage_days"], 10)
        self.assertEqual(queue["upkeep_ready_on"], time.strftime(
            "%Y-%m-%d", time.gmtime((NOW // 86400 - 10 + 30) * 86400)))
        self.assertIs(queue["marks_watcher"], True)

    def test_no_events_gives_nulls_and_a_failing_watcher_check_gives_false(self):
        # Given
        def boom(environ=None):
            raise OSError("no")

        # When
        with mock.patch.object(queue_mod.schedule, "marks_watcher_installed", boom):
            queue = self.build()

        # Then
        self.assertEqual((queue["coverage_days"], queue["upkeep_ready_on"], queue["marks_watcher"]), (None, None, False))


class ContractTest(QueueCase):
    def test_every_item_passes_the_consumer_id_hash_and_enum_checks(self):
        # Given
        self.add("private", "old")
        self.add("public", "pub")
        self.stage_session(session_proposal())
        self.stage_upkeep("shorten", [self.target("public", "pub")], {"description": "Short."})
        self.stage_upkeep("prune", [self.target("private", "old")], {"salvage": []}, reason="never_surfaced")
        flag_words = {"needs_terminal", "leak", "judge_leak", "dup_suspect", "entry_changed", "new_tag", "mark_stale"}

        # When
        queue = self.build()

        # Then
        self.assertEqual(len(queue["items"]), 3)
        for item in queue["items"]:
            self.assertRegex(item["id"], r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,7}-[1-9][0-9]{0,5}$")
            self.assertRegex(item["hash"], r"^[0-9a-f]{64}$")
            self.assertIn(item["kind"], ("new", "update", "shorten", "retag", "rewrite", "merge", "prune", "gap"))
            self.assertIn(item["store"], ("public", "private"))
            self.assertTrue(set(item["flags"]) <= flag_words)
            self.assertLessEqual(len(item["numbers"]), queue_mod.MAX_NUMBERS)

    def test_upkeep_item_with_a_cut_diff_needs_the_terminal(self):
        # Given
        paragraph = "Alpha rule text. " * 40
        text = entry_bytes("long") + (paragraph + "\n").encode()
        self.add("private", "long", text)
        self.add("private", "short")
        long_id = self.stage_upkeep("rewrite", [self.target("private", "long")],
                                    {"description": "d2", "body": "Body line one.\n" + paragraph + "TAIL\n"})
        short_id = self.stage_upkeep("rewrite", [self.target("private", "short")],
                                     {"description": "d2", "body": "New body.\n"})

        # When
        items = self.by_id(self.build())

        # Then
        self.assertEqual(items[long_id]["flags"], ["needs_terminal"])
        self.assertTrue(items[long_id]["change"]["diff_truncated"])
        self.assertEqual(items[short_id]["flags"], [])
        self.assertFalse(items[short_id]["change"]["diff_truncated"])

    def test_session_item_with_cut_non_ascii_text_needs_a_terminal(self):
        # Given
        text = ("\u2192 \u201cquoted\u201d \u2014 \u00e9 \u00fc " * 200)[:1500]
        self.stage_session(session_proposal(why=text, how_to_apply=text, description="d" * 300),
                           session_proposal(slug="short-one"))
        sid = SESSION[:8]

        # When
        items = self.by_id(self.build())

        # Then
        self.assertEqual(items[sid + "-1"]["flags"], ["needs_terminal"])
        self.assertTrue(items[sid + "-1"]["change"]["diff_truncated"])
        self.assertEqual(items[sid + "-2"]["flags"], [])

    def test_long_diff_and_quotes_are_cut_to_the_caps(self):
        # Given
        body = ("Body line %d " + "x" * 300 + "\n")
        text = ENTRY.format(slug="big", description="d", tags="a").encode() + "".join(body % i for i in range(300)).encode()
        self.add("private", "big", text)
        cid = self.stage_upkeep("rewrite", [self.target("private", "big")], {"description": "d2", "body": "New body.\n"})
        quotes = [{"turn": n, "idx": n, "quote": "q" * 190} for n in range(1, 6)]
        self.stage_session(session_proposal(evidence=quotes))

        # When
        with mock.patch.object(queue_mod, "MAX_ITEM_BYTES", 10 ** 9):
            queue = self.build()

        # Then
        item = self.by_id(queue)[cid]
        self.assertEqual(len(item["change"]["diff"]), queue_mod.MAX_DIFF_LINES)
        self.assertTrue(item["change"]["diff_truncated"])
        self.assertEqual(max(len(line) for line in item["change"]["diff"]), queue_mod.MAX_DIFF_LINE)
        session = self.by_id(queue)[SESSION[:8] + "-1"]
        self.assertEqual(len(session["evidence"]), queue_mod.MAX_QUOTES)

    def test_over_the_cap_drops_diffs_then_quotes_then_items(self):
        # Given
        def item(n, diff, quotes):
            return {"id": "m%07d-%d" % (n, 1), "flags": [], "change": {"fields": [], "diff": diff, "diff_truncated": False},
                    "evidence": quotes}
        diff = ["+" + "d" * 150] * 100
        quotes = [{"turn": 1, "quote": "q" * 190}] * 5
        base = {"truncated": False, "items": [item(n, list(diff), list(quotes)) for n in range(40)]}

        # When
        with mock.patch.object(queue_mod, "MAX_ITEM_BYTES", 10 ** 9), mock.patch.object(queue_mod, "MAX_BYTES", 400000):
            out = queue_mod._fit(json.loads(json.dumps(base)))

        # Then
        self.assertTrue(out["truncated"])
        self.assertLessEqual(queue_mod._size(out), 400000)
        self.assertEqual(len(out["items"]), 40)
        self.assertEqual(len([i for i in out["items"] if i["evidence"]]), 40)
        emptied = [i for i in out["items"] if not i["change"]["diff"]]
        self.assertEqual(len(emptied), 18)
        self.assertEqual([i["change"]["diff_truncated"] for i in emptied], [True] * 18)

    def test_items_beyond_the_hundred_are_dropped_and_flagged(self):
        # Given
        base = {"truncated": False, "items": [
            {"id": "m%07d-1" % n, "change": {"fields": [], "diff": [], "diff_truncated": False}, "evidence": []}
            for n in range(130)]}

        # When
        out = queue_mod._fit(base)

        # Then
        self.assertEqual((len(out["items"]), out["truncated"]), (100, True))

    def test_one_item_over_8_kib_keeps_the_leading_diff_lines_that_fit(self):
        # Given
        diff = ["+" + "d" * 150] * 100
        item = {"id": "a-1", "change": {"fields": [], "diff": list(diff), "diff_truncated": False},
                "evidence": [{"turn": 1, "quote": "q" * 190}]}

        # When
        fits = queue_mod._shrink_item(item)

        # Then
        kept = item["change"]["diff"]
        self.assertTrue(fits)
        self.assertTrue(0 < len(kept) < len(diff))
        self.assertEqual(kept, diff[:len(kept)])
        self.assertTrue(item["change"]["diff_truncated"])
        self.assertLessEqual(queue_mod._size(item), queue_mod.MAX_ITEM_BYTES)
        one_more = dict(item, change=dict(item["change"], diff=diff[:len(kept) + 1]))
        self.assertGreater(queue_mod._size(one_more), queue_mod.MAX_ITEM_BYTES)
        self.assertEqual(len(item["evidence"]), 1)

    def test_one_item_drops_the_diff_then_quotes_when_the_header_does_not_fit(self):
        # Given
        item = {"id": "a-1", "change": {"fields": [], "diff": ["+" + "d" * 150] * 10, "diff_truncated": False},
                "evidence": [{"turn": 1, "quote": "q" * 190}] * 5}

        # When
        with mock.patch.object(queue_mod, "MAX_ITEM_BYTES", 600):
            fits = queue_mod._shrink_item(item)

        # Then
        self.assertTrue(fits)
        self.assertEqual((item["change"]["diff"], item["change"]["diff_truncated"]), ([], True))
        self.assertEqual(item["evidence"], [])

    def test_one_item_with_a_diff_that_fits_is_untouched(self):
        # Given
        item = {"id": "a-1", "change": {"fields": [], "diff": ["+x"], "diff_truncated": False}, "evidence": []}

        # When
        fits = queue_mod._shrink_item(item)

        # Then
        self.assertTrue(fits)
        self.assertEqual((item["change"]["diff"], item["change"]["diff_truncated"]), (["+x"], False))


class ExportTest(QueueCase):
    def test_export_writes_a_private_file_in_the_monitor_dir(self):
        # Given
        self.add("private", "one")
        self.stage_upkeep("shorten", [self.target("private", "one")], {"description": "Short."})

        # When
        wrote = queue_mod.export(self.state, self.kb, self.environ)

        # Then
        target = os.path.join(self.monitor, "review-queue.json")
        self.assertTrue(wrote)
        self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o600)
        with open(target, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual((data["version"], len(data["items"])), (1, 1))
        self.assertLessEqual(os.path.getsize(target), queue_mod.MAX_BYTES)

    def test_export_if_default_writes_only_for_the_default_state(self):
        # Given
        other = os.path.join(self.tmp.name, "other")
        os.mkdir(other)
        target = os.path.join(self.monitor, "review-queue.json")

        # When
        skipped = queue_mod.export_if_default(self.state, other, self.kb, self.environ)
        wrote_none = os.path.exists(target)
        written = queue_mod.export_if_default(self.state, self.state + os.sep, self.kb, self.environ)

        # Then
        self.assertFalse(skipped)
        self.assertFalse(wrote_none)
        self.assertTrue(written)
        self.assertTrue(os.path.exists(target))

    def test_export_never_raises_on_a_broken_state_dir(self):
        # Given
        gone = os.path.join(self.tmp.name, "gone")
        with open(gone, "w", encoding="utf-8") as fh:
            fh.write("a file, not a dir")

        # When
        results = [queue_mod.export(gone, self.kb, self.environ),
                   queue_mod.export(self.state, os.path.join(self.tmp.name, "no-kb"), {"HOME": "/nonexistent-home-dir"})]
        with mock.patch.object(queue_mod, "build", side_effect=RuntimeError("boom")):
            results.append(queue_mod.export(self.state, self.kb, self.environ))
        with mock.patch.object(queue_mod, "export", side_effect=RuntimeError("boom")):
            results.append(queue_mod.export_if_default(self.state, self.state, self.kb, self.environ))

        # Then
        self.assertEqual(results[2:], [False, False])
        self.assertEqual([type(r) for r in results], [bool] * 4)

    def test_export_refuses_a_path_inside_the_clone(self):
        # Given
        inside = {"KB_EVENTS_LOG": os.path.join(os.path.dirname(KB), "kb", "monitor-test", "events.log"),
                  "HOME": self.environ["HOME"]}

        # When
        wrote = queue_mod.export(self.state, self.kb, inside)

        # Then
        self.assertFalse(wrote)
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(inside["KB_EVENTS_LOG"]), "review-queue.json")))


class HashFunctionTest(unittest.TestCase):
    def test_item_hash_joins_target_hashes_with_newlines(self):
        # Given
        record = b'{"a":1}'
        shas = ["a" * 64, "b" * 64]

        # When
        value = queue_mod.item_hash(record, shas)

        # Then
        self.assertEqual(value, hashlib.sha256(record + ("a" * 64 + "\n" + "b" * 64).encode()).hexdigest())
        self.assertEqual(queue_mod.item_hash(record, []), hashlib.sha256(record).hexdigest())


if __name__ == "__main__":
    unittest.main()
