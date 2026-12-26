import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ADAPTER = HERE.parents[1]
ROOT = ADAPTER.parents[1]
SCRIPT = ADAPTER / "agents" / "build_agents.py"
sys.path[:0] = [str(ADAPTER), str(HERE.parent / "lib")]
import codexlib
import report

AGENTS = "adapters/claude/agents"
MODELS = "opus=m-opus:high\nsonnet=m-sonnet:medium\nhaiku=m-haiku:low\n"


def agent(name, model="sonnet", tools="Read, Edit", body="Body.", description="Does a thing."):
    return f"---\nname: {name}\ndescription: {description}\nmodel: {model}\ntools: {tools}\n---\n\n{body}\n"


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.out = self.tmp / "out"
        self.put("root/adapters/codex/models.map", MODELS)

    def put(self, relative, text):
        path = self.tmp / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def overlay(self, name, files):
        for relative, text in files.items():
            self.put(f"clones/{name}/{relative}", text)
        link = self.home / ".config/mnemosyne/overlays" / name
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(self.tmp / "clones" / name)
        return self.tmp / "clones" / name

    def build(self, root=None):
        return subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPT), "--root", str(root or self.tmp / "root"),
             "--home", str(self.home), "--out", str(self.out)],
            capture_output=True, text=True)

    def built(self, root=None):
        result = self.build(root)
        self.assertEqual(0, result.returncode, result.stderr)
        agents = {p.stem: tomllib.loads(p.read_text(encoding="utf-8")) for p in (self.out / "agents").glob("*.toml")}
        return agents, result.stderr

    def assertFails(self, *fragments):
        result = self.build()
        self.assertNotEqual(0, result.returncode)
        lines = result.stderr.strip().split("\n")
        self.assertEqual(1, len(lines), result.stderr)
        self.assertTrue(lines[0].startswith("build-agents: "), lines[0])
        for fragment in fragments:
            self.assertIn(fragment, lines[0])
        self.assertFalse(self.out.exists())


class RepoAgents(Base):
    def test_every_repo_agent_converts(self):
        # Given
        expected = sorted(p.stem for p in (ROOT / AGENTS).glob("*.md"))
        models = codexlib.models(ROOT, self.home)

        # When
        agents, stderr = self.built(ROOT)

        # Then
        self.assertEqual(expected, sorted(agents))
        self.assertEqual("", stderr)
        for name, data in agents.items():
            meta, body = codexlib.split_frontmatter((ROOT / AGENTS / f"{name}.md").read_text(encoding="utf-8"))
            text = data["developer_instructions"]
            self.assertEqual(meta["description"], data["description"])
            self.assertEqual(models.get(f"agent.{name}") or models[meta["model"]],
                             (data["model"], data["model_reasoning_effort"]))
            self.assertIn("No outward writes", text)
            self.assertIn("Never kill processes by pattern", text)
            self.assertEqual("Edit" not in meta["tools"], "Read-only agent" in text, name)
            self.assertEqual(name == "impl-orchestrator", "You may spawn the Codex agents" in text, name)
            self.assertEqual(name == "impl-orchestrator", 'fork_turns="none"' in text, name)
            if name != "impl-orchestrator":
                self.assertIn(body.strip("\n"), text)

    def test_orchestrator_has_no_claude_model_instructions(self):
        # Given
        unsupported = ("model: opus", "model: fable", 'model: "opus"', "Explore")

        # When
        agents, _ = self.built(ROOT)

        # Then
        text = agents["impl-orchestrator"]["developer_instructions"]
        for fragment in unsupported:
            self.assertNotIn(fragment, text)
        self.assertIn("Omit `model` and `reasoning_effort`", text)
        self.assertIn("return the failure notes to the caller for escalation", text)
        self.assertIn("## Process", text)

    def test_reviewer_model_differs_from_implementer(self):
        # Given
        # the repo's models.map and no overlay

        # When
        agents, _ = self.built(ROOT)

        # Then
        self.assertNotEqual(agents["implementer"]["model"], agents["change-reviewer"]["model"])

    def test_gone_orchestrator_anchor_fails(self):
        source = (ROOT / AGENTS / "impl-orchestrator.md").read_text(encoding="utf-8")
        for anchor in ("## Model rules", "`model: opus`", "`model: fable`"):
            with self.subTest(anchor=anchor):
                # Given
                self.put(f"root/{AGENTS}/impl-orchestrator.md", source.replace(anchor, "gone"))

                # When
                # Then
                self.assertFails("impl-orchestrator.md", "Model rules")

    def test_rerun_is_identical_and_drops_stale_files(self):
        # Given
        self.built(ROOT)
        first = {p.name: p.read_bytes() for p in (self.out / "agents").iterdir()}
        self.put("out/agents/gone.toml", "x = 1\n")

        # When
        self.built(ROOT)

        # Then
        self.assertEqual(first, {p.name: p.read_bytes() for p in (self.out / "agents").iterdir()})


class Overlays(Base):
    def setUp(self):
        super().setUp()
        self.put(f"root/{AGENTS}/worker.md", agent("worker", body="Repo body."))

    def test_adds_a_symlinked_agent_with_its_row_and_conventions(self):
        # Given
        target = self.put("elsewhere/shared.md", agent("extra", model="opus", tools="Read, Grep"))
        clone = self.overlay("a", {
            "adapters/codex/models.map": "agent.extra=m-extra:max\n",
            "adapters/codex/agent-conventions.md": "Intro.\n\n## extra\n\nRead the rules.\n\n## worker\n\nRun the hook.\n",
        })
        (clone / AGENTS).mkdir(parents=True)
        (clone / AGENTS / "extra.md").symlink_to(target)

        # When
        agents, stderr = self.built()

        # Then
        self.assertEqual("", stderr)
        self.assertEqual(("m-extra", "max"), (agents["extra"]["model"], agents["extra"]["model_reasoning_effort"]))
        self.assertIn("**Conventions.** Read the rules.", agents["extra"]["developer_instructions"])
        self.assertIn("Read-only agent", agents["extra"]["developer_instructions"])
        self.assertIn("**Conventions.** Run the hook.", agents["worker"]["developer_instructions"])
        self.assertNotIn("Intro.", agents["worker"]["developer_instructions"])

    def test_repo_wins_a_same_name_with_a_warning(self):
        # Given
        self.overlay("a", {f"{AGENTS}/worker.md": agent("worker", body="Overlay body.")})

        # When
        agents, stderr = self.built()

        # Then
        self.assertIn("Repo body.", agents["worker"]["developer_instructions"])
        self.assertIn("build-agents: WARNING", stderr)

    def test_exclude_lets_the_overlay_agent_replace_the_repo_one(self):
        # Given
        self.overlay("a", {f"{AGENTS}/worker.md": agent("worker", body="Overlay body."),
                           "adapters/claude/exclude": "agents/worker.md  # replaced\n"})

        # When
        agents, stderr = self.built()

        # Then
        self.assertIn("Overlay body.", agents["worker"]["developer_instructions"])
        self.assertEqual("", stderr)

    def test_first_overlay_wins(self):
        # Given
        self.overlay("b", {f"{AGENTS}/extra.md": agent("extra", body="Second.")})
        self.overlay("a", {f"{AGENTS}/extra.md": agent("extra", body="First.")})

        # When
        agents, stderr = self.built()

        # Then
        self.assertIn("First.", agents["extra"]["developer_instructions"])
        self.assertIn("same name", stderr)

    def test_replacement_orchestrator_without_the_anchor_only_warns(self):
        # Given
        self.overlay("a", {f"{AGENTS}/impl-orchestrator.md": agent("impl-orchestrator", body="Own text.")})

        # When
        agents, stderr = self.built()

        # Then
        self.assertIn("Own text.", agents["impl-orchestrator"]["developer_instructions"])
        self.assertIn("Model rules", stderr)

    def test_conventions_for_an_unknown_agent_warn(self):
        # Given
        self.overlay("a", {"adapters/codex/agent-conventions.md": "## nobody\n\nText.\n"})

        # When
        _, stderr = self.built()

        # Then
        self.assertIn("no agent named 'nobody'", stderr)

    def test_bad_overlay_files_fail_and_name_the_file(self):
        cases = {
            "adapters/codex/agent-conventions.md": "## worker\n\n## other\n\nx\n",
            "adapters/codex/models.map": "nonsense\n",
            f"{AGENTS}/broken.md": "no frontmatter\n",
        }
        for index, (relative, text) in enumerate(cases.items()):
            with self.subTest(file=relative):
                # Given
                self.overlay(f"o{index}", {relative: text})

                # When
                # Then
                self.assertFails(relative)
                (self.home / ".config/mnemosyne/overlays" / f"o{index}").unlink()

    def test_dangling_agent_link_fails(self):
        # Given
        clone = self.overlay("a", {"keep": ""})
        (clone / AGENTS).mkdir(parents=True)
        (clone / AGENTS / "lost.md").symlink_to(self.tmp / "nowhere.md")

        # When
        # Then
        self.assertFails("lost.md")


class Sources(Base):
    def test_tricky_text_round_trips(self):
        # Given
        body = ("# Tricky\n\nTriple '''quotes''' and \"\"\"doubles\"\"\", backslashes \\n \\\\ C:\\path,\n"
                "\ttab, control \x01 and \x7f, arrow \N{RIGHTWARDS ARROW}. Ends with a quote: '")
        self.put(f"root/{AGENTS}/tricky.md", (
            "---\nname: tricky\ndescription: >\n  Folded \"description\"\n  across two lines.\n"
            f"model: claude-sonnet-x[1m]\ntools:\n  - Read\n  - Edit\n---\n\n{body}\n"))

        # When
        agents, _ = self.built()

        # Then
        self.assertIn(f"{body}\n\n**Codex notes.**", agents["tricky"]["developer_instructions"])
        self.assertEqual('Folded "description" across two lines.', agents["tricky"]["description"])
        self.assertEqual("m-sonnet", agents["tricky"]["model"])

    def test_invalid_sources_fail(self):
        full = agent("worker")
        cases = {
            "missing name": (full.replace("name: worker\n", ""), "'name'"),
            "missing description": (full.replace("description: Does a thing.\n", ""), "'description'"),
            "missing model": (full.replace("model: sonnet\n", ""), "'model'"),
            "unknown model": (agent("worker", model="gemini"), "unknown model"),
            "name mismatch": (agent("other"), "does not match"),
            "empty body": (agent("worker", body=""), "empty body"),
            "unterminated": ("---\nname: worker\n", "frontmatter"),
        }
        for label, (text, message) in cases.items():
            with self.subTest(label):
                # Given
                self.put(f"root/{AGENTS}/worker.md", text)

                # When
                # Then
                self.assertFails("worker.md", message)

    def test_missing_models_row_fails(self):
        # Given
        self.put("root/adapters/codex/models.map", "opus=m-opus:high\n")
        self.put(f"root/{AGENTS}/worker.md", agent("worker"))

        # When
        # Then
        self.assertFails("worker.md", "no models.map row")


if __name__ == "__main__":
    report.run()
