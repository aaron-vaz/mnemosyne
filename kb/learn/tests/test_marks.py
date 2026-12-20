"""Tests for the marks reader and applier. Run: python3 -I kb/learn/tests/test_marks.py

Everything runs in a temp state dir, a temp KB root with invented entries and a temp marks file. No real state.
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
LEARN = os.path.dirname(HERE)
sys.path.insert(0, LEARN)
sys.path.insert(0, HERE)

import curate  # noqa: E402
import decide  # noqa: E402
import marks  # noqa: E402
import review  # noqa: E402
import review_queue  # noqa: E402
from test_decide import DecideCase  # noqa: E402
from test_review import proposal  # noqa: E402
from test_decide_upkeep import BATCH, UpkeepCase, entry_bytes, signals_for  # noqa: E402

STAMP = "2026-03-05T08:00:00Z"
ZERO = "0" * 64


class MarksMixin(object):
    def prepare_marks(self, root):
        self.marks_file = os.path.join(root, "review-marks.json")

    def hash_of(self, cid):
        source, item = decide.find_any(self.state, cid)
        return marks.current_hash(self.kb, source, item)

    def mark(self, cid, decision="accept", hash=None):
        return {"id": cid, "decision": decision, "hash": hash or self.hash_of(cid), "marked_at": STAMP}

    def write_marks(self, items, text=None, done_at=STAMP):
        data = {"version": 1, "marks": items}
        if done_at is not None:
            data["done_at"] = done_at
        with open(self.marks_file, "w", encoding="utf-8") as fh:
            fh.write(text if text is not None else json.dumps(data))

    def file_data(self):
        with open(self.marks_file, encoding="utf-8") as fh:
            return json.load(fh)

    def file_marks(self):
        return self.file_data()["marks"]

    def apply(self, **kw):
        kw.setdefault("rewrite_file", True)
        return marks.apply_marks(self.state, self.kb, self.marks_file, **kw)


class LoadMarksTest(MarksMixin, UpkeepCase):
    def setUp(self):
        super().setUp()
        self.prepare_marks(self.tmp.name)

    def test_missing_file_is_empty(self):
        # Given
        # no marks file exists

        # When
        found = marks.load_marks(self.marks_file)

        # Then
        self.assertEqual(found, [])

    def test_valid_file_loads(self):
        # Given
        item = {"id": "abcd1234-1", "decision": "accept", "hash": "a" * 64, "marked_at": STAMP}
        self.write_marks([item])

        # When
        found = marks.load_marks(self.marks_file)

        # Then
        self.assertEqual(found, [item])

    def test_malformed_files_raise(self):
        # Given
        good = {"id": "abcd1234-1", "decision": "accept", "hash": "a" * 64, "marked_at": STAMP}
        cases = {
            "bad json": "{not json",
            "extra top key": json.dumps({"version": 1, "marks": [], "x": 1}),
            "wrong version": json.dumps({"version": 2, "marks": []}),
            "extra mark key": json.dumps({"version": 1, "marks": [dict(good, note="x")]}),
            "bad enum": json.dumps({"version": 1, "marks": [dict(good, decision="maybe")]}),
            "bad hash": json.dumps({"version": 1, "marks": [dict(good, hash="A" * 64)]}),
            "bad id": json.dumps({"version": 1, "marks": [dict(good, id="../x-1")]}),
            "bad time": json.dumps({"version": 1, "marks": [dict(good, marked_at="yesterday")]}),
            "duplicate id": json.dumps({"version": 1, "marks": [good, dict(good, decision="reject")]}),
            "duplicate key": '{"version":1,"version":1,"marks":[]}',
            "too many": json.dumps({"version": 1, "marks": [dict(good, id="a-%d" % n) for n in range(1, 102)]}),
            "oversize": json.dumps({"version": 1, "marks": [], "pad": "x" * marks.MAX_BYTES}),
        }

        for label, text in cases.items():
            with self.subTest(label):
                # When
                self.write_marks(None, text)

                # Then
                with self.assertRaises(marks.MarksError):
                    marks.load_marks(self.marks_file)

    def test_done_at_loads_and_is_optional(self):
        # Given
        self.write_marks([], done_at="2026-03-05T09:00:00Z")

        # When
        with_done = marks.load_file(self.marks_file)
        self.write_marks([], done_at=None)
        without_done = marks.load_file(self.marks_file)

        # Then
        self.assertEqual(with_done, ([], "2026-03-05T09:00:00Z"))
        self.assertEqual(without_done, ([], None))

    def test_empty_or_blank_file_is_no_marks_and_no_done_at(self):
        # Given
        for text in ("", "  \n\t"):
            with self.subTest(repr(text)):
                self.write_marks(None, text)

                # When
                loaded = marks.load_file(self.marks_file)

                # Then
                self.assertEqual(loaded, ([], None))

    def test_empty_file_is_not_quarantined_by_apply(self):
        # Given
        self.write_marks(None, "")

        # When
        result = self.apply()

        # Then
        self.assertIsNone(result["quarantined"])
        self.assertFalse(result["waiting"])
        self.assertTrue(os.path.exists(self.marks_file))

    def test_malformed_done_at_raises(self):
        # Given
        for label, value in {"text": "yesterday", "number": 5, "null": None, "empty": ""}.items():
            with self.subTest(label):
                # When
                self.write_marks(None, json.dumps({"version": 1, "marks": [], "done_at": value}))

                # Then
                with self.assertRaises(marks.MarksError):
                    marks.load_file(self.marks_file)

    def test_symlink_raises(self):
        # Given
        real = os.path.join(self.tmp.name, "real.json")
        with open(real, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"version": 1, "marks": []}))
        os.symlink(real, self.marks_file)

        # When
        # Then
        with self.assertRaises(marks.MarksError):
            marks.load_marks(self.marks_file)


class ApplyUpkeepTest(MarksMixin, UpkeepCase):
    def setUp(self):
        super().setUp()
        self.prepare_marks(self.tmp.name)
        waited = mock.patch.object(marks, "_wait_for_writer", lambda: None)
        waited.start()
        self.addCleanup(waited.stop)

    def shorten(self, slug="one", store="private"):
        self.add(store, slug)
        return self.stage("shorten", [self.target(store, slug)], {"description": "Short."})

    def test_accept_mark_writes_the_private_kb_and_clears_the_mark(self):
        # Given
        path = self.add("private", "one")
        old = self.read(path)
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        self.write_marks([self.mark(cid)])
        logged = []

        # When
        result = self.apply(log=lambda event, **f: logged.append((event, f)))

        # Then
        self.assertEqual(self.read(path), old.replace(b"A plain description of the rule", b"Short."))
        self.assertEqual((result["accepted"], result["rejected"], result["stale"], result["refused"]), (1, 0, 0, 0))
        self.assertEqual(self.file_marks(), [])
        self.assertEqual(logged, [("marks-applied", {"accepted": 1, "rejected": 0, "stale": 0, "refused": 0})])

    def stage_long_paragraph_rewrite(self):
        paragraph = "Alpha rule text. " * 40
        path = self.add("private", "long", entry_bytes("long", extra=paragraph + "\n"))
        tail = "TAIL-CHANGE-NOT-VISIBLE"
        cid = self.stage("rewrite", [self.target("private", "long")],
                         {"description": "A long entry", "body": "Body line one.\n" + paragraph + tail + "\n"})
        return path, cid, tail

    def test_rewrite_with_a_cut_diff_is_refused_and_writes_nothing(self):
        # Given
        path, cid, tail = self.stage_long_paragraph_rewrite()
        old = self.read(path)
        _source, item = decide.find_any(self.state, cid)
        self.write_marks([self.mark(cid)])

        # When
        truncated = review_queue.upkeep_truncated(self.kb, item)
        result = self.apply()

        # Then
        self.assertTrue(truncated)
        self.assertEqual((result["accepted"], result["refused"]), (0, 1))
        self.assertEqual(self.read(path), old)
        self.assertNotIn(tail.encode(), self.read(path))

    def test_hash_changed_between_the_check_and_the_accept_is_stale(self):
        # Given
        path = self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        self.write_marks([self.mark(cid)])
        retry = marks._retry_busy

        def edit_then_call(call, wait):
            with open(path, "ab") as fh:
                fh.write(b"Edited after the check.\n")
            return retry(call, wait)

        # When
        with mock.patch.object(marks, "_retry_busy", edit_then_call):
            result = self.apply()
        edited = self.read(path)

        # Then
        self.assertEqual((result["accepted"], result["stale"], result["stale_ids"]), (0, 1, [cid]))
        self.assertIn(b"A plain description of the rule", edited)
        self.assertIsNotNone(curate.find_curated(self.state, cid))

    def test_accept_with_a_mismatching_mark_hash_raises_stale_mark(self):
        # Given
        path = self.add("private", "one")
        old = self.read(path)
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})

        # When
        with self.assertRaises(decide.StaleMark):
            decide.accept(self.state, self.kb, cid, None, confirmed_by_mark=True, mark_hash="f" * 64)

        # Then
        self.assertEqual(self.read(path), old)

    def test_marks_file_still_being_written_is_read_again_before_the_quarantine(self):
        # Given
        path = self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        complete = json.dumps({"version": 1, "marks": [self.mark(cid)], "done_at": STAMP})
        self.write_marks(None, complete[:20])
        waits = []

        def finish_write():
            waits.append(1)
            self.write_marks(None, complete)

        # When
        with mock.patch.object(marks, "_wait_for_writer", finish_write):
            result = self.apply()

        # Then
        self.assertEqual(waits, [1])
        self.assertIsNone(result["quarantined"])
        self.assertEqual(result["accepted"], 1)
        self.assertIn(b"Short.", self.read(path))
        self.assertEqual(self.quarantined_files(), [])

    def test_private_rewrite_by_mark_needs_no_terminal(self):
        # Given
        path = self.add("private", "one")
        cid = self.stage("rewrite", [self.target("private", "one")],
                         {"description": "New words.", "body": "New body.\n"}, reason="long_description")
        self.write_marks([self.mark(cid)])

        # When
        with mock.patch.object(decide, "has_terminal", lambda: False):
            result = self.apply()

        # Then
        self.assertEqual(result["accepted"], 1)
        self.assertIn(b"New body.", self.read(path))

    def test_reject_mark_records_the_rejection(self):
        # Given
        path = self.add("private", "one")
        before = self.read(path)
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        self.write_marks([self.mark(cid, "reject")])

        # When
        result = self.apply()

        # Then
        self.assertEqual(result["rejected"], 1)
        self.assertEqual(self.read(path), before)
        rows = curate.load_rejected(self.state)
        self.assertEqual([row["id"] for row in rows], [cid])
        self.assertEqual(rows[0]["reason"], "marked in the pane")
        self.assertEqual(self.file_marks(), [])

    def test_wrong_hash_is_stale_and_writes_nothing(self):
        # Given
        path = self.add("private", "one")
        before = self.read(path)
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        self.write_marks([self.mark(cid, hash="b" * 64)])

        # When
        result = self.apply()

        # Then
        self.assertEqual(self.read(path), before)
        self.assertEqual((result["accepted"], result["stale"], result["stale_ids"]), (0, 1, [cid]))
        self.assertEqual(marks.load_stale_ids(self.state), [cid])
        self.assertEqual(self.file_marks(), [])
        self.assertIsNotNone(curate.find_curated(self.state, cid))

    def test_target_changed_after_the_mark_is_stale(self):
        # Given
        path = self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        self.write_marks([self.mark(cid)])
        with open(path, "ab") as fh:
            fh.write(b"Edited by hand.\n")
        edited = self.read(path)

        # When
        result = self.apply()

        # Then
        self.assertEqual(self.read(path), edited)
        self.assertEqual((result["stale"], result["stale_ids"]), (1, [cid]))

    def test_public_target_is_refused_and_writes_nothing(self):
        # Given
        path = self.add("public", "pub")
        before = self.read(path)
        cid = self.stage("shorten", [self.target("public", "pub")], {"description": "Short."})
        self.write_marks([self.mark(cid)])

        # When
        result = self.apply()

        # Then
        self.assertEqual(self.read(path), before)
        self.assertEqual((result["accepted"], result["refused"]), (0, 1))
        self.assertEqual(self.file_marks(), [])
        self.assertEqual(marks.load_stale_ids(self.state), [])
        self.assertIsNotNone(curate.find_curated(self.state, cid))

    def test_leak_flagged_is_refused(self):
        # Given
        path = self.add("private", "one")
        before = self.read(path)
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."},
                         leak_flag=True, leak_reasons=["pattern"])
        self.write_marks([self.mark(cid)])

        # When
        result = self.apply()

        # Then
        self.assertEqual(self.read(path), before)
        self.assertEqual((result["accepted"], result["refused"]), (0, 1))

    def test_duplicate_mark_applies_nothing(self):
        # Given
        path = self.add("private", "one")
        before = self.read(path)
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        item = self.mark(cid)
        self.write_marks([item, dict(item, decision="reject")])

        # When
        result = self.apply()

        # Then
        self.assertEqual(self.read(path), before)
        self.assertIsNotNone(curate.find_curated(self.state, cid))
        self.assertIsNotNone(result["quarantined"])
        with open(result["quarantined"], encoding="utf-8") as fh:
            self.assertEqual(len(json.load(fh)["marks"]), 2)

    def test_malformed_file_applies_nothing(self):
        # Given
        path = self.add("private", "one")
        before = self.read(path)
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        self.write_marks([dict(self.mark(cid), extra="x")])

        # When
        result = self.apply()

        # Then
        self.assertEqual(self.read(path), before)
        self.assertIsNotNone(curate.find_curated(self.state, cid))
        self.assertIsNotNone(result["quarantined"])
        self.assertFalse(os.path.lexists(self.marks_file))

    def test_mark_for_a_gone_proposal_is_dropped(self):
        # Given
        self.write_marks([{"id": "m0000000-1", "decision": "accept", "hash": "c" * 64, "marked_at": STAMP}])

        # When
        result = self.apply()

        # Then
        self.assertEqual((result["stale"], result["stale_ids"]), (1, []))
        self.assertEqual(self.file_marks(), [])

    def test_one_failing_mark_does_not_stop_the_others(self):
        # Given
        self.add("public", "pub")
        pub = self.stage("shorten", [self.target("public", "pub")], {"description": "Short."})
        path = self.add("private", "one")
        one = self.stage("shorten", [self.target("private", "one")], {"description": "Short."}, batch="m3f9a01c")
        self.write_marks([self.mark(pub), self.mark(one)])

        # When
        result = self.apply()

        # Then
        self.assertEqual((result["accepted"], result["refused"]), (1, 1))
        self.assertIn(b"description: Short.", self.read(path))

    def test_mark_added_by_the_mod_during_the_run_is_kept(self):
        # Given
        self.add("private", "one")
        first = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        newer = {"id": "mffffff1-1", "decision": "accept", "hash": "d" * 64, "marked_at": STAMP}
        original = self.mark(first)
        self.write_marks([original])

        def mod_write():
            self.write_marks([original, newer])

        # When
        with mock.patch.object(marks, "before_rewrite", mod_write):
            self.apply()

        # Then
        self.assertEqual(self.file_marks(), [newer])

    def test_remark_with_a_new_hash_during_the_run_is_kept(self):
        # Given
        self.add("private", "one")
        first = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        original = self.mark(first)
        remark = dict(original, hash="e" * 64)
        self.write_marks([original])

        # When
        with mock.patch.object(marks, "before_rewrite", lambda: self.write_marks([remark])):
            self.apply()

        # Then
        self.assertEqual(self.file_marks(), [remark])

    def test_dry_run_changes_nothing(self):
        # Given
        path = self.add("private", "one")
        before = self.read(path)
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        self.write_marks([self.mark(cid), self.mark("m0000000-9", hash="c" * 64)])
        text = self.read(self.marks_file)
        logged = []

        # When
        result = self.apply(dry_run=True, log=lambda *a, **k: logged.append(a))

        # Then
        self.assertEqual((result["accepted"], result["stale"]), (1, 1))
        self.assertEqual(self.read(path), before)
        self.assertEqual(self.read(self.marks_file), text)
        self.assertIsNotNone(curate.find_curated(self.state, cid))
        self.assertFalse(os.path.exists(os.path.join(self.state, "marks-stale.json")))
        self.assertEqual(logged, [])

    def test_rewrite_file_false_leaves_the_file(self):
        # Given
        self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        self.write_marks([self.mark(cid)])

        # When
        result = self.apply(rewrite_file=False)

        # Then
        self.assertEqual(result["accepted"], 1)
        self.assertEqual(len(self.file_marks()), 1)

    def test_busy_lock_raises_review_busy(self):
        # Given
        self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        self.write_marks([self.mark(cid)])
        fd = os.open(os.path.join(self.state, review.LOCK_NAME), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ticks = []

        # When
        with mock.patch.object(marks, "LOCK_WAIT_SECONDS", 0.3), mock.patch.object(marks, "_sleep", lambda: ticks.append(1) or __import__("time").sleep(0.1)):
            with self.assertRaises(review.ReviewBusy):
                self.apply()

        # Then
        self.assertTrue(ticks)
        self.assertEqual(len(self.file_marks()), 1)
        self.assertIsNotNone(curate.find_curated(self.state, cid))

    def test_holds_lock_does_not_wait(self):
        # Given
        self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        self.write_marks([self.mark(cid)])
        fd = os.open(os.path.join(self.state, review.LOCK_NAME), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

        # When
        with mock.patch.object(marks, "_sleep", side_effect=AssertionError("waited")):
            with self.assertRaises(review.ReviewBusy):
                self.apply(holds_lock=True)

        # Then
        self.assertEqual(len(self.file_marks()), 1)

    def test_stale_file_is_pruned_to_live_ids(self):
        # Given
        self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        with open(os.path.join(self.state, "marks-stale.json"), "w", encoding="utf-8") as fh:
            json.dump([cid, "m0000000-7"], fh)
        self.write_marks([])

        # When
        self.apply()

        # Then
        self.assertEqual(marks.load_stale_ids(self.state), [cid])
        mode = os.stat(os.path.join(self.state, "marks-stale.json")).st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_rewritten_marks_file_is_private(self):
        # Given
        self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        self.write_marks([self.mark(cid), {"id": "mffffff1-1", "decision": "accept", "hash": "d" * 64,
                                           "marked_at": STAMP}])

        # When
        self.apply()

        # Then
        self.assertEqual(os.stat(self.marks_file).st_mode & 0o777, 0o600)

    def test_changed_salvage_target_makes_the_mark_stale_not_refused(self):
        # Given
        self.add("private", "old-rule")
        home = self.add("private", "home-rule")
        salvage = dict(self.target("private", "home-rule"), addition="A fact worth keeping.")
        cid = self.stage("prune", [self.target("private", "old-rule")], {"salvage": [salvage]}, reason="never_surfaced")
        self.write_marks([self.mark(cid)])
        with open(home, "ab") as fh:
            fh.write(b"An edit made after the mark.\n")
        edited = self.read(home)

        # When
        result = self.apply()

        # Then
        self.assertEqual((result["accepted"], result["stale"], result["refused"]), (0, 1, 0))
        self.assertEqual(result["stale_ids"], [cid])
        self.assertEqual(self.read(home), edited)
        self.assertTrue(os.path.exists(self.path("private", "old-rule")))

    def test_upkeep_hash_covers_the_salvage_targets(self):
        # Given
        self.add("private", "old-rule")
        home = self.add("private", "home-rule")
        salvage = dict(self.target("private", "home-rule"), addition="A fact worth keeping.")
        cid = self.stage("prune", [self.target("private", "old-rule")], {"salvage": [salvage]}, reason="never_surfaced")
        record = curate.find_curated(self.state, cid).record

        # When
        shas = review_queue.upkeep_target_shas(self.kb, record)
        os.remove(home)
        missing = review_queue.upkeep_target_shas(self.kb, record)

        # Then
        self.assertEqual(shas, [record["targets"][0]["sha256"], salvage["sha256"]])
        self.assertEqual(missing, [record["targets"][0]["sha256"], ZERO])

    def quarantined_files(self):
        return sorted(name for name in os.listdir(self.tmp.name) if name.startswith("review-marks.json.bad-"))

    def test_bad_marks_file_is_moved_aside_and_logged(self):
        # Given
        bad = "{not json"
        self.write_marks(None, bad)
        os.chmod(self.marks_file, 0o644)
        logged = []

        # When
        result = self.apply(log=lambda event, **f: logged.append((event, f)))

        # Then
        names = self.quarantined_files()
        self.assertEqual(len(names), 1)
        self.assertRegex(names[0], r"^review-marks\.json\.bad-\d{8}T\d{6}Z$")
        moved = os.path.join(self.tmp.name, names[0])
        self.assertEqual(self.read(moved), bad.encode())
        self.assertEqual(os.stat(moved).st_mode & 0o777, 0o600)
        self.assertFalse(os.path.lexists(self.marks_file))
        self.assertEqual(result["quarantined"], moved)
        self.assertEqual((result["accepted"], result["refused"]), (0, 0))
        self.assertEqual(logged, [("marks-quarantined", {"file": names[0]})])
        self.assertEqual(marks.load_marks(self.marks_file), [])

    def test_duplicate_id_and_oversize_files_are_moved_aside(self):
        # Given
        good = {"id": "abcd1234-1", "decision": "accept", "hash": "a" * 64, "marked_at": STAMP}
        cases = {"duplicate": json.dumps({"version": 1, "marks": [good, dict(good, decision="reject")]}),
                 "oversize": json.dumps({"version": 1, "marks": [], "pad": "x" * marks.MAX_BYTES})}

        for label, text in cases.items():
            with self.subTest(label):
                self.write_marks(None, text)

                # When
                result = self.apply()

                # Then
                self.assertIsNotNone(result["quarantined"])
                self.assertFalse(os.path.lexists(self.marks_file))
                os.remove(result["quarantined"])

    def test_load_marks_opens_without_blocking_on_a_swapped_in_fifo(self):
        # Given
        self.write_marks([])
        flags = []
        real_open = os.open

        def spy(path, mode, *args, **kw):
            flags.append(mode)
            return real_open(path, mode, *args, **kw)

        # When
        with mock.patch.object(os, "open", spy):
            marks.load_marks(self.marks_file)

        # Then
        self.assertEqual([mode & os.O_NONBLOCK for mode in flags], [os.O_NONBLOCK])

    def test_symlinked_marks_file_is_refused_and_left_alone(self):
        # Given
        real = os.path.join(self.tmp.name, "real.json")
        with open(real, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        os.symlink(real, self.marks_file)

        # When
        # Then
        with self.assertRaises(marks.MarksError):
            self.apply()
        self.assertTrue(os.path.islink(self.marks_file))
        self.assertEqual(self.quarantined_files(), [])
        self.assertEqual(self.read(real), b"{not json")

    def test_bad_marks_file_stays_for_a_dry_run_and_a_non_default_state(self):
        # Given
        self.write_marks(None, "{not json")

        # When
        # Then
        with self.assertRaises(marks.MarksError):
            self.apply(dry_run=True)
        with self.assertRaises(marks.MarksError):
            self.apply(rewrite_file=False)
        self.assertEqual(self.read(self.marks_file), b"{not json")
        self.assertEqual(self.quarantined_files(), [])

    def test_mark_written_between_the_load_and_the_replace_is_merged_and_kept(self):
        # Given
        self.add("private", "one")
        first = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        newer = {"id": "mffffff1-1", "decision": "accept", "hash": "d" * 64, "marked_at": STAMP}
        original = self.mark(first)
        self.write_marks([original])
        calls = []

        def pane_write():
            calls.append(1)
            if len(calls) == 1:
                self.write_marks([original, newer])

        # When
        with mock.patch.object(marks, "before_replace", pane_write):
            self.apply()

        # Then
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.file_marks(), [newer])

    def test_file_that_keeps_changing_is_left_and_marks_busy_is_logged(self):
        # Given
        self.add("private", "one")
        first = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        original = self.mark(first)
        self.write_marks([original])
        logged = []
        extra = []

        def pane_write():
            extra.append({"id": "mffffff%d-1" % len(extra), "decision": "accept", "hash": "d" * 64, "marked_at": STAMP})
            self.write_marks([original] + extra)

        # When
        with mock.patch.object(marks, "before_replace", pane_write):
            self.apply(log=lambda event, **f: logged.append(event))

        # Then
        self.assertEqual(self.file_marks(), [original] + extra)
        self.assertIn("marks-busy", logged)
        self.assertEqual([name for name in os.listdir(self.tmp.name) if name.startswith(".marks-")], [])

    def test_edit_error_in_one_mark_does_not_stop_the_others(self):
        # Given
        self.add("private", "one")
        self.add("private", "two")
        first = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        second = self.stage("shorten", [self.target("private", "two")], {"description": "Short."}, batch="m3f9a01c")
        self.write_marks([self.mark(first), self.mark(second)])
        real = decide.accept

        def flaky(state, kb_root, cid, *args, **kwargs):
            if cid == first:
                raise decide.EditError("cannot read the entry")
            return real(state, kb_root, cid, *args, **kwargs)

        # When
        with mock.patch.object(decide, "accept", flaky):
            result = self.apply()

        # Then
        self.assertEqual((result["accepted"], result["refused"]), (1, 1))
        self.assertIn(b"description: Short.", self.read(self.path("private", "two")))
        self.assertEqual(self.file_marks(), [])

    def test_marks_without_done_at_apply_nothing_and_leave_the_file(self):
        # Given
        path = self.add("private", "one")
        old = self.read(path)
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        self.write_marks([self.mark(cid)], done_at=None)
        before = self.read(self.marks_file)

        # When
        result = self.apply()

        # Then
        self.assertTrue(result["waiting"])
        self.assertEqual(result["accepted"], 0)
        self.assertEqual(self.read(self.marks_file), before)
        self.assertEqual(self.read(path), old)

    def test_dry_run_without_done_at_reports_waiting(self):
        # Given
        cid = self.shorten()
        self.write_marks([self.mark(cid)], done_at=None)

        # When
        result = self.apply(dry_run=True)

        # Then
        self.assertTrue(result["waiting"])

    def test_done_at_applies_the_marks_and_clears_done_at(self):
        # Given
        cid = self.shorten()
        self.write_marks([self.mark(cid)])

        # When
        result = self.apply()

        # Then
        self.assertFalse(result["waiting"])
        self.assertEqual(result["accepted"], 1)
        self.assertEqual(self.file_data(), {"version": 1, "marks": []})

    def test_done_at_with_no_marks_is_cleared(self):
        # Given
        self.write_marks([])

        # When
        result = self.apply()

        # Then
        self.assertFalse(result["waiting"])
        self.assertEqual(result["accepted"], 0)
        self.assertEqual(self.file_data(), {"version": 1, "marks": []})

    def test_malformed_done_at_is_moved_aside(self):
        # Given
        self.write_marks(None, json.dumps({"version": 1, "marks": [], "done_at": "soon"}))

        # When
        result = self.apply()

        # Then
        self.assertIsNotNone(result["quarantined"])
        self.assertFalse(os.path.exists(self.marks_file))

    def test_newer_done_at_written_during_the_run_is_kept(self):
        # Given
        cid = self.shorten()
        self.write_marks([self.mark(cid)])
        newer = "2026-03-05T09:30:00Z"

        def write_newer():
            self.write_marks([], done_at=newer)

        # When
        with mock.patch.object(marks, "before_rewrite", write_newer):
            self.apply()

        # Then
        self.assertEqual(self.file_data(), {"version": 1, "marks": [], "done_at": newer})

    def test_mark_added_during_the_run_keeps_done_at(self):
        # Given
        first = self.shorten()
        processed = self.mark(first)
        self.write_marks([processed])
        added = self.mark("zz-9", hash="a" * 64)

        def add_mark():
            self.write_marks([processed, added])

        # When
        with mock.patch.object(marks, "before_rewrite", add_mark):
            self.apply()

        # Then
        data = self.file_data()
        self.assertEqual(data["done_at"], STAMP)
        self.assertEqual([m["id"] for m in data["marks"]], ["zz-9"])

    def test_busy_lock_keeps_done_at(self):
        # Given
        cid = self.shorten()
        self.write_marks([self.mark(cid)])

        # When
        with mock.patch.object(marks, "_apply_one", side_effect=review.ReviewBusy("busy")):
            with self.assertRaises(review.ReviewBusy):
                self.apply()

        # Then
        self.assertEqual(self.file_data()["done_at"], STAMP)
        self.assertEqual(len(self.file_marks()), 1)

    def test_upkeep_target_shas_follow_the_record_targets(self):
        # Given
        self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        item = curate.find_curated(self.state, cid)

        # When
        shas = review_queue.upkeep_target_shas(self.kb, item.record)
        os.remove(self.path("private", "one"))
        missing = review_queue.upkeep_target_shas(self.kb, item.record)

        # Then
        self.assertEqual(shas, [item.record["targets"][0]["sha256"]])
        self.assertEqual(missing, [ZERO])


class HashAgreementTest(MarksMixin, DecideCase):
    def setUp(self):
        super().setUp()
        self.prepare_marks(self.tmp)

    def queue_hashes(self):
        environ = {"HOME": self.tmp, "XDG_STATE_HOME": os.path.join(self.tmp, "xdg"),
                   "KB_EVENTS_LOG": os.path.join(self.tmp, "xdg", "events.log")}
        queue = review_queue.build(self.state, self.kb, now=1767225600, environ=environ)
        return dict((item["id"], item["hash"]) for item in queue["items"])

    def stage_upkeep_item(self):
        self.add_entry("private", "upkeep-target")
        target = {"slug": "upkeep-target", "store": "private", "rel": "rules/upkeep-target.md",
                  "sha256": curate.file_sha256(self.entry_path("private", "upkeep-target"))}
        record = {"kind": "shorten", "targets": [target], "reason": "long_description", "signals": signals_for(),
                  "change": {"description": "Short."}, "note": "", "leak_flag": False, "leak_reasons": [],
                  "private_input": False, "model": "sonnet", "batch": BATCH, "created_at": "2026-03-04T10:00:00Z"}
        with review.review_lock(self.state):
            return curate.stage_batch(self.state, [record])[0]

    def test_current_hash_equals_the_queue_hash_for_session_and_upkeep_items(self):
        # Given
        self.add_entry("private", "existing-rule")
        self.add_entry("private", "gone-rule")
        self.stage(proposal(),
                   proposal(slug="existing-rule-more", existing_slug="existing-rule"),
                   proposal(slug="gone-rule-more", existing_slug="gone-rule"))
        os.remove(self.entry_path("private", "gone-rule"))
        upkeep_id = self.stage_upkeep_item()
        session_ids = [entry.id for entry in decide.scan_staged(self.state)]

        # When
        queue_hashes = self.queue_hashes()
        marks_hashes = dict((cid, self.hash_of(cid)) for cid in session_ids + [upkeep_id])

        # Then
        self.assertEqual(len(marks_hashes), 4)
        self.assertEqual(marks_hashes, queue_hashes)


class ApplySessionTest(MarksMixin, DecideCase):
    def setUp(self):
        super().setUp()
        self.prepare_marks(self.tmp)
        self.marks_file = os.path.join(self.tmp, "review-marks.json")

    def test_accept_mark_writes_a_new_private_entry(self):
        # Given
        self.stage()
        cid = decide.scan_staged(self.state)[0].id
        self.write_marks([self.mark(cid)])

        # When
        result = self.apply()

        # Then
        self.assertEqual(result["accepted"], 1)
        self.assertTrue(os.path.exists(self.entry_path("private")))

    def test_update_of_a_changed_entry_is_stale(self):
        # Given
        path = self.add_entry("private", "existing-rule")
        self.stage(proposal(slug="existing-rule-more", existing_slug="existing-rule"))
        cid = decide.scan_staged(self.state)[0].id
        self.write_marks([self.mark(cid)])
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("Edited.\n")
        edited = self.read(path)

        # When
        result = self.apply()

        # Then
        self.assertEqual(self.read(path), edited)
        self.assertEqual((result["stale"], result["stale_ids"]), (1, [cid]))

    def test_new_session_proposal_for_the_public_store_is_refused(self):
        # Given
        self.stage(proposal(suggested_store="public"))
        cid = decide.scan_staged(self.state)[0].id
        self.write_marks([self.mark(cid)])

        # When
        result = self.apply()

        # Then
        self.assertEqual((result["accepted"], result["refused"]), (0, 1))
        self.assertFalse(os.path.exists(self.entry_path("private")))
        self.assertFalse(os.path.exists(self.entry_path("public")))
        self.assertEqual(len(decide.scan_staged(self.state)), 1)

    def test_leak_flagged_session_proposal_is_refused(self):
        # Given
        self.stage()
        staged = decide.scan_staged(self.state)[0]
        data = json.loads(self.read(staged.path))
        data.update(leak_flag=True, leak_reasons=["pattern"])
        with open(staged.path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        self.write_marks([self.mark(staged.id)])

        # When
        result = self.apply()

        # Then
        self.assertEqual((result["accepted"], result["refused"]), (0, 1))
        self.assertFalse(os.path.exists(self.entry_path("private")))

    def test_session_proposal_with_a_judge_leak_is_refused(self):
        # Given
        self.stage()
        staged = decide.scan_staged(self.state)[0]
        created = staged.record["created_at"]
        judged = {"created_at": created, "verdict": "keep", "reason": "ok", "ref_slug": None, "note": "fine",
                  "confidence": "high", "leak": True, "revision": None, "model": "haiku", "judged_at": created,
                  "attempts": 1}
        self.write_marks([self.mark(staged.id)])

        # When
        with mock.patch.object(decide, "read_judgments", lambda state, quiet=False: ({staged.id: judged}, None)):
            result = self.apply()

        # Then
        self.assertEqual((result["accepted"], result["refused"]), (0, 1))
        self.assertFalse(os.path.exists(self.entry_path("private")))

    def test_session_proposal_with_cut_text_is_refused(self):
        # Given
        text = ("\u2192 \u201cquoted\u201d \u2014 \u00e9 \u00fc " * 200)[:1500]
        self.stage(proposal(why=text, how_to_apply=text, description="d" * 300))
        self.edit_staged(leak_flag=False, leak_reasons=[])
        cid = decide.scan_staged(self.state)[0].id
        self.write_marks([self.mark(cid)])

        # When
        result = self.apply()

        # Then
        self.assertEqual((result["accepted"], result["refused"]), (0, 1))
        self.assertFalse(os.path.exists(self.entry_path("private")))

    def test_hash_changed_between_the_check_and_the_accept_is_stale(self):
        # Given
        path = self.add_entry("private", "existing-rule")
        self.stage(proposal(slug="existing-rule-more", existing_slug="existing-rule"))
        cid = decide.scan_staged(self.state)[0].id
        self.write_marks([self.mark(cid)])
        before = self.read(path)
        retry = marks._retry_busy

        def edit_then_call(call, wait):
            with open(path, "a", encoding="utf-8") as fh:
                fh.write("Edited after the check.\n")
            return retry(call, wait)

        # When
        with mock.patch.object(marks, "_retry_busy", edit_then_call):
            result = self.apply()

        # Then
        self.assertEqual((result["accepted"], result["stale"], result["stale_ids"]), (0, 1, [cid]))
        self.assertEqual(self.read(path), before + b"Edited after the check.\n")
        self.assertEqual(len(decide.scan_staged(self.state)), 1)


if __name__ == "__main__":
    unittest.main()
