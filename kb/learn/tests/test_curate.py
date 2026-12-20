"""Tests for the upkeep store half (curate.py). Run: python3 -I kb/learn/tests/test_curate.py

Everything runs in temp dirs. Fixtures are invented and no test touches real state or the live KB.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
LEARN = os.path.dirname(HERE)
sys.path.insert(0, LEARN)

import curate  # noqa: E402
import judge  # noqa: E402
import review  # noqa: E402

BATCH = "m3f9a01b"
SHA = "a" * 64
SHA_B = "b" * 64
CREATED = "2026-03-04T10:00:00Z"


def target(slug="alpha-rule", store="public", sha=SHA):
    return {"slug": slug, "store": store, "sha256": sha, "rel": "rules/%s.md" % slug}


def signals(**over):
    values = {"window_days": 30, "coverage_days": 40, "pushes": 5, "push_sessions": 3, "opens": 0,
              "co_open_sessions": 0, "searches_empty": 0, "query_sessions": 0, "description_chars": 250,
              "overlap": 0.0, "similarity_method": "none"}
    values.update(over)
    return values


CHANGES = {
    "shorten": {"description": "A shorter description."},
    "retag": {"tags_add": ["git"], "tags_remove": ["old-tag"]},
    "rewrite": {"description": "A clearer description.", "body": "Line one.\n\n**Why:** because.\n**How to apply:** do it."},
    "merge": {"keep": "alpha-rule", "retire": "beta-rule", "description": "Merged description.", "body": "Merged body."},
    "prune": {"salvage": [{"slug": "gamma-rule", "store": "public", "sha256": SHA_B, "rel": "rules/gamma-rule.md",
                           "addition": "A fact worth keeping."}]},
    "gap": {"query": "how to rotate the token", "searches": 3, "sessions": 2},
}
REASON = {"shorten": "long_description", "retag": "missed_open", "rewrite": "pushed_not_opened",
          "merge": "co_opened_similar", "prune": "never_surfaced", "gap": "zero_result_query"}


def record(kind="shorten", **over):
    if kind == "merge":
        targets = [target("alpha-rule"), target("beta-rule", sha=SHA_B)]
    elif kind == "gap":
        targets = []
    elif kind == "retag":
        targets = [target(store="private")]
    else:
        targets = [target()]
    rec = {"kind": kind, "targets": targets, "reason": REASON[kind], "signals": signals(),
           "change": copy.deepcopy(CHANGES[kind]), "note": "", "leak_flag": False, "leak_reasons": [],
           "private_input": False, "model": "" if kind == "gap" else "sonnet", "batch": BATCH,
           "created_at": CREATED}
    rec.update(over)
    return rec


class TempCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="test-curate-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state = os.path.join(self.tmp, "state")
        os.mkdir(self.state, 0o700)


class ValidateTest(TempCase):
    def test_accepts_one_valid_record_per_kind(self):
        for kind in curate.KINDS:
            # Given
            rec = record(kind)
            # When
            result = curate.validate_curation(rec, BATCH)
            # Then
            self.assertEqual(result["kind"], kind)

    def test_rejects_a_retag_of_a_public_entry(self):
        # Given
        rec = record("retag", targets=[target(store="public")])
        # When
        with self.assertRaises(curate.Invalid) as caught:
            curate.validate_curation(rec, BATCH)
        # Then
        self.assertEqual("a retag is only for a private entry", str(caught.exception))

    def test_rejects_a_merge_across_stores(self):
        # Given
        rec = record("merge", targets=[target("alpha-rule", store="private"), target("beta-rule", sha=SHA_B)])
        # When
        with self.assertRaises(curate.Invalid) as caught:
            curate.validate_curation(rec, BATCH)
        # Then
        self.assertEqual("a merge across stores", str(caught.exception))

    def test_accepts_a_merge_inside_the_private_store(self):
        # Given
        rec = record("merge", targets=[target("alpha-rule", store="private"),
                                       target("beta-rule", store="private", sha=SHA_B)])
        # When
        result = curate.validate_curation(rec, BATCH)
        # Then
        self.assertEqual("merge", result["kind"])

    def test_rejects_a_private_prune_that_salvages_into_a_public_entry(self):
        # Given
        rec = record("prune", targets=[target(store="private")])
        # When
        with self.assertRaises(curate.Invalid) as caught:
            curate.validate_curation(rec, BATCH)
        # Then
        self.assertEqual("a private entry salvages only into private entries", str(caught.exception))

    def test_accepts_a_private_prune_that_salvages_into_a_private_entry(self):
        # Given
        rec = record("prune", targets=[target(store="private")])
        rec["change"]["salvage"][0]["store"] = "private"
        # When
        result = curate.validate_curation(rec, BATCH)
        # Then
        self.assertEqual("prune", result["kind"])

    def test_kinds_are_the_six(self):
        # Given
        # constants only
        # When
        kinds = curate.KINDS
        # Then
        self.assertEqual(set(kinds), set(curate.CHANGE_KEYS))
        self.assertEqual(len(curate.SIGNAL_KEYS), 11)

    def test_rejects_extra_and_missing_keys(self):
        # Given
        extra = record(extra="x")
        missing = record()
        del missing["note"]
        # When / Then
        for bad in (extra, missing, [], None):
            with self.assertRaises(curate.Invalid):
                curate.validate_curation(bad, BATCH)

    def test_rejects_bad_enums(self):
        for field, value in (("kind", "delete"), ("reason", "because"), ("kind", ["shorten"])):
            # Given
            rec = record()
            rec[field] = value
            # When / Then
            with self.assertRaises(curate.Invalid):
                curate.validate_curation(rec, BATCH)

    def test_rejects_bad_signals(self):
        bad = [signals(extra=1), signals(pushes=True), signals(pushes=-1), signals(pushes=1.5),
               signals(overlap=True), signals(overlap=-0.1), signals(similarity_method="fuzzy"),
               signals(overlap=float("nan"))]
        missing = signals()
        del missing["opens"]
        bad.append(missing)
        for value in bad:
            # Given
            rec = record(signals=value)
            # When / Then
            with self.assertRaises(curate.Invalid):
                curate.validate_curation(rec, BATCH)

    def test_accepts_int_and_float_overlap(self):
        for value in (0, 1, 0.5):
            # Given
            rec = record(signals=signals(overlap=value))
            # When
            result = curate.validate_curation(rec, BATCH)
            # Then
            self.assertEqual(result["signals"]["overlap"], value)

    def test_rejects_bad_target_fields(self):
        cases = [
            dict(slug="Bad_Slug"), dict(slug="ab"), dict(store="shared"), dict(sha256="A" * 64),
            dict(sha256="a" * 63), dict(rel="../x.md"), dict(rel="/x.md"), dict(rel="x.txt"),
            dict(rel="rules/../x.md"), dict(rel="rules//x.md"), dict(rel="a\\b.md"), dict(rel="./x.md"),
            dict(rel=5), dict(sha256=True),
        ]
        for change in cases:
            # Given
            item = target()
            item.update(change)
            rec = record(targets=[item])
            # When / Then
            with self.assertRaises(curate.Invalid, msg=str(change)):
                curate.validate_curation(rec, BATCH)

    def test_rejects_target_with_extra_key(self):
        # Given
        item = target()
        item["path"] = "/etc/passwd"
        rec = record(targets=[item])
        # When / Then
        with self.assertRaises(curate.Invalid):
            curate.validate_curation(rec, BATCH)

    def test_rejects_wrong_target_counts(self):
        cases = [("shorten", []), ("shorten", [target(), target("beta-rule")]), ("prune", []),
                 ("merge", [target()]), ("gap", [target()]), ("retag", [target(), target("beta-rule")])]
        for kind, targets in cases:
            # Given
            rec = record(kind, targets=targets)
            # When / Then
            with self.assertRaises(curate.Invalid, msg=kind):
                curate.validate_curation(rec, BATCH)

    def test_rejects_mismatched_merge_keep_retire(self):
        for change in ({"keep": "beta-rule", "retire": "alpha-rule"}, {"keep": "alpha-rule", "retire": "other-rule"},
                       {"keep": "alpha-rule", "retire": "alpha-rule"}):
            # Given
            rec = record("merge")
            rec["change"].update(change)
            # When / Then
            with self.assertRaises(curate.Invalid):
                curate.validate_curation(rec, BATCH)

    def test_rejects_merge_of_one_entry_twice(self):
        # Given
        rec = record("merge", targets=[target("alpha-rule"), target("alpha-rule")])
        rec["change"]["retire"] = "alpha-rule"
        # When / Then
        with self.assertRaises(curate.Invalid):
            curate.validate_curation(rec, BATCH)

    def test_rejects_bad_change_shapes(self):
        cases = [
            ("shorten", {"description": "x", "body": "y"}),
            ("shorten", {"description": "two\nlines"}),
            ("shorten", {"description": "d" * (review.MAX_DESCRIPTION + 1)}),
            ("shorten", {"description": " "}),
            ("retag", {"tags_add": ["Bad Tag"], "tags_remove": []}),
            ("retag", {"tags_add": ["-lead"], "tags_remove": []}),
            ("retag", {"tags_add": ["a" * 41], "tags_remove": []}),
            ("retag", {"tags_add": ["x"], "tags_remove": ["x"]}),
            ("retag", {"tags_add": [], "tags_remove": []}),
            ("retag", {"tags_add": ["t%d" % i for i in range(curate.MAX_TAGS + 1)], "tags_remove": []}),
            ("retag", {"tags_add": ["dup", "dup"], "tags_remove": []}),
            ("retag", {"tags_add": "git", "tags_remove": []}),
            ("rewrite", {"description": "d"}),
            ("rewrite", {"description": "d", "body": "b" * (curate.MAX_BODY + 1)}),
            ("rewrite", {"description": "d", "body": "# heading\ntext"}),
            ("rewrite", {"description": "d", "body": ""}),
            ("prune", {"salvage": "none"}),
            ("prune", {"salvage": [{}] * 4}),
            ("gap", {"query": "q", "searches": True, "sessions": 1}),
            ("gap", {"query": "q", "searches": 1, "sessions": -1}),
            ("gap", {"query": "q" * (curate.MAX_QUERY + 1), "searches": 1, "sessions": 1}),
            ("gap", {"query": "two\nlines", "searches": 1, "sessions": 1}),
            ("gap", {"query": "q", "searches": 1}),
        ]
        for kind, change in cases:
            # Given
            rec = record(kind, change=change)
            # When / Then
            with self.assertRaises(curate.Invalid, msg="%s %s" % (kind, str(change)[:60])):
                curate.validate_curation(rec, BATCH)

    def test_rejects_bad_salvage_items(self):
        good = CHANGES["prune"]["salvage"][0]
        cases = []
        for key, value in (("addition", "a" * (review.MAX_BODY_FIELD + 1)), ("addition", ""), ("rel", "../x.md"),
                           ("sha256", "z" * 64), ("store", "x"), ("slug", "No")):
            item = dict(good)
            item[key] = value
            cases.append([item])
        extra = dict(good)
        extra["more"] = 1
        cases.append([extra])
        cases.append([dict(good, slug="delta-rule"), dict(good, slug="delta-rule")])
        cases.append([dict(good, slug="alpha-rule")])
        for items in cases:
            # Given
            rec = record("prune", change={"salvage": items})
            # When / Then
            with self.assertRaises(curate.Invalid):
                curate.validate_curation(rec, BATCH)

    def test_accepts_prune_with_zero_to_three_salvage_items(self):
        for count in range(0, 4):
            # Given
            items = [dict(CHANGES["prune"]["salvage"][0], slug="item-%d" % n) for n in range(count)]
            rec = record("prune", change={"salvage": items})
            # When
            result = curate.validate_curation(rec, BATCH)
            # Then
            self.assertEqual(len(result["change"]["salvage"]), count)

    def test_rejects_bad_note_leak_and_model_fields(self):
        cases = [dict(note="n" * (curate.MAX_NOTE + 1)), dict(note="a\nb"), dict(note=5),
                 dict(leak_flag=1), dict(leak_flag=True), dict(leak_flag=False, leak_reasons=["pattern"]),
                 dict(leak_flag=True, leak_reasons=["other"]), dict(leak_flag=True, leak_reasons=["pattern", "pattern"]),
                 dict(private_input="yes"), dict(model="Bad Model"), dict(model=None),
                 dict(created_at="2026-03-04"), dict(created_at=5)]
        for change in cases:
            # Given
            rec = record(**change)
            # When / Then
            with self.assertRaises(curate.Invalid, msg=str(change)):
                curate.validate_curation(rec, BATCH)

    def test_accepts_leak_flag_with_reasons(self):
        # Given
        rec = record(leak_flag=True, leak_reasons=["private-input", "pattern"], private_input=True, note="ok")
        # When
        result = curate.validate_curation(rec, BATCH)
        # Then
        self.assertTrue(result["leak_flag"])

    def test_rejects_bad_batch(self):
        for batch, folder in (("M3F9A01B", "M3F9A01B"), ("m3f9a01", "m3f9a01"), ("x3f9a01b", "x3f9a01b"),
                              (BATCH, "m0000000"), (None, BATCH)):
            # Given
            rec = record(batch=batch)
            # When / Then
            with self.assertRaises(curate.Invalid):
                curate.validate_curation(rec, folder)

    def test_new_batch_and_ids_fit_the_judge_id_pattern(self):
        for _ in range(20):
            # Given
            batch = curate.new_batch()
            # When
            matched = curate.BATCH_RE.fullmatch(batch)
            # Then
            self.assertTrue(matched, batch)
            self.assertTrue(judge.ID_RE.fullmatch(batch + "-12"))

    def test_limits_have_the_judge_shape(self):
        # Given
        # constants only
        # When / Then
        for key, (default, low, high) in curate.CURATE_LIMITS.items():
            self.assertTrue(low <= default <= high, key)
        self.assertEqual(set(curate.CURATE_LIMITS), {"curate_interval_days", "curate_max_calls",
                                                     "curate_max_usd_per_call"})


class StageAndScanTest(TempCase):
    def test_missing_root_scans_empty(self):
        # Given
        # no curation folder
        # When
        found = curate.scan_curation(self.state)
        # Then
        self.assertEqual(found, [])

    def test_stage_modes_ids_and_scan_round_trip(self):
        # Given
        records = [record("shorten"), record("gap")]
        # When
        ids = curate.stage_batch(self.state, records)
        # Then
        self.assertEqual(ids, [BATCH + "-1", BATCH + "-2"])
        root = os.path.join(self.state, "curation")
        self.assertEqual(stat.S_IMODE(os.stat(root).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(root, BATCH)).st_mode), 0o700)
        for number in (1, 2):
            path = os.path.join(root, BATCH, "%d.json" % number)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual([n for n in os.listdir(root)], [BATCH])
        for item_id in ids:
            self.assertTrue(judge.ID_RE.fullmatch(item_id))
        found = curate.scan_curation(self.state)
        self.assertEqual([c.id for c in found], ids)
        self.assertEqual([c.number for c in found], [1, 2])
        self.assertEqual([None, None], [c.problem for c in found])
        self.assertEqual(found[1].record["kind"], "gap")

    def test_stage_refuses_an_existing_batch_and_leaves_no_temp_dir(self):
        # Given
        curate.stage_batch(self.state, [record()])
        # When
        with self.assertRaises(review.ReviewError):
            curate.stage_batch(self.state, [record()])
        # Then
        self.assertEqual(os.listdir(os.path.join(self.state, "curation")), [BATCH])

    def test_stage_validates_before_writing(self):
        # Given
        bad = record("retag", change={"tags_add": [], "tags_remove": []})
        # When
        with self.assertRaises(curate.Invalid):
            curate.stage_batch(self.state, [record(), bad])
        # Then
        self.assertFalse(os.path.exists(os.path.join(self.state, "curation", BATCH)))

    def test_stage_refuses_mixed_batches(self):
        # Given
        records = [record(), record(batch="m0000000")]
        # When / Then
        with self.assertRaises(curate.Invalid):
            curate.stage_batch(self.state, records)

    def test_stage_nothing_returns_no_ids(self):
        # Given
        # an empty list
        # When
        ids = curate.stage_batch(self.state, [])
        # Then
        self.assertEqual(ids, [])
        self.assertFalse(os.path.exists(os.path.join(self.state, "curation")))

    def test_scan_reports_foreign_files_and_bad_folders(self):
        # Given
        curate.stage_batch(self.state, [record()])
        root = os.path.join(self.state, "curation")
        with open(os.path.join(root, BATCH, "notes.json"), "w") as fh:
            fh.write("{}")
        with open(os.path.join(root, BATCH, ".hidden.json"), "w") as fh:
            fh.write("{}")
        os.mkdir(os.path.join(root, ".tmp-abc"))
        os.mkdir(os.path.join(root, "evil dir"))
        with open(os.path.join(root, "plain.txt"), "w") as fh:
            fh.write("x")
        os.mkdir(os.path.join(root, "m1111111"))
        with open(os.path.join(root, "m1111111", "1.json"), "w") as fh:
            fh.write("not json")
        with open(os.path.join(root, "m1111111", "2.json"), "w") as fh:
            json.dump(record(batch="m2222222"), fh)
        # When
        found = curate.scan_curation(self.state)
        # Then
        problems = sorted(c.problem for c in found if c.problem)
        self.assertEqual(len(problems), 5)
        self.assertIn("unsafe folder name", problems)
        self.assertEqual(1, len([p for p in problems if p.startswith("unexpected file name")]))
        self.assertIn("not valid JSON", problems)
        self.assertIn("invalid batch", problems)
        valid = [c for c in found if c.record is not None]
        self.assertEqual([c.id for c in valid], [BATCH + "-1"])

    def test_scan_flags_a_symlinked_record(self):
        # Given
        curate.stage_batch(self.state, [record()])
        path = os.path.join(self.state, "curation", BATCH, "1.json")
        outside = os.path.join(self.tmp, "outside.json")
        os.rename(path, outside)
        os.symlink(outside, path)
        # When
        found = curate.scan_curation(self.state)
        # Then
        self.assertEqual([c.problem for c in found], ["not a regular file"])

    def test_scan_rejects_duplicate_json_keys(self):
        # Given
        root = os.path.join(self.state, "curation", BATCH)
        os.makedirs(root)
        with open(os.path.join(root, "1.json"), "w") as fh:
            fh.write('{"kind": "gap", "kind": "gap"}')
        # When
        found = curate.scan_curation(self.state)
        # Then
        self.assertEqual(found[0].problem, "not valid JSON")

    def test_find_curated(self):
        # Given
        curate.stage_batch(self.state, [record(), record("gap")])
        with open(os.path.join(self.state, "curation", BATCH, "2.json"), "w") as fh:
            fh.write("[]")
        # When
        good = curate.find_curated(self.state, BATCH + "-1")
        missing = curate.find_curated(self.state, BATCH + "-9")
        # Then
        self.assertEqual(good.record["kind"], "shorten")
        self.assertIsNone(missing)
        with self.assertRaises(curate.Invalid):
            curate.find_curated(self.state, BATCH + "-2")

    def test_pending_count_and_signatures_count_only_valid_records(self):
        # Given
        curate.stage_batch(self.state, [record("shorten"), record("gap"), record("merge")])
        with open(os.path.join(self.state, "curation", BATCH, "3.json"), "w") as fh:
            fh.write("{}")
        # When
        count = curate.count_pending(self.state)
        sigs = curate.pending_signatures(self.state)
        # Then
        self.assertEqual(count, 2)
        self.assertEqual(sigs, {curate.signature("shorten", ["alpha-rule"], ""),
                                curate.signature("gap", [], "how to rotate the token")})


class MemoryTest(TempCase):
    def entry(self, **over):
        item = {"id": BATCH + "-1", "kind": "shorten", "signature_sha256": SHA, "targets_sha256": SHA_B,
                "reason": "too vague", "time": CREATED}
        item.update(over)
        return item

    def test_signature_is_stable_under_slug_order_and_differs_by_input(self):
        # Given
        one = curate.signature("merge", ["b-rule", "a-rule"], "")
        two = curate.signature("merge", ["a-rule", "b-rule"], "")
        # When
        other_kind = curate.signature("retag", ["a-rule", "b-rule"], "")
        other_query = curate.signature("merge", ["a-rule", "b-rule"], "q")
        # Then
        self.assertEqual(one, two)
        self.assertEqual(len(one), 64)
        self.assertNotEqual(one, other_kind)
        self.assertNotEqual(one, other_query)

    def test_targets_hash_ignores_order_and_changes_with_bytes(self):
        # Given
        first, second = target("a-rule"), target("b-rule", sha=SHA_B)
        # When
        forward = curate.targets_hash([first, second])
        backward = curate.targets_hash([second, first])
        changed = curate.targets_hash([dict(first, sha256="c" * 64), second])
        # Then
        self.assertEqual(forward, backward)
        self.assertNotEqual(forward, changed)

    def test_rejected_round_trip(self):
        # Given
        missing = curate.load_rejected(self.state)
        records = [self.entry()]
        # When
        curate.save_rejected(self.state, records)
        loaded = curate.load_rejected(self.state)
        # Then
        self.assertEqual(missing, [])
        self.assertEqual(loaded, records)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.state, curate.REJECTED_NAME)).st_mode), 0o600)

    def test_rejected_file_is_strict(self):
        path = os.path.join(self.state, curate.REJECTED_NAME)
        bad_files = [
            "not json", "[]", '{"rejected": {}}', '{"rejected": [], "extra": 1}',
            json.dumps({"rejected": [self.entry(kind="delete")]}),
            json.dumps({"rejected": [self.entry(signature_sha256="xyz")]}),
            json.dumps({"rejected": [self.entry(time="yesterday")]}),
            json.dumps({"rejected": [self.entry(id="bad id")]}),
            json.dumps({"rejected": [self.entry(reason="a\nb")]}),
            json.dumps({"rejected": [self.entry(reason="r" * 201)]}),
            json.dumps({"rejected": [dict(self.entry(), extra="x")]}),
            json.dumps({"rejected": [self.entry(reason=5)]}),
        ]
        for text in bad_files:
            # Given
            with open(path, "w") as fh:
                fh.write(text)
            # When / Then
            with self.assertRaises(review.ReviewError, msg=text[:40]):
                curate.load_rejected(self.state)

    def test_save_rejected_refuses_a_bad_record(self):
        # Given
        bad = [self.entry(kind="nope")]
        # When / Then
        with self.assertRaises(review.ReviewError):
            curate.save_rejected(self.state, bad)
        self.assertFalse(os.path.exists(os.path.join(self.state, curate.REJECTED_NAME)))

    def test_is_suppressed_until_a_target_changes(self):
        # Given
        targets = [target("a-rule"), target("b-rule", sha=SHA_B)]
        memory = [self.entry(kind="merge", signature_sha256=curate.signature("merge", ["a-rule", "b-rule"], ""),
                             targets_sha256=curate.targets_hash(targets))]
        # When
        same = curate.is_suppressed(memory, "merge", ["b-rule", "a-rule"], "", targets)
        changed = curate.is_suppressed(memory, "merge", ["a-rule", "b-rule"], "",
                                       [dict(targets[0], sha256="c" * 64), targets[1]])
        other = curate.is_suppressed(memory, "retag", ["a-rule", "b-rule"], "", targets)
        empty = curate.is_suppressed([], "merge", ["a-rule", "b-rule"], "", targets)
        # Then
        self.assertTrue(same)
        self.assertFalse(changed)
        self.assertFalse(other)
        self.assertFalse(empty)


class PassStateTest(TempCase):
    def test_missing_state_is_blank(self):
        # Given
        # no state file
        # When
        data = curate.load_state(self.state)
        # Then
        self.assertEqual(data, {"last_pass": None, "last_result": None})

    def test_state_round_trip(self):
        # Given
        data = {"last_pass": CREATED, "last_result": "ok: staged 2"}
        # When
        curate.save_state(self.state, data)
        loaded = curate.load_state(self.state)
        # Then
        self.assertEqual(loaded, data)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.state, curate.STATE_NAME)).st_mode), 0o600)

    def test_state_file_is_strict(self):
        path = os.path.join(self.state, curate.STATE_NAME)
        for text in ("nope", "[]", "{}", '{"last_pass": null}', '{"last_pass": "now", "last_result": null}',
                     '{"last_pass": null, "last_result": 5}', '{"last_pass": null, "last_result": null, "x": 1}',
                     '{"last_pass": null, "last_result": "a\\nb"}'):
            # Given
            with open(path, "w") as fh:
                fh.write(text)
            # When / Then
            with self.assertRaises(review.ReviewError, msg=text):
                curate.load_state(self.state)

    def declined_item(self, **changes):
        item = {"signature_sha256": "a" * 64, "targets_sha256": "b" * 64, "time": CREATED}
        item.update(changes)
        return item

    def test_state_with_declined_round_trips(self):
        # Given
        data = {"last_pass": None, "last_result": None, "declined": [self.declined_item()]}
        # When
        curate.save_state(self.state, data)
        # Then
        self.assertEqual(curate.load_state(self.state), data)

    def test_old_state_without_declined_loads(self):
        # Given
        with open(os.path.join(self.state, curate.STATE_NAME), "w") as fh:
            fh.write('{"last_pass": null, "last_result": "ok"}')
        # When
        data = curate.load_state(self.state)
        # Then
        self.assertEqual([], data.get("declined", []))

    def test_a_bad_declined_entry_is_refused(self):
        bad_lists = [
            "x", [5], [self.declined_item(signature_sha256="nope")], [self.declined_item(time="now")],
            [dict(self.declined_item(), extra=1)], [{"signature_sha256": "a" * 64}],
            [self.declined_item()] * (curate.MAX_DECLINED + 1)]
        for bad in bad_lists:
            # Given
            data = {"last_pass": None, "last_result": None, "declined": bad}
            path = os.path.join(self.state, curate.STATE_NAME)
            with open(path, "w") as fh:
                fh.write(json.dumps(data))
            # When / Then
            with self.assertRaises(review.ReviewError, msg=repr(bad)):
                curate.load_state(self.state)
            with self.assertRaises(review.ReviewError, msg=repr(bad)):
                curate.save_state(self.state, data)

    def test_save_state_refuses_a_bad_shape(self):
        # Given
        bad = {"last_pass": "now", "last_result": None}
        # When / Then
        with self.assertRaises(review.ReviewError):
            curate.save_state(self.state, bad)


class LoadEntriesTest(TempCase):
    def setUp(self):
        super().setUp()
        self.kb = os.path.join(self.tmp, "kb")

    def write(self, store, relative, slug, description="Does a thing", extra="", body="Body text here."):
        folder = {"public": "entries", "private": "private"}[store]
        path = os.path.join(self.kb, folder, relative, slug + ".md")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        text = ("---\nname: %s\ndescription: %s\ntype: feedback\ntags: [git, hooks]\n%s---\n\n%s\n"
                % (slug, description, extra, body))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def test_loads_both_stores_with_the_entry_shape(self):
        # Given
        public = self.write("public", "rules", "alpha-rule", extra="critical: true\ndate: 2026-02-01\n")
        self.write("private", "projects/demo", "beta-note")
        # When
        entries = curate.load_entries(self.kb)
        # Then
        by_slug = {e["slug"]: e for e in entries}
        self.assertEqual(set(by_slug), {"alpha-rule", "beta-note"})
        alpha = by_slug["alpha-rule"]
        self.assertEqual(alpha["store"], "public")
        self.assertEqual(alpha["rel"], "rules/alpha-rule.md")
        self.assertEqual(by_slug["beta-note"]["rel"], "projects/demo/beta-note.md")
        self.assertEqual(by_slug["beta-note"]["store"], "private")
        self.assertEqual(alpha["description"], "Does a thing")
        self.assertEqual(alpha["tags"], ["git", "hooks"])
        self.assertEqual(alpha["type"], "feedback")
        self.assertTrue(alpha["critical"])
        self.assertEqual(alpha["date"], "2026-02-01")
        self.assertEqual(alpha["body_chars"], len(alpha["body"]))
        self.assertIsInstance(alpha["words"], frozenset)
        self.assertIn("thing", alpha["words"])
        self.assertEqual(alpha["sha256"], curate.file_sha256(public))
        self.assertEqual(alpha["path"], public)
        self.assertEqual(alpha["body"].strip(), "Body text here.")

    def test_skips_archive_symlinks_hidden_and_non_markdown(self):
        # Given
        self.write("public", "rules", "alpha-rule")
        self.write("public", "archive", "old-rule")
        self.write("public", "archive/rules", "older-rule")
        self.write("public", "projects/archive", "odd-rule")
        real = self.write("public", "rules", "real-rule")
        os.symlink(real, os.path.join(self.kb, "entries", "rules", "link-rule.md"))
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        shutil.copy(real, os.path.join(elsewhere, "far-rule.md"))
        os.makedirs(os.path.join(self.kb, "entries", "projects"), exist_ok=True)
        os.symlink(elsewhere, os.path.join(self.kb, "entries", "projects", "linked"))
        with open(os.path.join(self.kb, "entries", "rules", ".hidden.md"), "w") as fh:
            fh.write("---\nname: hidden\n---\nx\n")
        with open(os.path.join(self.kb, "entries", "rules", "notes.txt"), "w") as fh:
            fh.write("x")
        with open(os.path.join(self.kb, "entries", "rules", "AGENTS.md"), "w") as fh:
            fh.write("# agents\n")
        # When
        slugs = sorted(e["slug"] for e in curate.load_entries(self.kb))
        # Then
        self.assertEqual(slugs, ["alpha-rule", "real-rule"])

    def test_missing_stores_load_nothing_and_broken_entries_are_skipped(self):
        # Given
        os.makedirs(os.path.join(self.kb, "entries", "rules"))
        with open(os.path.join(self.kb, "entries", "rules", "broken-rule.md"), "w") as fh:
            fh.write("")
        # When
        entries = curate.load_entries(self.kb)
        empty = curate.load_entries(os.path.join(self.tmp, "nowhere"))
        # Then
        self.assertEqual(entries, [])
        self.assertEqual(empty, [])

    def test_a_symlinked_store_root_is_followed(self):
        # Given
        elsewhere = os.path.join(self.tmp, "private-elsewhere")
        os.makedirs(os.path.join(elsewhere, "rules"))
        with open(os.path.join(elsewhere, "rules", "secret-rule.md"), "w") as fh:
            fh.write("---\nname: secret-rule\ndescription: d\ntype: feedback\n---\nbody\n")
        os.makedirs(self.kb)
        os.symlink(elsewhere, os.path.join(self.kb, "private"))
        # When
        entries = curate.load_entries(self.kb)
        # Then
        self.assertEqual([(e["slug"], e["store"]) for e in entries], [("secret-rule", "private")])

    def test_file_sha256_refuses_a_symlink(self):
        # Given
        real = self.write("public", "rules", "alpha-rule")
        link = os.path.join(self.tmp, "link.md")
        os.symlink(real, link)
        # When / Then
        with self.assertRaises(OSError):
            curate.file_sha256(link)


if __name__ == "__main__":
    unittest.main()
