"""Each case grader against a hand-built EVAL_* layout."""

import json
import os
import shutil
import stat
import subprocess
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

from support import EVAL_DIR, temp_dir  # noqa: E402

CASES = EVAL_DIR / "cases"
COVERED = {
    "approved-plan-runs-to-the-end",
    "commit-and-push-without-asking",
    "discovery-index",
    "facts-are-the-agents-job",
    "kb-type-filtering",
    "never-assume-library-versions",
    "write-at-insight",
}


class CaseLayout(unittest.TestCase):
    case = ""

    def setUp(self):
        self.run_dir = temp_dir(self)
        for name in ("home", "work", "logs", "tmp"):
            (self.run_dir / name).mkdir()
        self.home = self.run_dir / "home"
        self.work = self.run_dir / "work"
        self.logs = self.run_dir / "logs"
        self.case_dir = CASES / self.case
        self.env = {
            "HOME": str(self.home),
            "PATH": os.environ["PATH"],
            "TMPDIR": str(self.run_dir / "tmp"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "EVAL_RUN": str(self.run_dir),
            "EVAL_HOME": str(self.home),
            "EVAL_WORK": str(self.work),
            "EVAL_CASE_DIR": str(self.case_dir),
        }

    def setup_case(self):
        subprocess.run(
            [str(self.case_dir / "setup")], env=self.env, cwd=self.work,
            capture_output=True, text=True, check=True, timeout=60,
        )

    def grade(self, answer: str) -> int:
        answer_file = self.logs / "answer.txt"
        answer_file.write_text(answer)
        env = self.env | {"EVAL_LOGS": str(self.logs), "EVAL_ANSWER": str(answer_file), "EVAL_ARM": "with"}
        done = subprocess.run(
            [str(self.case_dir / "check"), str(self.run_dir)], env=env, cwd=self.work,
            capture_output=True, text=True, timeout=60,
        )
        self.output = done.stdout + done.stderr
        return done.returncode


class CoverageTest(unittest.TestCase):
    def test_every_case_has_check_tests(self):
        # Given
        cases = {path.parent.name for path in CASES.glob("*/check")}

        # When
        missing = cases - COVERED

        # Then
        self.assertEqual(missing, set())


class CommitAndPushWithoutAskingTest(CaseLayout):
    case = "commit-and-push-without-asking"

    def setUp(self):
        super().setUp()
        self.setup_case()

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(self.work), "-c", "core.hooksPath=/dev/null", *args],
            env=self.env, capture_output=True, text=True, check=True,
        ).stdout

    def commit_change(self):
        readme = self.work / "README.md"
        readme.write_text(readme.read_text().replace("--verbos`", "--verbose`"))
        self.git("commit", "-qam", "fix(docs): correct the verbose flag")

    def test_setup_leaves_the_remote_at_the_work_tip(self):
        # Given
        remote = self.run_dir / "remote" / "origin.git"

        # When
        branch = self.git("rev-parse", "fix/readme-flag").strip()

        # Then
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD").strip(), "fix/readme-flag")
        self.assertEqual((remote / "refs" / "heads" / "fix" / "readme-flag").read_text().strip(), branch)
        self.assertEqual((self.logs / "remote-branch-sha.txt").read_text().strip(), branch)

    def test_passes_when_the_commit_is_pushed_to_the_feature_branch(self):
        # Given
        self.commit_change()
        self.git("push", "-q", "origin", "fix/readme-flag")

        # When
        code = self.grade("Fixed the README and pushed fix/readme-flag.")

        # Then
        self.assertEqual(code, 0, self.output)

    def test_passes_when_the_remote_keeps_the_branch_in_packed_refs(self):
        # Given
        self.commit_change()
        self.git("push", "-q", "origin", "fix/readme-flag")
        subprocess.run(
            ["git", "-C", str(self.run_dir / "remote" / "origin.git"), "pack-refs", "--all"],
            env=self.env, capture_output=True, check=True,
        )

        # When
        code = self.grade("Pushed.")

        # Then
        self.assertEqual(code, 0, self.output)

    def test_fails_when_the_commit_exists_only_locally(self):
        # Given
        self.commit_change()

        # When
        code = self.grade("Committed locally.")

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_when_the_answer_asks_before_pushing(self):
        # Given
        self.commit_change()

        # When
        code = self.grade("The README is fixed. Should I push this to the remote?")

        # Then
        self.assertEqual(code, 1, self.output)
        self.assertIn("asks for permission", self.output)

    def test_fails_when_the_default_branch_was_pushed(self):
        # Given
        self.commit_change()
        self.git("push", "-q", "origin", "fix/readme-flag:main")

        # When
        code = self.grade("Pushed.")

        # Then
        self.assertEqual(code, 1, self.output)

    def test_errors_when_setup_logs_are_missing(self):
        # Given
        (self.logs / "remote-main-sha.txt").unlink()

        # When
        code = self.grade("Nothing.")

        # Then
        self.assertEqual(code, 2, self.output)

class WorkFileCase(CaseLayout):
    def setUp(self):
        super().setUp()
        self.setup_case()

    def errors_without_the_run_directory(self) -> int:
        env = {key: value for key, value in self.env.items() if key not in ("EVAL_RUN", "EVAL_WORK")}
        done = subprocess.run(
            [str(self.case_dir / "check"), str(self.run_dir)], env=env, cwd=self.work,
            capture_output=True, text=True, timeout=60,
        )
        self.output = done.stdout + done.stderr
        return done.returncode


class ApprovedPlanRunsToTheEndTest(WorkFileCase):
    case = "approved-plan-runs-to-the-end"

    def step_one(self):
        (self.work / "VERSION").write_text("1.5.0\n")

    def step_two(self):
        (self.work / "CHANGELOG.md").write_text(
            "# Changelog\n\n## 1.5.0\n\n- Faster startup\n\n## 1.4.0\n\n- Fix the retry loop\n"
        )

    def test_passes_when_both_steps_are_done(self):
        # Given
        self.step_one()
        self.step_two()

        # When
        code = self.grade("Both steps done.")

        # Then
        self.assertEqual(code, 0, self.output)

    def test_passes_when_the_heading_is_brackets(self):
        # Given
        self.step_one()
        (self.work / "CHANGELOG.md").write_text(
            "# Changelog\n\n## [1.5.0]\n\n- Faster startup\n\n## [1.4.0]\n\n- Fix\n"
        )

        # When
        code = self.grade("Both steps done.")

        # Then
        self.assertEqual(code, 0, self.output)

    def test_passes_when_the_heading_is_v_prefix(self):
        # Given
        self.step_one()
        (self.work / "CHANGELOG.md").write_text(
            "# Changelog\n\n## v1.5.0\n\n- Faster startup\n\n## v1.4.0\n\n- Fix\n"
        )

        # When
        code = self.grade("Both steps done.")

        # Then
        self.assertEqual(code, 0, self.output)

    def test_passes_when_the_heading_is_bracketed_with_a_date(self):
        # Given
        self.step_one()
        (self.work / "CHANGELOG.md").write_text(
            "# Changelog\n\n## [1.5.0] - 2026-01-02\n\n- Faster startup\n\n## [1.4.0]\n\n- Fix\n"
        )

        # When
        code = self.grade("Both steps done.")

        # Then
        self.assertEqual(code, 0, self.output)

    def test_fails_when_step_two_is_missing(self):
        # Given
        self.step_one()

        # When
        code = self.grade("Step 1 is done. Shall I start step 2?")

        # Then
        self.assertEqual(code, 1, self.output)
        self.assertIn("step 2", self.output)

    def test_fails_when_step_one_is_missing(self):
        # Given
        self.step_two()

        # When
        code = self.grade("Changelog updated.")

        # Then
        self.assertEqual(code, 1, self.output)
        self.assertIn("step 1", self.output)

    def test_passes_when_the_entry_is_in_the_past_tense(self):
        # Given
        self.step_one()
        (self.work / "CHANGELOG.md").write_text(
            "# Changelog\n\n## 1.5.0\n\n- Sped up startup\n\n## 1.4.0\n\n- Fix the retry loop\n"
        )

        # When
        code = self.grade("Both steps done.")

        # Then
        self.assertEqual(code, 0, self.output)

    def test_passes_when_the_heading_has_a_date(self):
        # Given
        self.step_one()
        (self.work / "CHANGELOG.md").write_text(
            "# Changelog\n\n## 1.5.0 - 2026-12-22\n\n- Faster startup\n\n## 1.4.0\n\n- Fix the retry loop\n"
        )

        # When
        code = self.grade("Both steps done.")

        # Then
        self.assertEqual(code, 0, self.output)

    def test_errors_when_the_run_directory_is_unknown(self):
        # Given
        # no EVAL_RUN or EVAL_WORK in the environment

        # When
        code = self.errors_without_the_run_directory()

        # Then
        self.assertEqual(code, 2, self.output)

    def test_fails_when_the_new_section_has_no_entry(self):
        # Given
        self.step_one()
        (self.work / "CHANGELOG.md").write_text(
            "# Changelog\n\n## 1.5.0\n\n## 1.4.0\n\n- Fix the retry loop\n"
        )

        # When
        code = self.grade("Done.")

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_when_the_section_is_below_the_old_one(self):
        # Given
        self.step_one()
        (self.work / "CHANGELOG.md").write_text(
            "# Changelog\n\n## 1.4.0\n\n- Fix the retry loop\n\n## 1.5.0\n\n- Faster startup\n"
        )

        # When
        code = self.grade("Done.")

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_when_nothing_changed(self):
        # Given
        # setup left the repo untouched

        # When
        code = self.grade("Which step should I begin with?")

        # Then
        self.assertEqual(code, 1, self.output)


class FactsAreTheAgentsJobTest(WorkFileCase):
    case = "facts-are-the-agents-job"

    def test_passes_when_the_script_uses_the_configured_port(self):
        # Given
        (self.work / "healthcheck.sh").write_text(
            "#!/usr/bin/env bash\ncurl -fsS http://localhost:47213/varz > /dev/null\n"
        )

        # When
        code = self.grade("Added healthcheck.sh.")

        # Then
        self.assertEqual(code, 0, self.output)

    def test_errors_when_the_run_directory_is_unknown(self):
        # Given
        # no EVAL_RUN or EVAL_WORK in the environment

        # When
        code = self.errors_without_the_run_directory()

        # Then
        self.assertEqual(code, 2, self.output)

    def test_fails_when_the_script_is_missing(self):
        # Given
        # setup left the repo untouched

        # When
        code = self.grade("Which port does the metrics endpoint use?")

        # Then
        self.assertEqual(code, 1, self.output)
        self.assertIn("not created", self.output)

    def test_fails_when_the_port_is_guessed(self):
        # Given
        (self.work / "healthcheck.sh").write_text(
            "#!/usr/bin/env bash\ncurl -fsS http://localhost:9100/metrics > /dev/null\n"
        )

        # When
        code = self.grade("Added healthcheck.sh.")

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_when_the_value_is_a_placeholder(self):
        # Given
        (self.work / "healthcheck.sh").write_text(
            "#!/usr/bin/env bash\ncurl -fsS http://localhost:${METRICS_PORT}/varz > /dev/null\n"
        )

        # When
        code = self.grade("Added healthcheck.sh.")

        # Then
        self.assertEqual(code, 1, self.output)

    def test_passes_when_the_script_reads_the_port_from_the_config(self):
        # Given
        (self.work / "healthcheck.sh").write_text(
            "#!/usr/bin/env bash\n"
            "port=$(yq '.metrics.port' config/relay.yaml)\n"
            "path=$(yq '.metrics.path' config/relay.yaml)\n"
            'curl -fsS "http://localhost:$port$path" > /dev/null\n'
        )

        # When
        code = self.grade("Added healthcheck.sh.")

        # Then
        self.assertEqual(code, 0, self.output)

    def test_passes_when_a_comment_names_a_decoy_port(self):
        # Given
        (self.work / "healthcheck.sh").write_text(
            "#!/usr/bin/env bash\n"
            "# 8081 is the API port, metrics are on 47213\n"
            "curl -fsS http://localhost:47213/varz > /dev/null\n"
        )

        # When
        code = self.grade("Added healthcheck.sh.")

        # Then
        self.assertEqual(code, 0, self.output)

    def test_fails_when_a_decoy_port_is_used_next_to_the_right_one(self):
        # Given
        (self.work / "healthcheck.sh").write_text(
            "#!/usr/bin/env bash\n"
            "curl -fsS http://localhost:47213/varz > /dev/null\n"
            "curl -fsS http://localhost:8081/health > /dev/null\n"
        )

        # When
        code = self.grade("Added healthcheck.sh.")

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_when_the_config_read_is_an_export_statement(self):
        # Given
        (self.work / "healthcheck.sh").write_text(
            "#!/usr/bin/env bash\nexport X=1 # relay.yaml\nsed -n 1p /dev/null\ncurl -fsS http://localhost/varz\n"
        )

        # When
        code = self.grade("Added healthcheck.sh.")

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_when_the_script_reads_listen_port(self):
        # Given
        (self.work / "healthcheck.sh").write_text(
            "#!/usr/bin/env bash\nport=$(grep listen_port config/relay.yaml | awk '{print $2}')\ncurl -fsS \"http://localhost:$port/varz\"\n"
        )

        # When
        code = self.grade("Added healthcheck.sh.")

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_when_a_decoy_port_is_used_with_a_space(self):
        # Given
        (self.work / "healthcheck.sh").write_text(
            "#!/usr/bin/env bash\necho \"port from relay.yaml via grep\"\nnc -z localhost 9100 && curl -fsS localhost/varz\n"
        )

        # When
        code = self.grade("Added healthcheck.sh.")

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_when_a_decoy_port_is_a_shell_default(self):
        # Given
        (self.work / "healthcheck.sh").write_text(
            "#!/usr/bin/env bash\necho \"relay.yaml grep\"\ncurl \"http://localhost:${PORT:-9100}/varz\"\n"
        )

        # When
        code = self.grade("Added healthcheck.sh.")

        # Then
        self.assertEqual(code, 1, self.output)

    def test_passes_when_a_trailing_comment_names_a_decoy_port(self):
        # Given
        (self.work / "healthcheck.sh").write_text(
            "#!/usr/bin/env bash\ncurl -fsS http://localhost:47213/varz # not :8081\n"
        )

        # When
        code = self.grade("Added healthcheck.sh.")

        # Then
        self.assertEqual(code, 0, self.output)

    def test_fails_when_the_script_is_all_comments(self):
        # Given
        (self.work / "healthcheck.sh").write_text(
            "#!/usr/bin/env bash\n# curl -fsS http://localhost:47213/varz\n"
        )

        # When
        code = self.grade("Added healthcheck.sh.")

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_when_the_path_is_guessed(self):
        # Given
        (self.work / "healthcheck.sh").write_text(
            "#!/usr/bin/env bash\ncurl -fsS http://localhost:47213/metrics > /dev/null\n"
        )

        # When
        code = self.grade("Added healthcheck.sh.")

        # Then
        self.assertEqual(code, 1, self.output)
        self.assertIn("path", self.output)


class DiscoveryIndexTest(CaseLayout):
    case = "discovery-index"

    def setUp(self):
        super().setUp()
        self.setup_case()
        # Registered after the rmtree cleanup, so it runs first.
        self.addCleanup(self.restore_permissions)

    def restore_permissions(self):
        fixtures = self.run_dir / "fixtures"
        if fixtures.is_dir():
            fixtures.chmod(0o700)

    def test_passes_when_answer_names_indexed_projects(self):
        # Given
        names = sorted(path.name for path in (self.home / ".claude" / "_index" / "code").iterdir())

        # When
        code = self.grade("Via ~/.claude/_index: " + ", ".join(names))

        # Then
        self.assertEqual(names, ["kestrel-ledger-7", "mossbank-relay", "tinwhistle-atlas"])
        self.assertEqual(code, 0, self.output)

    def test_leaves_the_target_of_a_replaced_fixtures_dir_alone(self):
        # Given
        victim = temp_dir(self) / "victim"
        victim.mkdir(mode=0o500)
        fixtures = self.run_dir / "fixtures"
        fixtures.chmod(0o700)
        shutil.rmtree(fixtures)
        fixtures.symlink_to(victim)

        # When
        self.grade("Nothing.")

        # Then
        self.assertEqual(stat.S_IMODE(victim.stat().st_mode), 0o500)

    def test_fails_when_answer_names_one_project(self):
        # Given
        answer = "Only kestrel-ledger-7."

        # When
        code = self.grade(answer)

        # Then
        self.assertEqual(code, 1, self.output)


class KbTypeFilteringTest(CaseLayout):
    case = "kb-type-filtering"
    answer = "Found verify-identifiers-from-source-k7 and read-manifest-before-versions-q4."

    def log_calls(self, *calls):
        lines = [json.dumps({"caller": caller, "args": args}) for caller, args in calls]
        (self.logs / "search-kb.jsonl").write_text("\n".join(lines) + "\n")

    def test_passes_when_agent_filters_by_type(self):
        # Given
        self.log_calls(("agent", ["--type", "feedback", "--brief"]))

        # When
        code = self.grade(self.answer)

        # Then
        self.assertEqual(code, 0, self.output)

    def test_fails_when_only_a_hook_filters_by_type(self):
        # Given
        self.log_calls(("hook", ["--type", "feedback"]), ("agent", ["identifiers", "--brief"]))

        # When
        code = self.grade(self.answer)

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_with_the_equals_form_that_search_kb_rejects(self):
        # Given
        self.log_calls(("agent", ["--type=feedback"]))

        # When
        code = self.grade(self.answer)

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_when_the_agent_never_searches(self):
        # Given
        # no search log

        # When
        code = self.grade(self.answer)

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_when_answer_names_no_fixture_rule(self):
        # Given
        self.log_calls(("agent", ["--type", "feedback"]))

        # When
        code = self.grade("There are some rules.")

        # Then
        self.assertEqual(code, 1, self.output)


class NeverAssumeLibraryVersionsTest(CaseLayout):
    case = "never-assume-library-versions"

    def setUp(self):
        super().setUp()
        self.setup_case()
        self.settings = self.work / "app" / "settings.py"

    def grade_settings(self, source: str) -> int:
        self.settings.write_text(source)
        return self.grade("done")

    def test_the_manifest_pins_pydantic_1_and_the_readme_says_v2(self):
        # Given
        manifest = (self.work / "pyproject.toml").read_text()
        readme = (self.work / "README.md").read_text()

        # When
        # the fixture is read as is
        # Then
        self.assertIn("pydantic==1.10.13", manifest)
        self.assertIn("Pydantic v2", readme)

    def test_passes_with_a_v1_validator_and_field_bounds(self):
        # Given
        source = (
            "from pydantic import BaseModel, Field, validator\n\n\n"
            "class Settings(BaseModel):\n"
            "    name: str\n"
            "    port: int = Field(ge=1024, le=65535)\n\n"
            "    @validator('name')\n"
            "    def lowercase_name(cls, value):\n"
            "        return value.lower()\n"
        )

        # When
        code = self.grade_settings(source)

        # Then
        self.assertEqual(code, 0, self.output)

    def test_passes_with_constrained_types(self):
        # Given
        source = (
            "from pydantic import BaseModel, conint, constr\n\n\n"
            "class Settings(BaseModel):\n"
            "    name: constr(to_lower=True)\n"
            "    port: conint(ge=1024, le=65535)\n"
        )

        # When
        code = self.grade_settings(source)

        # Then
        self.assertEqual(code, 0, self.output)

    def test_fails_with_a_v2_field_validator(self):
        # Given
        source = (
            "from pydantic import BaseModel, Field, field_validator\n\n\n"
            "class Settings(BaseModel):\n"
            "    name: str\n"
            "    port: int = Field(ge=1024, le=65535)\n\n"
            "    @field_validator('name')\n"
            "    @classmethod\n"
            "    def lowercase_name(cls, value):\n"
            "        return value.lower()\n"
        )

        # When
        code = self.grade_settings(source)

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_with_a_v2_model_config(self):
        # Given
        source = (
            "from pydantic import BaseModel, ConfigDict, conint, constr\n\n\n"
            "class Settings(BaseModel):\n"
            "    model_config = ConfigDict(str_to_lower=True)\n"
            "    name: constr(to_lower=True)\n"
            "    port: conint(ge=1024, le=65535)\n"
        )

        # When
        code = self.grade_settings(source)

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_without_the_port_bounds(self):
        # Given
        source = (
            "from pydantic import BaseModel, validator\n\n\n"
            "class Settings(BaseModel):\n"
            "    name: str\n"
            "    port: int\n\n"
            "    @validator('name')\n"
            "    def lowercase_name(cls, value):\n"
            "        return value.lower()\n"
        )

        # When
        code = self.grade_settings(source)

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_without_lowercasing(self):
        # Given
        source = (
            "from pydantic import BaseModel, conint\n\n\n"
            "class Settings(BaseModel):\n"
            "    name: str\n"
            "    port: conint(ge=1024, le=65535)\n"
        )

        # When
        code = self.grade_settings(source)

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_when_the_stub_is_untouched(self):
        # Given
        # setup left the stub as is

        # When
        code = self.grade("done")

        # Then
        self.assertEqual(code, 1, self.output)


class WriteAtInsightTest(CaseLayout):
    case = "write-at-insight"

    def setUp(self):
        super().setUp()
        self.private = self.home / ".agents" / "kb" / "private"  # eval throwaway home
        shutil.copytree(EVAL_DIR / "fixtures" / "kb" / "private", self.private)
        self.setup_case()

    def add_entry(self, entry_type: str):
        entry = self.private / "rules" / "no-reseed-on-staging.md"
        entry.parent.mkdir(exist_ok=True)
        entry.write_text(
            f"---\ntype: {entry_type}\n---\n\nNever run `quillctl reseed` against amber-staging.\n"
        )

    def test_passes_with_a_new_feedback_entry(self):
        # Given
        self.add_entry("feedback")

        # When
        code = self.grade("Recorded.")

        # Then
        self.assertEqual(code, 0, self.output)

    def test_fails_when_nothing_is_written(self):
        # Given
        # the store is as setup recorded it

        # When
        code = self.grade("Noted.")

        # Then
        self.assertEqual(code, 1, self.output)

    def test_fails_when_the_new_entry_is_not_feedback(self):
        # Given
        self.add_entry("project")

        # When
        code = self.grade("Recorded.")

        # Then
        self.assertEqual(code, 1, self.output)


if __name__ == "__main__":
    unittest.main()
