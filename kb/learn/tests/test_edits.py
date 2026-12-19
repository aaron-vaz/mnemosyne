"""Tests for the upkeep write engine. Run: python3 -I kb/learn/tests/test_edits.py

Everything runs in a temp KB root. No model, no real state.
"""
from __future__ import annotations

import copy
import json
import os
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
LEARN = os.path.dirname(HERE)
sys.path.insert(0, LEARN)

import edits  # noqa: E402

DAY = "2026-03-04"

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
    "\n"
    "Body line two.\n"
)


def entry_bytes(slug, description="Short plain description", tags="alpha, beta", body=None):
    text = ENTRY.format(slug=slug, description=description, tags=tags)
    if body is not None:
        text = text.split("\n\n", 1)[0] + "\n\n" + body
    return text.encode("utf-8")


def make_record(kind, targets, change):
    return {
        "kind": kind, "targets": targets, "reason": "long_description", "signals": {}, "change": change,
        "note": "", "leak_flag": False, "leak_reasons": [], "private_input": False, "model": "",
        "batch": "m0123456", "created_at": "2026-03-04T00:00:00Z",
    }


class EditsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="kb-edits-")
        self.addCleanup(self.tmp.cleanup)
        self.kb = os.path.join(self.tmp.name, "kb")
        self.work = os.path.join(self.tmp.name, "work")
        os.makedirs(os.path.join(self.kb, "entries", "rules"))
        os.makedirs(os.path.join(self.kb, "private", "rules"))
        os.makedirs(self.work)
        self.backup = os.path.join(self.work, "backup")
        self.journal = os.path.join(self.work, "journal.json")

    def add(self, store, slug, data=None, folder="rules", mode=0o644):
        root = os.path.join(self.kb, edits.STORE_DIRS[store], folder)
        os.makedirs(root, exist_ok=True)
        path = os.path.join(root, slug + ".md")
        with open(path, "wb") as fh:
            fh.write(data if data is not None else entry_bytes(slug))
        os.chmod(path, mode)
        return path

    def target(self, store, slug, folder="rules"):
        path = os.path.join(self.kb, edits.STORE_DIRS[store], folder, slug + ".md")
        with open(path, "rb") as fh:
            sha = edits.sha256_bytes(fh.read())
        return {"slug": slug, "store": store, "sha256": sha, "rel": folder + "/" + slug + ".md"}

    def files(self):
        found = []
        for base, dirs, names in os.walk(self.kb):
            found += [os.path.join(base, n) for n in names]
        return sorted(found)

    def snapshot(self):
        out = {}
        for path in self.files():
            with open(path, "rb") as fh:
                out[path] = fh.read()
        return out

    def shorten_record(self, description="New short text"):
        self.add("private", "one")
        return make_record("shorten", [self.target("private", "one")], {"description": description})


class RenderTest(EditsCase):
    def test_shorten_changes_only_the_description_line(self):
        # Given
        old = entry_bytes("one")
        record = self.shorten_record()

        # When
        new = edits.render(record, record["targets"][0], old)

        # Then
        self.assertEqual(new, old.replace(b"description: Short plain description", b"description: New short text"))

    def test_shorten_quotes_a_description_with_a_colon(self):
        # Given
        old = entry_bytes("one")
        record = self.shorten_record("Use this: it helps")

        # When
        new = edits.render(record, record["targets"][0], old)

        # Then
        self.assertIn(b'\ndescription: "Use this: it helps"\n', new)
        self.assertEqual(len(new.splitlines()), len(old.splitlines()))

    def test_shorten_keeps_a_quoted_style(self):
        # Given
        self.add("private", "one", entry_bytes("one", description='"Old quoted"'))
        record = make_record("shorten", [self.target("private", "one")], {"description": "Fresh words"})
        with open(self.path("private", "one"), "rb") as fh:
            old = fh.read()

        # When
        new = edits.render(record, record["targets"][0], old)

        # Then
        self.assertIn(b'\ndescription: "Fresh words"\n', new)

    def path(self, store, slug, folder="rules"):
        return os.path.join(self.kb, edits.STORE_DIRS[store], folder, slug + ".md")

    def test_description_with_a_double_quote_falls_back_to_single_quotes(self):
        # Given
        old = entry_bytes("one")
        record = self.shorten_record('Say "hi": then go')

        # When
        new = edits.render(record, record["targets"][0], old)

        # Then
        self.assertIn(b"\ndescription: 'Say \"hi\": then go'\n", new)

    def test_retag_removes_and_appends_in_order(self):
        # Given
        old = entry_bytes("one", tags="alpha, beta, gamma")
        self.add("private", "one", old)
        record = make_record("retag", [self.target("private", "one")], {"tags_add": ["delta"], "tags_remove": ["beta"]})

        # When
        new = edits.render(record, record["targets"][0], old)

        # Then
        self.assertEqual(new, old.replace(b"tags: [alpha, beta, gamma]", b"tags: [alpha, gamma, delta]"))

    def test_retag_over_the_cap_refuses(self):
        # Given
        old = entry_bytes("one", tags="a1, a2, a3, a4, a5, a6, a7, a8")
        self.add("private", "one", old)
        record = make_record("retag", [self.target("private", "one")], {"tags_add": ["extra"], "tags_remove": []})

        # When / Then
        with self.assertRaises(edits.EditError):
            edits.render(record, record["targets"][0], old)

    def test_rewrite_keeps_every_other_frontmatter_byte(self):
        # Given
        old = entry_bytes("one")
        self.add("private", "one", old)
        record = make_record("rewrite", [self.target("private", "one")], {"description": "Tight text", "body": "New body.\n"})

        # When
        new = edits.render(record, record["targets"][0], old)

        # Then
        head, _, _ = old.partition(b"\n---\n\n")
        self.assertEqual(new, head.replace(b"Short plain description", b"Tight text") + b"\n---\n\nNew body.\n")

    def test_merge_edits_keep_and_archives_retire(self):
        # Given
        self.add("private", "keep")
        self.add("private", "retire")
        record = make_record("merge", [self.target("private", "keep"), self.target("private", "retire")],
                             {"keep": "keep", "retire": "retire", "description": "Merged", "body": "Merged body.\n"})
        with open(self.path("private", "keep"), "rb") as fh:
            old = fh.read()

        # When
        kept = edits.render(record, record["targets"][0], old)
        retired = edits.render(record, record["targets"][1], old)

        # Then
        self.assertTrue(kept.endswith(b"\n---\n\nMerged body.\n"))
        self.assertIn(b"description: Merged\n", kept)
        self.assertIsNone(retired)

    def test_prune_target_is_archived_and_salvage_is_appended(self):
        # Given
        self.add("private", "gone")
        self.add("private", "home")
        salvage = dict(self.target("private", "home"), addition="Keep the useful fact.")
        record = make_record("prune", [self.target("private", "gone")], {"salvage": [salvage]})
        old = entry_bytes("home")

        # When
        pruned = edits.render(record, record["targets"][0], entry_bytes("gone"))
        added = edits.render(record, salvage, old, DAY)

        # Then
        self.assertIsNone(pruned)
        self.assertEqual(added, old + b"\n## Addition (kb-learn upkeep, from gone, 2026-03-04)\n\nKeep the useful fact.\n")

    def test_salvage_needs_a_date(self):
        # Given
        self.add("private", "gone")
        self.add("private", "home")
        salvage = dict(self.target("private", "home"), addition="Fact.")
        record = make_record("prune", [self.target("private", "gone")], {"salvage": [salvage]})

        # When / Then
        with self.assertRaises(edits.EditError):
            edits.render(record, salvage, entry_bytes("home"))

    def test_missing_structure_raises(self):
        # Given
        record = self.shorten_record()
        target = record["targets"][0]

        # When / Then
        for bad in (b"no frontmatter here\n", b"---\nname: one\ntype: feedback\n---\n\nbody\n", b"---\nname: one\n"):
            with self.assertRaises(edits.EditError):
                edits.render(record, target, bad)

    def test_unchanged_result_raises(self):
        # Given
        record = self.shorten_record("Short plain description")

        # When / Then
        with self.assertRaises(edits.EditError):
            edits.render(record, record["targets"][0], entry_bytes("one"))


class ProbeTest(EditsCase):
    def test_probe_accepts_a_render(self):
        # Given
        old = entry_bytes("one")
        record = self.shorten_record()
        new = edits.render(record, record["targets"][0], old)

        # When / Then
        edits.probe(old, new, record, record["targets"][0])

    def test_probe_refuses_a_changed_name(self):
        # Given
        old = entry_bytes("one")
        record = self.shorten_record()
        new = edits.render(record, record["targets"][0], old).replace(b"name: one", b"name: two")

        # When / Then
        with self.assertRaises(edits.EditError):
            edits.probe(old, new, record, record["targets"][0])

    def test_probe_refuses_a_changed_type(self):
        # Given
        old = entry_bytes("one")
        record = self.shorten_record()
        new = edits.render(record, record["targets"][0], old).replace(b"type: feedback", b"type: project")

        # When / Then
        with self.assertRaises(edits.EditError):
            edits.probe(old, new, record, record["targets"][0])

    def test_probe_refuses_a_description_that_differs_from_the_proposal(self):
        # Given
        old = entry_bytes("one")
        record = self.shorten_record()
        new = edits.render(record, record["targets"][0], old).replace(b"New short text", b"Other text")

        # When / Then
        with self.assertRaises(edits.EditError):
            edits.probe(old, new, record, record["targets"][0])


class PlanTest(EditsCase):
    def test_plan_orders_salvage_then_edit_then_archive(self):
        # Given
        self.add("private", "gone")
        self.add("private", "home")
        salvage = dict(self.target("private", "home"), addition="Fact.")
        record = make_record("prune", [self.target("private", "gone")], {"salvage": [salvage]})

        # When
        steps = edits.plan(self.kb, record, DAY)

        # Then
        self.assertEqual([(s["action"], s["slug"]) for s in steps], [("append", "home"), ("archive", "gone")])
        self.assertEqual(steps[1]["archive_path"], os.path.join(self.kb, "private", "archive", "rules", "gone.md"))
        self.assertEqual(steps[1]["before_sha"], steps[1]["after_sha"])

    def test_plan_refuses_dotdot_in_rel(self):
        # Given
        record = self.shorten_record()
        record["targets"][0]["rel"] = "rules/../rules/one.md"

        # When / Then
        with self.assertRaises(edits.EditError):
            edits.plan(self.kb, record, DAY)

    def test_plan_refuses_a_symlinked_folder(self):
        # Given
        elsewhere = os.path.join(self.tmp.name, "elsewhere")
        os.makedirs(elsewhere)
        with open(os.path.join(elsewhere, "one.md"), "wb") as fh:
            fh.write(entry_bytes("one"))
        os.symlink(elsewhere, os.path.join(self.kb, "private", "linked"))
        sha = edits.sha256_bytes(entry_bytes("one"))
        record = make_record("shorten", [{"slug": "one", "store": "private", "sha256": sha, "rel": "linked/one.md"}],
                             {"description": "New"})

        # When / Then
        with self.assertRaises(edits.EditError):
            edits.plan(self.kb, record, DAY)

    def test_plan_refuses_an_existing_archive_destination(self):
        # Given
        self.add("private", "gone")
        record = make_record("prune", [self.target("private", "gone")], {"salvage": []})
        self.add("private", "gone", folder="archive/rules")

        # When / Then
        with self.assertRaises(edits.EditError):
            edits.plan(self.kb, record, DAY)

    def test_plan_refuses_a_changed_file(self):
        # Given
        record = self.shorten_record()
        with open(self.path("private", "one"), "ab") as fh:
            fh.write(b"more\n")

        # When / Then
        with self.assertRaises(edits.EditError):
            edits.plan(self.kb, record, DAY)

    def path(self, store, slug, folder="rules"):
        return os.path.join(self.kb, edits.STORE_DIRS[store], folder, slug + ".md")

    def test_plan_refuses_a_rel_whose_name_is_not_the_slug(self):
        # Given
        record = self.shorten_record()
        record["targets"][0]["rel"] = "rules/other.md"

        # When / Then
        with self.assertRaises(edits.EditError):
            edits.plan(self.kb, record, DAY)

    def test_plan_for_a_gap_is_empty(self):
        # Given
        record = make_record("gap", [], {"query": "x", "searches": 1, "sessions": 1})

        # When
        steps = edits.plan(self.kb, record, DAY)

        # Then
        self.assertEqual(steps, [])


class ApplyTest(EditsCase):
    def run_apply(self, record, **kwargs):
        steps = edits.plan(self.kb, record, DAY)
        expected = {(t["slug"], t["store"]): t["sha256"] for _, t in edits._roles(record)}
        edits.apply(steps, self.backup, self.journal, expected, **kwargs)
        return steps

    def test_shorten_applies_keeps_mode_and_writes_backup(self):
        # Given
        path = self.add("private", "one", mode=0o640)
        record = make_record("shorten", [self.target("private", "one")], {"description": "Brand new"})
        before_count = len(self.files())
        with open(path, "rb") as fh:
            old = fh.read()

        # When
        self.run_apply(record)

        # Then
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), old.replace(b"Short plain description", b"Brand new"))
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o640)
        self.assertEqual(len(self.files()), before_count)
        backups = os.listdir(self.backup)
        self.assertEqual(len(backups), 1)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.backup, backups[0])).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.backup).st_mode), 0o700)
        with open(os.path.join(self.backup, backups[0]), "rb") as fh:
            self.assertEqual(fh.read(), old)
        self.assertEqual(stat.S_IMODE(os.stat(self.journal).st_mode), 0o600)
        with open(self.journal, encoding="utf-8") as fh:
            journal = json.load(fh)
        self.assertEqual(journal["steps"][0]["before_sha"], edits.sha256_bytes(old))
        self.assertEqual(journal["done"], [0])

    def test_retag_applies(self):
        # Given
        path = self.add("private", "one")
        record = make_record("retag", [self.target("private", "one")], {"tags_add": ["gamma"], "tags_remove": ["alpha"]})

        # When
        self.run_apply(record)

        # Then
        with open(path, "rb") as fh:
            self.assertIn(b"\ntags: [beta, gamma]\n", fh.read())

    def test_rewrite_applies(self):
        # Given
        path = self.add("private", "one")
        record = make_record("rewrite", [self.target("private", "one")], {"description": "Sharper", "body": "Only this.\n"})

        # When
        self.run_apply(record)

        # Then
        with open(path, "rb") as fh:
            self.assertTrue(fh.read().endswith(b"\n---\n\nOnly this.\n"))

    def merge_record(self):
        self.add("private", "keep")
        self.add("private", "retire", mode=0o600)
        return make_record("merge", [self.target("private", "keep"), self.target("private", "retire")],
                           {"keep": "keep", "retire": "retire", "description": "Merged", "body": "Merged body.\n"})

    def test_merge_applies_and_archives_with_parent_modes(self):
        # Given
        record = self.merge_record()
        os.chmod(os.path.join(self.kb, "private", "rules"), 0o750)
        before = self.snapshot()
        retire_bytes = before[self.path("private", "retire")]

        # When
        self.run_apply(record)

        # Then
        archived = os.path.join(self.kb, "private", "archive", "rules", "retire.md")
        self.assertFalse(os.path.exists(self.path("private", "retire")))
        with open(archived, "rb") as fh:
            self.assertEqual(fh.read(), retire_bytes)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(archived)).st_mode), 0o750)
        self.assertEqual(stat.S_IMODE(os.stat(archived).st_mode), 0o600)
        self.assertEqual(len(self.files()), len(before))
        with open(self.path("private", "keep"), "rb") as fh:
            self.assertIn(b"description: Merged\n", fh.read())

    def path(self, store, slug, folder="rules"):
        return os.path.join(self.kb, edits.STORE_DIRS[store], folder, slug + ".md")

    def prune_record(self):
        self.add("private", "gone")
        self.add("private", "home")
        salvage = dict(self.target("private", "home"), addition="Fact worth keeping.")
        return make_record("prune", [self.target("private", "gone")], {"salvage": [salvage]})

    def test_prune_applies_salvage_then_archive(self):
        # Given
        record = self.prune_record()
        old = self.snapshot()[self.path("private", "home")]

        # When
        self.run_apply(record)

        # Then
        with open(self.path("private", "home"), "rb") as fh:
            self.assertEqual(fh.read(), old + b"\n## Addition (kb-learn upkeep, from gone, 2026-03-04)\n\nFact worth keeping.\n")
        self.assertTrue(os.path.exists(os.path.join(self.kb, "private", "archive", "rules", "gone.md")))
        self.assertFalse(os.path.exists(self.path("private", "gone")))

    def test_sha_mismatch_refuses_with_nothing_written(self):
        # Given
        record = self.prune_record()
        steps = edits.plan(self.kb, record, DAY)
        with open(self.path("private", "gone"), "ab") as fh:
            fh.write(b"changed\n")
        before = self.snapshot()

        # When / Then
        with self.assertRaises(edits.EditError):
            edits.apply(steps, self.backup, self.journal)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(os.path.exists(self.backup))
        self.assertFalse(os.path.exists(self.journal))

    def test_expected_before_mismatch_refuses_with_nothing_written(self):
        # Given
        record = self.shorten_record()
        steps = edits.plan(self.kb, record, DAY)
        before = self.snapshot()

        # When / Then
        with self.assertRaises(edits.EditError):
            edits.apply(steps, self.backup, self.journal, {("one", "private"): "0" * 64})
        self.assertEqual(self.snapshot(), before)

    def test_interrupted_apply_resumes_and_ends_identical(self):
        # Given
        record = self.prune_record()
        steps = edits.plan(self.kb, record, DAY)
        edits._write_journal(self.journal, edits._journal_rows(steps), [])
        edits._make_private_dir(self.backup)
        edits._write_edit(steps[0])

        # When
        edits.apply(steps, self.backup, self.journal)
        after_first = self.snapshot()
        edits.apply(steps, self.backup, self.journal)

        # Then
        self.assertEqual(self.snapshot(), after_first)
        self.assertTrue(os.path.exists(os.path.join(self.kb, "private", "archive", "rules", "gone.md")))
        self.assertFalse(os.path.exists(self.path("private", "gone")))
        with open(self.path("private", "home"), "rb") as fh:
            self.assertEqual(fh.read().count(b"## Addition"), 1)

    def test_resume_after_the_archive_step_is_a_no_op(self):
        # Given
        record = self.merge_record()
        steps = self.run_apply(record)
        after = self.snapshot()

        # When
        edits.apply(steps, self.backup, self.journal)

        # Then
        self.assertEqual(self.snapshot(), after)

    def test_archive_refuses_an_existing_destination(self):
        # Given
        record = self.prune_record()
        steps = edits.plan(self.kb, record, DAY)
        self.add("private", "gone", b"squatter\n", folder="archive/rules")
        before = self.snapshot()

        # When / Then
        with self.assertRaises(edits.EditError):
            edits.apply(steps, self.backup, self.journal)
        self.assertEqual(self.snapshot(), before)

    def test_no_temp_file_is_left_behind(self):
        # Given
        record = self.shorten_record()

        # When
        self.run_apply(record)

        # Then
        names = os.listdir(os.path.join(self.kb, "private", "rules"))
        self.assertEqual(names, ["one.md"])


class PreviewTest(EditsCase):
    def test_preview_rows_follow_apply_order(self):
        # Given
        self.add("private", "gone")
        self.add("private", "home")
        salvage = dict(self.target("private", "home"), addition="Fact.")
        record = make_record("prune", [self.target("private", "gone")], {"salvage": [salvage]})

        # When
        rows = edits.preview(self.kb, record, DAY)

        # Then
        self.assertEqual([(r["slug"], r["action"], r["changed"]) for r in rows],
                         [("home", "append", False), ("gone", "archive", False)])
        self.assertEqual(rows[1]["diff"], ["rename rules/gone.md -> archive/rules/gone.md"])
        self.assertEqual([line for line in rows[0]["diff"] if line.startswith("+## Addition")], ["+## Addition (kb-learn upkeep, from gone, 2026-03-04)"])
        self.assertTrue(rows[0]["diff"][0].startswith("--- "))

    def test_preview_flags_a_changed_file(self):
        # Given
        record = self.shorten_record()
        with open(self.path("private", "one"), "ab") as fh:
            fh.write(b"Extra.\n")

        # When
        rows = edits.preview(self.kb, record, DAY)

        # Then
        self.assertTrue(rows[0]["changed"])
        self.assertEqual(rows[0]["action"], "edit")

    def path(self, store, slug, folder="rules"):
        return os.path.join(self.kb, edits.STORE_DIRS[store], folder, slug + ".md")

    def test_unified_diff_labels_both_sides(self):
        # Given
        before = "a\nb\n"
        after = "a\nc\n"

        # When
        diff = edits.unified_diff(before, after, "rules/x.md")

        # Then
        self.assertEqual(diff[:2], ["--- a/rules/x.md", "+++ b/rules/x.md"])
        self.assertIn("-b", diff)
        self.assertIn("+c", diff)


if __name__ == "__main__":
    unittest.main()
