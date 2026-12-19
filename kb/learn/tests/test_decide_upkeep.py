"""Tests for accepting, rejecting and showing upkeep proposals in decide.py. Run: python3 -I kb/learn/tests/test_decide_upkeep.py

Everything runs in a temp state dir and a temp KB root with invented entries. The terminal is faked by patching
decide.has_terminal and decide.confirm_yes; no model, no real state.
"""
from __future__ import annotations

import copy
import glob
import json
import os
import re
import stat
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
LEARN = os.path.dirname(HERE)
KB = os.path.dirname(LEARN)
sys.path.insert(0, LEARN)

import curate  # noqa: E402
import decide  # noqa: E402
import edits  # noqa: E402
import review  # noqa: E402

DAY = "2026-03-04"
LATER = "2026-03-09"
BATCH = "m3f9a01b"
STALE = "the entry changed since the proposal: reject it; the next pass looks again"

ENTRY = (
    "---\n"
    "name: {slug}\n"
    "description: {description}\n"
    "type: feedback\n"
    "tags: [{tags}]\n"
    "status: active\n"
    "critical: true\n"
    "project: demo\n"
    "---\n"
    "\n"
    "Body line one.\n"
    "{extra}"
)


def entry_bytes(slug, description="A plain description of the rule", tags="alpha, beta", extra=""):
    return ENTRY.format(slug=slug, description=description, tags=tags, extra=extra).encode("utf-8")


def signals_for(**over):
    values = {"window_days": 30, "coverage_days": 40, "pushes": 5, "push_sessions": 3, "opens": 0,
              "co_open_sessions": 0, "searches_empty": 0, "query_sessions": 0, "description_chars": 250,
              "overlap": 0.0, "similarity_method": "none"}
    values.update(over)
    return values


class UpkeepCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="kb-upkeep-")
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, "state")
        os.mkdir(self.state, 0o700)
        self.kb = os.path.join(self.tmp.name, "kb")
        os.makedirs(os.path.join(self.kb, "entries", "rules"))
        os.makedirs(os.path.join(self.kb, "private", "rules"))
        today = mock.patch.object(decide, "today", lambda: DAY)
        today.start()
        self.addCleanup(today.stop)
        clone = os.path.join(self.tmp.name, "home", "Code", "shell", "mnemosyne")
        os.makedirs(os.path.join(clone, "kb", "private"))
        open(os.path.join(clone, "kb", "search-kb.sh"), "w").close()
        with open(os.path.join(clone, "kb", "private", "leak-patterns.txt"), "w", encoding="utf-8") as fh:
            fh.write("# invented\nzzqx" + "wvu-never-present\n")
        environ = mock.patch.dict(os.environ, {"HOME": os.path.join(self.tmp.name, "home"), "MNEMOSYNE_HOME": clone})
        environ.start()
        self.addCleanup(environ.stop)

    def add(self, store, slug, data=None):
        folder = os.path.join(self.kb, "entries" if store == "public" else "private", "rules")
        path = os.path.join(folder, slug + ".md")
        with open(path, "wb") as fh:
            fh.write(data if data is not None else entry_bytes(slug))
        return path

    def target(self, store, slug):
        path = self.path(store, slug)
        return {"slug": slug, "store": store, "sha256": curate.file_sha256(path), "rel": "rules/%s.md" % slug}

    def path(self, store, slug):
        return os.path.join(self.kb, "entries" if store == "public" else "private", "rules", slug + ".md")

    def archived(self, store, slug):
        return os.path.join(self.kb, "entries" if store == "public" else "private", "archive", "rules", slug + ".md")

    def read(self, path):
        with open(path, "rb") as fh:
            return fh.read()

    def stage(self, kind, targets, change, reason="long_description", **over):
        record = {"kind": kind, "targets": targets, "reason": reason, "signals": signals_for(), "change": change,
                  "note": "", "leak_flag": False, "leak_reasons": [], "private_input": False,
                  "model": "" if kind == "gap" else "sonnet", "batch": BATCH, "created_at": "2026-03-04T10:00:00Z"}
        record.update(over)
        with review.review_lock(self.state):
            ids = curate.stage_batch(self.state, [record])
        return ids[0]

    def curated(self, cid):
        return curate.find_curated(self.state, cid)

    def accept(self, cid, tty=False, answer=True, mark=False):
        confirm = mock.Mock(return_value=answer)
        with mock.patch.object(decide, "has_terminal", lambda: tty), mock.patch.object(decide, "confirm_yes", confirm):
            return decide.accept(self.state, self.kb, cid, None, confirmed_by_mark=mark), confirm

    def snapshot(self):
        out = {}
        for base, _, names in os.walk(self.kb):
            for name in names:
                path = os.path.join(base, name)
                out[path] = self.read(path)
        return out

    def decisions(self):
        with open(os.path.join(self.state, "decisions.json"), encoding="utf-8") as fh:
            return json.load(fh)["decisions"]


class AcceptKindsTest(UpkeepCase):
    def test_shorten_replaces_only_the_description_and_records_the_decision(self):
        # Given
        path = self.add("private", "one")
        old = self.read(path)
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})

        # When
        lines, confirm = self.accept(cid)

        # Then
        self.assertEqual(self.read(path), old.replace(b"A plain description of the rule", b"Short."))
        confirm.assert_not_called()
        row = self.decisions()[0]
        self.assertEqual((row["id"], row["decision"], row["kind"], row["slug"], row["store"]),
                         (cid, "accepted", "shorten", "one", "private"))
        self.assertFalse(os.path.exists(os.path.join(self.state, "curation", BATCH, "1.json")))
        self.assertTrue(any(line.startswith("applied shorten") for line in lines))

    def test_backups_and_journal_are_private(self):
        # Given
        self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})

        # When
        self.accept(cid)

        # Then
        backup_dir = os.path.join(self.state, "curation-backups", cid)
        self.assertEqual(stat.S_IMODE(os.stat(backup_dir).st_mode), 0o700)
        names = sorted(os.listdir(backup_dir))
        self.assertEqual(len(names), 2)
        for name in names:
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(backup_dir, name)).st_mode), 0o600)
        bak = [n for n in names if n.endswith(".bak")][0]
        self.assertIn(b"A plain description of the rule", self.read(os.path.join(backup_dir, bak)))

    def test_retag_changes_only_the_tags(self):
        # Given
        path = self.add("private", "one")
        cid = self.stage("retag", [self.target("private", "one")], {"tags_add": ["git"], "tags_remove": ["beta"]},
                         reason="missed_open")

        # When
        self.accept(cid)

        # Then
        self.assertEqual(self.read(path), entry_bytes("one", tags="alpha, git"))

    def test_rewrite_replaces_the_body_after_a_private_confirm(self):
        # Given
        path = self.add("private", "one")
        cid = self.stage("rewrite", [self.target("private", "one")],
                         {"description": "Sharper description.", "body": "A new body."}, reason="pushed_not_opened")

        # When
        lines, confirm = self.accept(cid, tty=True, answer=True)

        # Then
        confirm.assert_called_once()
        text = self.read(path).decode("utf-8")
        self.assertIn("description: Sharper description.", text)
        self.assertTrue(text.endswith("---\n\nA new body.\n"))
        self.assertEqual(self.decisions()[0]["kind"], "rewrite")

    def test_rewrite_declined_at_the_prompt_writes_nothing(self):
        # Given
        path = self.add("private", "one")
        old = self.read(path)
        cid = self.stage("rewrite", [self.target("private", "one")], {"description": "Sharper.", "body": "New."})

        # When
        with self.assertRaises(decide.UsageError):
            self.accept(cid, tty=True, answer=False)

        # Then
        self.assertEqual(self.read(path), old)
        self.assertIsNotNone(self.curated(cid))
        self.assertFalse(os.path.exists(os.path.join(self.state, "decisions.json")))

    def test_merge_rewrites_the_keeper_and_archives_the_retired_entry(self):
        # Given
        keep = self.add("private", "keeper")
        retired = self.add("private", "retired")
        retired_bytes = self.read(retired)
        cid = self.stage("merge", [self.target("private", "keeper"), self.target("private", "retired")],
                         {"keep": "keeper", "retire": "retired", "description": "Merged description.",
                          "body": "Merged body."}, reason="co_opened_similar")

        # When
        self.accept(cid, tty=True)

        # Then
        self.assertIn("Merged body.", self.read(keep).decode("utf-8"))
        self.assertFalse(os.path.exists(retired))
        self.assertEqual(self.read(self.archived("private", "retired")), retired_bytes)
        self.assertEqual(self.decisions()[0]["slug"], "keeper")

    def test_prune_appends_the_salvage_first_then_archives(self):
        # Given
        pruned = self.add("private", "old-rule")
        home = self.add("private", "home-rule")
        home_old = self.read(home)
        salvage = dict(self.target("private", "home-rule"), addition="A fact worth keeping.")
        cid = self.stage("prune", [self.target("private", "old-rule")], {"salvage": [salvage]},
                         reason="never_surfaced")

        # When
        self.accept(cid, tty=True)

        # Then
        expected = home_old + b"\n## Addition (kb-learn upkeep, from old-rule, %s)\n\nA fact worth keeping.\n" % DAY.encode()
        self.assertEqual(self.read(home), expected)
        self.assertFalse(os.path.exists(pruned))
        self.assertTrue(os.path.exists(self.archived("private", "old-rule")))
        self.assertEqual(self.decisions()[0]["kind"], "prune")

    def test_gap_is_noted_and_writes_nothing_to_the_kb(self):
        # Given
        self.add("private", "one")
        before = self.snapshot()
        cid = self.stage("gap", [], {"query": "how to rotate the token", "searches": 3, "sessions": 2},
                         reason="zero_result_query")

        # When
        lines, confirm = self.accept(cid)

        # Then
        self.assertEqual(self.snapshot(), before)
        confirm.assert_not_called()
        row = self.decisions()[0]
        self.assertEqual((row["decision"], row["kind"], row["slug"], row["store"]), ("noted", "gap", "", ""))
        self.assertIsNone(self.curated(cid))
        self.assertFalse(os.path.exists(os.path.join(self.state, "curation-backups")))


class RefusalTest(UpkeepCase):
    def test_a_changed_target_is_refused_with_the_exact_message_and_nothing_is_written(self):
        # Given
        path = self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        with open(path, "ab") as fh:
            fh.write(b"An edit made after staging.\n")
        before = self.snapshot()

        # When
        with self.assertRaises(decide.Refusal) as caught:
            self.accept(cid)

        # Then
        self.assertEqual(str(caught.exception), STALE)
        self.assertEqual(self.snapshot(), before)
        self.assertIsNotNone(self.curated(cid))
        self.assertFalse(os.path.exists(os.path.join(self.state, "decisions.json")))
        self.assertFalse(os.path.exists(os.path.join(self.state, "curation-backups")))

    def plan_then_remove(self, path):
        real = edits.plan

        def plan(*args, **kwargs):
            steps = real(*args, **kwargs)
            os.remove(path)
            return steps

        return mock.patch.object(edits, "plan", plan)

    def test_a_target_removed_after_the_plan_is_a_refusal_not_an_edit_error(self):
        # Given
        path = self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})

        # When
        with self.plan_then_remove(path):
            with self.assertRaises(decide.Refusal) as caught:
                self.accept(cid)

        # Then
        self.assertEqual(str(caught.exception), "cannot read the entry")
        self.assertIsNotNone(self.curated(cid))
        self.assertFalse(os.path.exists(os.path.join(self.state, "decisions.json")))

    def test_a_public_target_removed_after_the_plan_is_a_refusal_not_an_edit_error(self):
        # Given
        path = self.add("public", "one")
        cid = self.stage("shorten", [self.target("public", "one")], {"description": "Short."})
        steps_seen = []

        def lenient(step):
            steps_seen.append(step)
            return "header", ["line"]

        # When
        with self.plan_then_remove(path), mock.patch.object(decide, "step_diff", lenient):
            with self.assertRaises(decide.Refusal) as caught:
                self.accept(cid, tty=True)

        # Then
        self.assertEqual(len(steps_seen), 1)
        self.assertEqual(str(caught.exception), "cannot read the entry")
        self.assertIsNotNone(self.curated(cid))

    def test_a_private_rewrite_without_a_terminal_or_a_mark_is_refused(self):
        # Given
        path = self.add("private", "one")
        old = self.read(path)
        cid = self.stage("rewrite", [self.target("private", "one")], {"description": "Sharper.", "body": "New."})

        # When
        with self.assertRaises(decide.Refusal) as caught:
            self.accept(cid, tty=False)

        # Then
        self.assertIn("terminal", str(caught.exception))
        self.assertEqual(self.read(path), old)
        self.assertIsNotNone(self.curated(cid))

    def test_a_mark_replaces_the_private_prompt(self):
        # Given
        path = self.add("private", "one")
        cid = self.stage("rewrite", [self.target("private", "one")], {"description": "Sharper.", "body": "New."})

        # When
        lines, confirm = self.accept(cid, tty=False, mark=True)

        # Then
        confirm.assert_not_called()
        self.assertIn(b"New.", self.read(path))
        self.assertEqual(self.decisions()[0]["decision"], "accepted")

    def test_a_mark_never_accepts_a_public_target(self):
        # Given
        path = self.add("public", "one")
        old = self.read(path)
        cid = self.stage("shorten", [self.target("public", "one")], {"description": "Short."})

        # When
        with self.assertRaises(decide.Refusal):
            self.accept(cid, tty=True, mark=True)

        # Then
        self.assertEqual(self.read(path), old)
        self.assertIsNotNone(self.curated(cid))

    def test_a_mark_never_accepts_a_leak_flagged_proposal(self):
        # Given
        path = self.add("private", "one")
        old = self.read(path)
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."},
                         leak_flag=True, leak_reasons=["private-input"], private_input=True)

        # When
        with self.assertRaises(decide.Refusal):
            self.accept(cid, tty=True, mark=True)

        # Then
        self.assertEqual(self.read(path), old)

    def test_a_public_target_without_a_terminal_is_refused(self):
        # Given
        path = self.add("public", "one")
        old = self.read(path)
        cid = self.stage("shorten", [self.target("public", "one")], {"description": "Short."})

        # When
        with self.assertRaises(decide.Refusal) as caught:
            self.accept(cid, tty=False)

        # Then
        self.assertIn("without a terminal cannot publish", str(caught.exception))
        self.assertEqual(self.read(path), old)

    def test_a_leak_flagged_public_proposal_is_refused_at_a_terminal(self):
        # Given
        path = self.add("public", "one")
        old = self.read(path)
        cid = self.stage("shorten", [self.target("public", "one")], {"description": "Short."},
                         leak_flag=True, leak_reasons=["pattern"])

        # When
        with self.assertRaises(decide.Refusal) as caught:
            self.accept(cid, tty=True)

        # Then
        self.assertIn("leak-flagged", str(caught.exception))
        self.assertEqual(self.read(path), old)

    def test_a_public_proposal_made_from_private_entries_is_refused(self):
        # Given
        path = self.add("public", "one")
        old = self.read(path)
        cid = self.stage("shorten", [self.target("public", "one")], {"description": "Short."}, private_input=True)

        # When
        with self.assertRaises(decide.Refusal):
            self.accept(cid, tty=True)

        # Then
        self.assertEqual(self.read(path), old)

    def test_a_public_prune_with_private_only_salvage_is_accepted_despite_private_input(self):
        # Given
        pruned = self.add("public", "old-rule")
        home = self.add("private", "home-rule")
        salvage = dict(self.target("private", "home-rule"), addition="A fact worth keeping.")
        cid = self.stage("prune", [self.target("public", "old-rule")], {"salvage": [salvage]},
                         reason="never_surfaced", private_input=True)

        # When
        self.accept(cid, tty=True, answer=True)

        # Then
        self.assertFalse(os.path.exists(pruned))
        self.assertTrue(os.path.exists(self.archived("public", "old-rule")))
        self.assertIn(b"A fact worth keeping.", self.read(home))

    def test_a_public_prune_with_a_public_salvage_and_private_input_is_refused(self):
        # Given
        pruned = self.add("public", "old-rule")
        home = self.add("public", "home-rule")
        old = self.read(home)
        salvage = dict(self.target("public", "home-rule"), addition="A fact worth keeping.")
        cid = self.stage("prune", [self.target("public", "old-rule")], {"salvage": [salvage]},
                         reason="never_surfaced", private_input=True)

        # When
        with self.assertRaises(decide.Refusal):
            self.accept(cid, tty=True, answer=True)

        # Then
        self.assertEqual(self.read(home), old)
        self.assertTrue(os.path.exists(pruned))

    def test_a_public_target_is_written_after_the_terminal_confirm_shows_the_diff(self):
        # Given
        path = self.add("public", "one")
        cid = self.stage("shorten", [self.target("public", "one")], {"description": "Short."})

        # When
        lines, confirm = self.accept(cid, tty=True, answer=True)

        # Then
        self.assertIn(b"description: Short.", self.read(path))
        shown = confirm.call_args[0][0]
        self.assertIn("+description: Short.", shown)
        self.assertIn("-description: A plain description of the rule", shown)

    def test_declining_the_public_confirm_writes_nothing(self):
        # Given
        path = self.add("public", "one")
        old = self.read(path)
        cid = self.stage("shorten", [self.target("public", "one")], {"description": "Short."})

        # When
        with self.assertRaises(decide.UsageError):
            self.accept(cid, tty=True, answer=False)

        # Then
        self.assertEqual(self.read(path), old)


class ResumeTest(UpkeepCase):
    def test_a_date_change_between_plan_and_apply_does_not_strand_the_resume(self):
        # Given
        pruned = self.add("private", "old-rule")
        home = self.add("private", "home-rule")
        home_old = self.read(home)
        salvage = dict(self.target("private", "home-rule"), addition="A fact worth keeping.")
        cid = self.stage("prune", [self.target("private", "old-rule")], {"salvage": [salvage]},
                         reason="never_surfaced")
        days = iter([DAY, LATER, LATER, LATER])

        def crash(step):
            raise edits.EditError("cannot move the entry: crash")

        # When
        with mock.patch.object(decide, "today", lambda: next(days)):
            with mock.patch.object(edits, "_write_archive", crash):
                with self.assertRaises(decide.Refusal):
                    self.accept(cid, tty=True)
            self.accept(cid, tty=True)

        # Then
        expected = home_old + b"\n## Addition (kb-learn upkeep, from old-rule, %s)\n\nA fact worth keeping.\n" % DAY.encode()
        self.assertEqual(self.read(home), expected)
        self.assertFalse(os.path.exists(pruned))
        self.assertEqual(len(self.decisions()), 1)

    def test_an_interrupted_prune_resumes_without_a_double_append(self):
        # Given
        pruned = self.add("private", "old-rule")
        home = self.add("private", "home-rule")
        home_old = self.read(home)
        salvage = dict(self.target("private", "home-rule"), addition="A fact worth keeping.")
        cid = self.stage("prune", [self.target("private", "old-rule")], {"salvage": [salvage]},
                         reason="never_surfaced")
        real = edits._write_archive

        def crash(step):
            raise edits.EditError("cannot move the entry: crash")

        # When
        with mock.patch.object(edits, "_write_archive", crash):
            with self.assertRaises(decide.Refusal) as caught:
                self.accept(cid, tty=True)
        appended = self.read(home)
        with mock.patch.object(decide, "today", lambda: LATER):
            self.accept(cid, tty=True)

        # Then
        self.assertIn("accept %s again to resume" % cid, str(caught.exception))
        expected = home_old + b"\n## Addition (kb-learn upkeep, from old-rule, %s)\n\nA fact worth keeping.\n" % DAY.encode()
        self.assertEqual(appended, expected)
        self.assertEqual(self.read(home), expected)
        self.assertFalse(os.path.exists(pruned))
        self.assertTrue(os.path.exists(self.archived("private", "old-rule")))
        self.assertEqual(len(self.decisions()), 1)
        self.assertIsNone(self.curated(cid))

    def test_a_crash_after_the_writes_and_before_the_decision_resumes_to_the_recorded_state(self):
        # Given
        path = self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        with mock.patch.object(review, "save_decisions", side_effect=OSError("disk")):
            with self.assertRaises(decide.Refusal):
                self.accept(cid)
        written = self.read(path)

        # When
        self.accept(cid)

        # Then
        self.assertEqual(self.read(path), written)
        self.assertEqual(self.decisions()[0]["id"], cid)
        self.assertIsNone(self.curated(cid))

    def test_a_decision_with_the_same_id_only_clears_the_staged_file(self):
        # Given
        self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        self.accept(cid)
        cid2 = self.stage("shorten", [self.target("private", "one")], {"description": "Other."})
        record = self.curated(cid2).record
        review.save_decisions(self.state, self.decisions() + [
            {"id": cid2, "decision": "accepted", "time": review.now(), "store": "private", "slug": "one",
             "kind": "shorten", "created_at": record["created_at"]}])
        before = self.snapshot()

        # When
        lines, confirm = self.accept(cid2)

        # Then
        self.assertTrue(lines[0].startswith("already accepted"))
        self.assertEqual(self.snapshot(), before)
        self.assertIsNone(self.curated(cid2))


class RejectForgetTest(UpkeepCase):
    def test_reject_remembers_the_signature_until_forgotten(self):
        # Given
        self.add("private", "one")
        targets = [self.target("private", "one")]
        cid = self.stage("shorten", targets, {"description": "Short."})

        # When
        lines = decide.reject(self.state, cid, "not useful")
        rejected = curate.load_rejected(self.state)

        # Then
        self.assertEqual(lines, ["rejected: " + cid])
        self.assertEqual(len(rejected), 1)
        self.assertEqual(rejected[0]["reason"], "not useful")
        self.assertTrue(curate.is_suppressed(rejected, "shorten", ["one"], "", targets))
        self.assertIsNone(self.curated(cid))
        self.assertFalse(os.path.exists(os.path.join(self.state, "decisions.json")))

        # When
        decide.forget(self.state, cid)

        # Then
        self.assertEqual(curate.load_rejected(self.state), [])
        self.assertFalse(curate.is_suppressed(curate.load_rejected(self.state), "shorten", ["one"], "", targets))

    def test_forget_with_an_unknown_id_is_a_usage_error(self):
        # Given
        # no rejection recorded

        # When
        with self.assertRaises(decide.UsageError):
            decide.forget(self.state, "m1234567-9")

        # Then
        self.assertEqual(curate.load_rejected(self.state), [])

    def test_an_unknown_id_is_a_usage_error_for_accept_and_reject(self):
        # Given
        # nothing staged

        # When
        with self.assertRaises(decide.UsageError):
            decide.accept(self.state, self.kb, "m1234567-1", None)
        with self.assertRaises(decide.UsageError):
            decide.reject(self.state, "m1234567-1", "")

        # Then
        self.assertFalse(os.path.exists(os.path.join(self.state, "decisions.json")))


class ListShowTest(UpkeepCase):
    def test_list_gives_one_row_per_proposal_with_the_fixed_columns(self):
        # Given
        self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})

        # When
        rows = decide.list_upkeep(self.state)
        line = decide.format_upkeep_line(rows[0])

        # Then
        self.assertEqual(line, "%s  shorten  private  one  long_description  description_chars=250  -" % cid)

    def test_list_marks_public_and_leak_flagged_rows(self):
        # Given
        self.add("public", "one")
        self.stage("shorten", [self.target("public", "one")], {"description": "Short."},
                   leak_flag=True, leak_reasons=["pattern"])

        # When
        line = decide.format_upkeep_line(decide.list_upkeep(self.state)[0])

        # Then
        self.assertTrue(line.endswith("leak_flag,needs_terminal"))
        self.assertIn("  public  ", line)

    def test_show_prints_the_diff_the_reason_and_the_inbound_links(self):
        # Given
        self.add("private", "old-rule")
        self.add("private", "home-rule")
        self.add("public", "linker", entry_bytes("linker", extra="See [[old-rule]] for more.\n"))
        salvage = dict(self.target("private", "home-rule"), addition="A fact worth keeping.")
        cid = self.stage("prune", [self.target("private", "old-rule")], {"salvage": [salvage]},
                         reason="never_surfaced", note="Nothing opened it.")

        # When
        text = decide.format_upkeep_show(self.kb, self.curated(cid))

        # Then
        self.assertIn("reason: The entry was never pushed, searched or opened in the log window.", text)
        self.assertIn("note: Nothing opened it.", text)
        self.assertIn("step 1: append home-rule", text)
        self.assertIn("+A fact worth keeping.", text)
        self.assertIn("step 2: archive old-rule", text)
        self.assertIn("rename rules/old-rule.md -> archive/rules/old-rule.md", text)
        self.assertLess(text.index("step 1"), text.index("step 2"))
        self.assertIn("inbound links to [[old-rule]] from other live entries: linker (public)", text)
        self.assertNotIn("entry changed since proposal", text)

    def test_show_of_a_changed_entry_says_so(self):
        # Given
        path = self.add("private", "one")
        cid = self.stage("shorten", [self.target("private", "one")], {"description": "Short."})
        with open(path, "ab") as fh:
            fh.write(b"Edited later.\n")

        # When
        text = decide.format_upkeep_show(self.kb, self.curated(cid))

        # Then
        self.assertIn("entry changed since proposal: one", text)

    def test_show_of_a_gap_prints_the_query_and_counts(self):
        # Given
        cid = self.stage("gap", [], {"query": "how to rotate the token", "searches": 3, "sessions": 2},
                         reason="zero_result_query")

        # When
        text = decide.format_upkeep_show(self.kb, self.curated(cid))

        # Then
        self.assertIn("query: how to rotate the token (searches 3, sessions 2)", text)
        self.assertNotIn("step 1", text)

    def test_show_prints_entry_text_without_control_characters(self):
        # Given
        self.add("private", "one", entry_bytes("one", extra="Line \x1b[31mred\x1b[0m\n"))
        cid = self.stage("rewrite", [self.target("private", "one")], {"description": "Short.", "body": "New body."})

        # When
        text = decide.format_upkeep_show(self.kb, self.curated(cid))

        # Then
        self.assertNotIn("\x1b", text)
        self.assertIn("-Line red", text)

    def test_preview_of_a_gap_is_one_note_row(self):
        # Given
        record = {"kind": "gap", "change": {"query": "a query", "searches": 4, "sessions": 1}}

        # When
        rows = decide.upkeep_preview(self.kb, record)

        # Then
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["action"], rows[0]["diff"]), ("note", []))
        self.assertIn("a query", rows[0]["after"])

    def test_needs_terminal_and_needs_confirm(self):
        # Given
        base = {"kind": "shorten", "leak_flag": False, "targets": [{"store": "private"}], "change": {}}

        # When
        public = dict(base, targets=[{"store": "public"}])
        leaky = dict(base, leak_flag=True)
        rewrite = dict(base, kind="rewrite")
        prune_public_salvage = dict(base, kind="prune", change={"salvage": [{"store": "public"}]})

        # Then
        self.assertFalse(decide.needs_terminal(base))
        self.assertTrue(decide.needs_terminal(public))
        self.assertTrue(decide.needs_terminal(leaky))
        self.assertTrue(decide.needs_terminal(prune_public_salvage))
        self.assertFalse(decide.needs_confirm(base))
        self.assertTrue(decide.needs_confirm(rewrite))
        self.assertFalse(decide.needs_confirm(public))


class ImportBoundaryTest(unittest.TestCase):
    def test_only_decide_imports_edits(self):
        # Given
        files = glob.glob(os.path.join(LEARN, "*.py")) + glob.glob(os.path.join(KB, "health", "*.py"))
        pattern = re.compile(r"^\s*(?:import\s+edits\b|from\s+edits\s+import\b)", re.M)

        # When
        importers = []
        for path in files:
            with open(path, encoding="utf-8") as fh:
                if pattern.search(fh.read()):
                    importers.append(os.path.basename(path))
        importers.sort()

        # Then
        self.assertEqual(importers, ["decide.py"])


if __name__ == "__main__":
    unittest.main()
