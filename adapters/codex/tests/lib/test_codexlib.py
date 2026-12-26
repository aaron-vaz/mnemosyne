import os
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ADAPTER = HERE.parents[1]
ROOT = ADAPTER.parents[1]
sys.path[:0] = [str(ADAPTER), str(HERE)]
import codexlib
import report


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()

    def put(self, relative, text):
        path = self.tmp / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def overlay(self, name, files):
        for relative, text in files.items():
            self.put(f"home/.config/mnemosyne/overlays/{name}/{relative}", text)


class Overlays(Base):
    def test_name_order_and_unresolved(self):
        # Given
        target = self.tmp / "elsewhere"
        target.mkdir()
        self.overlay("b", {"x": ""})
        (self.home / ".config/mnemosyne/overlays/a").symlink_to(target)

        # When
        found = codexlib.overlays(self.home)

        # Then
        self.assertEqual(["a", "b"], [p.name for p in found])
        self.assertTrue(found[0].is_symlink())

    def test_none(self):
        # Given
        # no overlay directory

        # When
        found = codexlib.overlays(self.home)

        # Then
        self.assertEqual([], found)

    def test_dangling_link_fails(self):
        # Given
        self.overlay("b", {"x": ""})
        (self.home / ".config/mnemosyne/overlays/a").symlink_to(self.tmp / "missing")

        # When / Then
        with self.assertRaisesRegex(codexlib.CodexError, "missing"):
            codexlib.overlays(self.home)

    def test_excludes_of_both_harnesses(self):
        # Given
        self.overlay("a", {"adapters/claude/exclude": "# note\nskills/x # why\n\n"})
        self.overlay("b", {"adapters/codex/exclude": "mcp/s"})

        # When
        found = codexlib.excludes(self.home)

        # Then
        self.assertEqual({"skills/x", "mcp/s"}, found)
        self.assertTrue(codexlib.is_excluded(self.home, "mcp/s"))
        self.assertFalse(codexlib.is_excluded(self.home, "mcp/t"))


class Inputs(Base):
    def test_merged_settings_uses_the_claude_merge(self):
        # Given
        self.put("root/adapters/claude/gen-config.py", (ROOT / "adapters/claude/gen-config.py").read_text())
        self.put("root/adapters/claude/settings.json", '{"permissions": {"deny": ["a"]}, "model": "x"}')
        self.overlay("a", {"adapters/claude/settings.json": '{"permissions": {"deny": ["b"]}, "model": "y"}'})

        # When
        merged = codexlib.merged_settings(self.tmp / "root", self.home)

        # Then
        self.assertEqual({"permissions": {"deny": ["a", "b"]}, "model": "y"}, merged)
        self.assertEqual([], list((self.tmp / "root").rglob("__pycache__")))

    def test_read_rows(self):
        # Given
        path = self.put("rows", "# c\n\na | b\n")

        # When
        rows = codexlib.read_rows(path, 2)

        # Then
        self.assertEqual([["a", "b"]], rows)

    def test_read_rows_names_the_bad_line(self):
        # Given
        path = self.put("rows", "a|b\nc\n")

        # When / Then
        with self.assertRaisesRegex(codexlib.CodexError, "rows:2"):
            codexlib.read_rows(path, 2)

    def test_models_overlay_replaces_by_key(self):
        # Given
        self.put("root/adapters/codex/models.map", "main=a:low\nsonnet=b:high\n")
        self.overlay("a", {"adapters/codex/models.map": "main=c:medium\n"})

        # When
        models = codexlib.models(self.tmp / "root", self.home)

        # Then
        self.assertEqual({"main": ("c", "medium"), "sonnet": ("b", "high")}, models)

    def test_repo_models_parse_and_review_differs_from_implementer(self):
        # Given
        # the shipped models.map

        # When
        models = codexlib.models(ROOT, self.home)

        # Then
        self.assertNotEqual(models["agent.implementer"][0], models["agent.change-reviewer"][0])

    def test_bad_model_row(self):
        # Given
        self.put("root/adapters/codex/models.map", "main=a\n")

        # When / Then
        with self.assertRaisesRegex(codexlib.CodexError, "models.map:1"):
            codexlib.models(self.tmp / "root", self.home)


class Frontmatter(Base):
    def test_subset(self):
        # Given
        text = ('---\nname: n\nquoted: "a \\"b\\""\nfolded: >-\n  one\n  two\nliteral: |\n  l1\n  l2\n'
                'items:\n  - a\n  - "b"\nflat:\n- c\ninline: [d, \'e\']\nplain: start\n  continued\n---\nbody\n')

        # When
        meta, body = codexlib.split_frontmatter(text)

        # Then
        self.assertEqual({"name": "n", "quoted": 'a "b"', "folded": "one two", "literal": "l1\nl2",
                          "items": ["a", "b"], "flat": ["c"], "inline": ["d", "e"], "plain": "start continued"}, meta)
        self.assertEqual("body\n", body)

    def test_absent_or_unterminated(self):
        # Given
        for text in ("# title\n", "---\nname: n\n"):
            # When
            result = codexlib.split_frontmatter(text)

            # Then
            self.assertEqual((None, text), result)


class Output(Base):
    def test_write_text_replaces_a_link_without_writing_its_target(self):
        # Given
        target = self.put("target", "keep")
        link = self.tmp / "link"
        link.symlink_to(target)

        # When
        codexlib.write_text(link, "new")

        # Then
        self.assertEqual("keep", target.read_text())
        self.assertEqual("new", link.read_text())
        self.assertFalse(link.is_symlink())
        self.assertEqual(0o644, os.stat(link).st_mode & 0o777)

    def test_toml_round_trip(self):
        # Given
        config = {"a b": 'q"uote' + chr(127), "t": {"x/y": [1, True, {"k": "v"}], "n": {}}}

        # When
        text = codexlib.toml_dumps(config)

        # Then
        self.assertEqual(config, tomllib.loads(text))

    def test_toml_rejects_unknown_type(self):
        # Given
        config = {"a": None}

        # When / Then
        with self.assertRaises(codexlib.CodexError):
            codexlib.toml_dumps(config)


report.run()
