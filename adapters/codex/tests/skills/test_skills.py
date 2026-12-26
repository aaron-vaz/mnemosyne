import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import report

CLONE = Path(__file__).resolve().parents[4]
SCRIPT = CLONE / "adapters/codex/skills/build_skills.py"


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def skill(directory, name, description="Use when testing."):
    put(directory / "SKILL.md", f"---\nname: {name}\ndescription: {description}\n---\nBody of {name}.\n")


def rule(path, glob):
    put(path, f'---\npaths:\n  - "{glob}"\n---\n# Rules\n')


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home, self.root, self.out = self.tmp / "home", self.tmp / "root", self.tmp / "out"
        self.home.mkdir()
        self.overlay = self.home / ".config/mnemosyne/overlays/one"
        self.user_skills = self.home / ".agents/skills"
        for name in ("adapters/claude/gen-config.py", "adapters/codex/skills/plugins.policy",
                     "adapters/codex/skills/lang.tsv"):
            put(self.root / name, (CLONE / name).read_text(encoding="utf-8"))
        put(self.root / "adapters/claude/settings.json", "{}")
        skill(self.root / "skills/own", "own")

    def build(self, root=None, out=None, ok=True, **env):
        done = subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPT), "--root", str(root or self.root),
             "--home", str(self.home), "--out", str(out or self.out)],
            capture_output=True, text=True, env={**os.environ, **env})
        self.assertEqual(done.returncode == 0, ok, done.stderr)
        return done.stderr

    def emitted(self, out=None):
        return sorted(p.name for p in ((out or self.out) / "agents-skills").iterdir())

    def report(self):
        return (self.out / "skills-report.txt").read_text(encoding="utf-8")

    def snapshot(self):
        found = {}
        for path in sorted(self.out.rglob("*")):
            key = str(path.relative_to(self.out))
            found[key] = os.readlink(path) if path.is_symlink() else path.is_file() and path.read_bytes()
        return found


class RepoTest(Base):
    def test_real_clone_builds_without_claude(self):
        # Given
        # a home with no Claude install and no overlay
        # When
        stderr = self.build(root=CLONE)
        # Then
        self.assertEqual(["lang-java", "lang-kotlin", "lang-python", "lang-spring"], self.emitted())
        self.assertIn("repo skills/deslop", self.report())
        self.assertIn("no Claude plugin data", self.report())
        self.assertNotIn("WARNING", stderr)
        body = (self.out / "agents-skills/lang-kotlin/SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("paths:", body)
        self.assertIn("*.kts", body)

    def test_git_clone_ignores_untracked_skills(self):
        # Given
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "add", "skills/own"], check=True)
        skill(self.root / "skills/local", "local")
        skill(self.overlay / "skills/local", "local")
        # When
        self.build()
        # Then
        self.assertEqual(["local"], self.emitted())
        self.assertIn("repo skills/own", self.report())


class OverlayTest(Base):
    def test_new_colliding_replaced_and_broken_skills(self):
        # Given
        skill(self.root / "skills/gone", "gone")
        skill(self.tmp / "elsewhere/fresh", "fresh")
        (self.overlay / "skills").mkdir(parents=True)
        (self.overlay / "skills/fresh").symlink_to(self.tmp / "elsewhere/fresh")
        (self.overlay / "skills/dead").symlink_to(self.tmp / "nowhere")
        skill(self.overlay / "skills/own", "own")
        skill(self.overlay / "skills/gone", "gone")
        put(self.overlay / "skills/bare/SKILL.md", "no frontmatter\n")
        put(self.overlay / "adapters/claude/exclude", "skills/gone\nskills/fresh\n")
        # When
        stderr = self.build()
        # Then
        self.assertEqual(["fresh", "gone"], self.emitted())
        self.assertEqual(str(self.tmp / "elsewhere/fresh"), os.readlink(self.out / "agents-skills/fresh"))
        self.assertIn("own: kept repo skills/own", self.report())
        self.assertIn("skills/dead\tdangling symlink", self.report())
        self.assertIn("skills/bare\tno frontmatter", self.report())
        self.assertIn("skills/own: the name is taken", stderr)

    def test_first_overlay_wins_items_and_later_overlay_replaces_rows(self):
        # Given
        later = self.overlay.parent / "two"
        skill(self.overlay / "skills/same", "same", "first")
        skill(later / "skills/same", "same", "second")
        rule(self.overlay / "adapters/claude/rules/go.md", "**/*.go")
        rule(later / "adapters/claude/rules/go.md", "**/*.mod")
        put(self.overlay / "adapters/codex/lang.tsv", "go.md|First words.\n")
        put(later / "adapters/codex/lang.tsv", "go.md|Second words.\n")
        # When
        stderr = self.build()
        # Then
        self.assertIn("first", (self.out / "agents-skills/same/SKILL.md").read_text(encoding="utf-8"))
        text = (self.out / "agents-skills/lang-go/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("lang-go\trank=0\toverlay one rule go.md", self.report())
        self.assertIn("Second words.", text)
        self.assertIn("overlay two skills/same: the name is taken", stderr)
        self.assertIn("overlay two rule go.md: the name is taken", stderr)

    def test_path_scoped_rules(self):
        # Given
        rule(self.overlay / "adapters/claude/rules/go.md", "**/*.go")
        rule(self.overlay / "adapters/claude/rules/java.md", "**/*.java")
        rule(self.root / "adapters/claude/rules/kotlin.md", "**/*.kt")
        put(self.overlay / "adapters/claude/rules/plain.md", "# no paths\n")
        put(self.overlay / "adapters/claude/exclude", "rules/kotlin.md\n")
        put(self.overlay / "adapters/codex/lang.tsv", "java.md|Overlay words for Java.\n")
        # When
        self.build()
        # Then
        self.assertEqual(["lang-go", "lang-java"], self.emitted())
        self.assertIn("files that match **/*.go.", (self.out / "agents-skills/lang-go/SKILL.md").read_text())
        self.assertIn("Overlay words for Java.", (self.out / "agents-skills/lang-java/SKILL.md").read_text())

    def test_hidden_and_dangling_rules_hide_nothing(self):
        # Given
        rule(self.overlay / "adapters/claude/rules/go.md", "**/*.go")
        rule(self.overlay / "adapters/claude/rules/._go.md", "**/*.go")
        later = self.overlay.parent / "two/adapters/claude/rules"
        later.mkdir(parents=True)
        (later / "go.md").symlink_to(self.tmp / "nowhere")
        # When
        stderr = self.build()
        # Then
        self.assertEqual(["lang-go"], self.emitted())
        self.assertIn("overlay two rule go.md: dangling symlink", stderr)

    def test_link_from_an_earlier_activation_is_still_emitted(self):
        # Given
        skill(self.overlay / "skills/x", "x")
        self.build()
        self.user_skills.mkdir(parents=True)
        (self.user_skills / "x").symlink_to(self.out / "agents-skills/x")
        # When
        self.build()
        # Then
        self.assertEqual(["x"], self.emitted())

    def test_skill_that_lives_in_the_user_skills_dir_is_not_emitted(self):
        # Given
        skill(self.user_skills / "there", "there")
        (self.overlay / "skills").mkdir(parents=True)
        (self.overlay / "skills/there").symlink_to(self.user_skills / "there")
        # When
        self.build()
        # Then
        self.assertEqual([], self.emitted())
        self.assertIn("already installed in the Codex user skills dir", self.report())

    def test_bad_policy_row_fails_with_the_file(self):
        # Given
        put(self.overlay / "adapters/codex/plugins.policy", "# rows\np|ship||reason\n")
        # When
        stderr = self.build(ok=False)
        # Then
        self.assertIn("plugins.policy:2: rank", stderr)
        self.assertTrue(stderr.startswith("build-skills: "))
        self.assertFalse(self.out.exists())


class PluginTest(Base):
    def setUp(self):
        super().setUp()
        self.installed = {}

    def plugin(self, name, *skills, description="Use when testing."):
        directory = self.tmp / "cache" / name
        for item in skills:
            skill(directory / "skills" / item, item, description)
        self.installed[f"{name}@market"] = [{"installPath": str(directory)}]
        return directory

    def install(self, enabled, rows):
        put(self.home / ".claude/plugins/installed_plugins.json",
            json.dumps({"version": 2, "plugins": self.installed}))
        put(self.root / "adapters/claude/settings.json",
            json.dumps({"enabledPlugins": {f"{n}@market": on for n, on in enabled.items()}}))
        put(self.overlay / "adapters/codex/plugins.policy", rows)

    def test_ship_skip_required_unclassified_and_missing(self):
        # Given
        self.plugin("shipped", "alpha", "shared")
        self.plugin("second", "shared", "beta")
        self.plugin("skipped", "nope")
        self.plugin("needed", "wanted", "extra")
        self.plugin("unknown", "nope2")
        self.plugin("off", "nope3")
        self.installed["broken@market"] = [{}]
        self.install(
            {"shipped": True, "second": True, "skipped": True, "unknown": True, "off": False, "broken": True},
            "shipped|ship|1|r\nsecond|ship|2|r\nskipped|skip||why not\nneeded|required|3|r|wanted,ghost\n"
            "off|ship|1|r\nbroken|ship|1|r\nabsent|required|1|r\n")
        # When
        stderr = self.build()
        # Then
        self.assertEqual(["alpha", "beta", "shared", "wanted"], self.emitted())
        self.assertEqual(str(self.tmp / "cache/shipped/skills/shared"), os.readlink(self.out / "agents-skills/shared"))
        for expected in ("plugin unknown is enabled but has no row", "broken@market has no installed",
                         "required plugin absent is not installed", "has no skill ghost"):
            self.assertIn(expected, stderr)
        self.assertIn("skipped@market\tskip\twhy not", self.report())
        self.assertIn("off@market\tdisabled", self.report())

    def test_broken_plugin_data_is_a_warning(self):
        # Given
        put(self.home / ".claude/plugins/installed_plugins.json", "{not json")
        # When
        stderr = self.build()
        # Then
        self.assertIn("plugin skills skipped", stderr)

    def test_compaction_determinism_and_moved_output(self):
        # Given
        long = "Use when testing. " + "word " * 200
        directory = self.plugin("shipped", "alpha", "beta", description=f">\n  {long}")
        put(directory / "skills/alpha/ref/note.md", "note\n")
        put(directory / "shared.md", "shared\n")
        (directory / "skills/alpha/shared.md").symlink_to("../../shared.md")
        skill(self.overlay / "skills/mine", "mine", long)
        self.install({"shipped": True}, "shipped|ship|1|r\n")
        # When
        self.build(SKILLS_BUDGET_TOKENS="400")
        first = self.snapshot()
        self.build(SKILLS_BUDGET_TOKENS="400")
        second = self.snapshot()
        moved = self.tmp / "moved"
        self.out.rename(moved)
        # Then
        self.assertEqual(first, second)
        self.assertEqual(["alpha", "beta", "mine"], self.emitted(moved))
        text = (moved / "agents-skills/alpha/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Original invocation guidance: " + long.strip(), text)
        self.assertIn("Body of alpha.", text)
        head = text.split("---")[1]
        self.assertLess(len(head), 320)
        self.assertNotIn("\n  ", head)
        self.assertEqual("note\n", (moved / "agents-skills/alpha/ref/note.md").read_text())
        self.assertEqual("shared\n", (moved / "agents-skills/alpha/shared.md").read_text())
        self.assertIn("Body of mine.", (moved / "agents-skills/mine/SKILL.md").read_text())

    def test_impossible_budget_fails_and_keeps_the_old_output(self):
        # Given
        self.plugin("shipped", "alpha", description="word " * 100)
        self.install({"shipped": True}, "shipped|ship|1|r\n")
        self.build()
        # When
        stderr = self.build(ok=False, SKILLS_BUDGET_TOKENS="10")
        # Then
        self.assertIn("no skills shed", stderr)
        self.assertEqual(["alpha"], self.emitted())


if __name__ == "__main__":
    report.run()
