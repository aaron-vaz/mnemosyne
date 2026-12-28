"""The whole run, with a fake claude inside the real bubblewrap sandbox and a fake upstream. No model calls."""

from __future__ import annotations

import contextlib
import faulthandler
import io
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

TESTS = Path(__file__).resolve().parent
SKILL = TESTS.parent
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(TESTS))

import review  # noqa: E402
from fake_upstream import FakeUpstream  # noqa: E402
from prreview import confinedrun, record  # noqa: E402
from prreview.evalkit import linux_sandbox  # noqa: E402
from test_runner import TOKEN, FakeHarness, scratch_dir  # noqa: E402

PASSES = ("main", "silent-failure", "tests", "conventions", "docs", "architecture")
# built at run time, so that the leak check does not flag a literal
SECRET = "gh" + "p_" + "A1b2C3d4" * 5


def git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
    identity = ["-c", "user.name=test", "-c", "user.email=test" + "@" + "example.invalid",
                # its detached run holds a lock file under .git/objects for a while after the commit returns
                "-c", "maintenance.auto=false"]
    done = subprocess.run(["git", *identity, *args], cwd=repo, env=env, capture_output=True, text=True, check=True)
    return done.stdout


def finding(**extra) -> dict:
    return {"path": "app.py", "line": 2, "side": "new", "severity": "should_fix", "confidence": 80,
            "category": "correctness", "title": "Wrong result for empty input", "body": "It returns nothing.",
            **extra}


def state_of(repo: Path) -> tuple:
    objects = sorted(str(path) for path in (repo / ".git" / "objects").rglob("*"))
    return (git(repo, "status", "--porcelain"), git(repo, "for-each-ref"),
            (repo / ".git" / "index").read_bytes(), objects)


def parent_of(pid: int) -> tuple[str, int]:
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return fields[0], int(fields[1])


def descendants(root: int) -> set[int]:
    parents = {}
    for entry in os.listdir("/proc"):
        with contextlib.suppress(OSError, ValueError):
            parents[int(entry)] = parent_of(int(entry))[1]
    found = {root}
    while True:
        more = {pid for pid, parent in parents.items() if parent in found} - found
        if not more:
            return found - {root}
        found |= more


def alive(pid: int) -> bool:
    try:
        return parent_of(pid)[0] != "Z"
    except OSError:
        return False


class ReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reason = linux_sandbox.unusable_reason()
        if reason:
            raise AssertionError(f"these tests need a usable bubblewrap: {reason}")

    def setUp(self):
        self.base = scratch_dir(self)
        self.home = self.base / "home"
        self.state = self.base / "state"
        self.runs = self.base / "runs"
        self.binary = self.base / "claude"
        self.token_file = self.base / "token"
        self.token_file.write_text(TOKEN + "\n")
        self.token_file.chmod(0o600)
        config = self.home / ".config" / "pr-review" / "config.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({
            "claude_bin": str(self.binary), "token_file": str(self.token_file), "state_dir": str(self.state),
            "runs_root": str(self.runs), "timeout_s": 60,
            # the barrier and signal tests need all passes at once
            "max_parallel": len(PASSES),
        }))
        self.upstream = FakeUpstream(TOKEN).__enter__()
        self.addCleanup(self.upstream.__exit__)
        self.install({})
        self.repo = self.make_repo()

    def install(self, plan: dict, behaviour: dict | None = None) -> None:
        source = (TESTS / "fake_claude.py").read_text().split('\nif __name__ == "__main__":')[0]
        source = source.replace("BEHAVIOUR: dict = {}", f"BEHAVIOUR: dict = {behaviour or {}!r}")
        source = source.replace("import os\n", "import os\nimport re\n", 1)
        reviewer = (TESTS / "fake_reviewer.py").read_text().replace("PLAN: dict = {}", f"PLAN: dict = {plan!r}")
        self.binary.write_text(source + "\n" + reviewer)
        self.binary.chmod(0o755)

    def configure(self, **settings) -> None:
        config = self.home / ".config" / "pr-review" / "config.json"
        config.write_text(json.dumps({**json.loads(config.read_text()), **settings}))

    def make_repo(self, name: str = "repo") -> Path:
        repo = self.base / name
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        (repo / "app.py").write_text("def total(items):\n    return sum(items)\n")
        (repo / "AGENTS.md").write_text("Use sum.\n")
        (repo / ".gitignore").write_text("ignored-out/\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "base")
        git(repo, "checkout", "-q", "-b", "topic")
        (repo / "app.py").write_text("def total(items):\n    return max(items)\n")
        return repo

    def review(self, *extra: str, **injected) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        options = {"adapter": FakeHarness(self.binary), "upstream": self.upstream.url, "env": {},
                   "home": self.home, **injected}
        argv = list(extra) if extra[:1] == ("canary",) else ["--repo", str(self.repo), "--base", "main", *extra]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = review.run(argv, **options)
        return code, out.getvalue(), err.getvalue()

    def result(self, printed: str) -> tuple[dict, str]:
        path = Path(printed.strip())
        return json.loads((path.parent / "findings.json").read_text()), path.read_text()

    def events(self) -> list[dict]:
        return record.read_events(self.state / "events.jsonl")

    def assert_one_end(self, state: str) -> dict:
        events = self.events()
        self.assertEqual(["start", "end"], [event["event"] for event in events], events)
        self.assertEqual(state, events[1]["state"], events)
        return events[1]

    def requested_passes(self) -> int:
        return len(self.upstream.records)

    def test_a_full_review_with_six_parallel_passes_leaves_the_repository_unchanged(self):
        # Given
        body = f"See [docs](https://example.invalid/x), ask @someone, key {SECRET} and {TOKEN}."
        self.install({"main": {"findings": [finding(body=body)]}})
        (self.repo / "big.txt").write_text("".join(f"line {number} of a large file\n" for number in range(9000)))
        before = state_of(self.repo)
        canary_code, canary_out, canary_err = self.review("canary")
        canary_requests = self.requested_passes()
        # a pass that waits for the others proves that they run at the same time
        self.upstream.barrier = threading.Barrier(len(PASSES))

        # When
        code, out, err = self.review()

        # Then
        self.assertEqual((0, 0), (canary_code, code), canary_err + err)
        self.assertIn("canary passed", canary_out)
        found, markdown = self.result(out)
        self.assertEqual("complete", found["state"])
        self.assertEqual("with_fixes", found["verdict"])
        self.assertEqual({name: "ok" for name in PASSES}, {p["name"]: p["status"] for p in found["passes"]})
        self.assertEqual(len(PASSES), self.requested_passes() - canary_requests)
        self.assertTrue(all(entry["auth_ok"] for entry in self.upstream.records))
        self.assertFalse(found["proxy_refused"])
        self.assertIn("Wrong result for empty input", markdown)
        for text in (markdown, json.dumps(found)):
            for hidden in (SECRET, TOKEN, "https://", "@someone"):
                self.assertNotIn(hidden, text)
        self.assertEqual(before, state_of(self.repo))
        run_dir = Path(out.strip()).parent
        self.assertGreater((self.repo / "big.txt").stat().st_size, 128 * 1024)
        self.assertGreater(len(list((run_dir / "inputs" / "diffs").glob("*-part*.diff"))), 1)
        for scratch in review.SCRATCH:
            self.assertFalse((run_dir / scratch).exists(), scratch)
        end = self.assert_one_end("complete")
        self.assertEqual(1.5, end["cost_usd"])

    def test_a_failing_specialist_makes_the_review_incomplete_and_never_clean(self):
        # Given
        self.install({"tests": {"mode": "exit"}})

        # When
        code, out, err = self.review()

        # Then
        self.assertEqual(3, code, err)
        found, markdown = self.result(out)
        self.assertEqual("incomplete", found["state"])
        self.assertEqual("not_ready", found["verdict"])
        self.assertIn("REVIEW INCOMPLETE", markdown)
        self.assertIn("NOT a clean result", markdown)
        self.assertNotIn("\nNo findings.\n", markdown)
        self.assertIn("tests failed", self.assert_one_end("incomplete")["reason"])

    def test_a_failing_main_pass_fails_the_run_and_unparsable_output_is_named(self):
        # Given
        self.install({"main": {"mode": "exit"}, "docs": {"mode": "unparsable"}})

        # When
        code, out, err = self.review()

        # Then
        self.assertEqual(3, code, err)
        found, markdown = self.result(out)
        self.assertEqual("failed", found["state"])
        self.assertIn("RUN FAILED", markdown)
        statuses = {p["name"]: p["status"] for p in found["passes"]}
        self.assertEqual(("failed", "unparsable"), (statuses["main"], statuses["docs"]))
        self.assert_one_end("failed")

    def test_a_refused_proxy_request_is_reported(self):
        # Given
        self.install({"docs": {"mode": "refused"}})

        # When
        code, out, err = self.review()

        # Then
        self.assertEqual(0, code, err)
        found, markdown = self.result(out)
        self.assertEqual(1, len(found["proxy_refused"]))
        self.assertIn("Refused proxy requests", markdown)

    def test_a_failed_canary_refuses_the_run_before_any_pass(self):
        # Given
        self.install({}, behaviour={"leak": ["root"]})

        # When
        with mock.patch.object(review, "_run_passes") as passes:
            code, out, err = self.review()

        # Then
        self.assertEqual((2, ""), (code, out), err)
        self.assertIn("canary", err)
        passes.assert_not_called()
        self.assertIn("canary", self.assert_one_end("refused")["reason"])

    def test_nothing_to_review_and_a_bad_base_or_repo_are_refusals(self):
        # Given
        git(self.repo, "checkout", "-q", "--", "app.py")

        # When
        nothing = self.review()
        unknown = self.review("--base", "no-such-ref")
        missing = self.review("--repo", str(self.base / "absent"))

        # Then
        self.assertEqual([2, 2, 2], [nothing[0], unknown[0], missing[0]])
        self.assertEqual(0, self.requested_passes())
        self.assertIn("no changes", nothing[2])
        self.assertIn("unknown base ref", unknown[2])
        self.assertIn("not a directory", missing[2])
        self.assertEqual(["nothing to review", "refused"],
                         [event["state"] for event in self.events() if event["event"] == "end"])

    def test_a_run_with_nothing_reviewable_stops_before_anything_is_paid(self):
        # Given
        git(self.repo, "checkout", "-q", "--", "app.py")
        cases = {"nested": lambda: git(self.repo, "init", "-q", "nested"),
                 "blob.bin": lambda: (self.repo / "blob.bin").write_bytes(b"\0\1")}
        for path, change in cases.items():
            with self.subTest(path):
                change()
                if path == "nested":
                    (self.repo / "nested" / "f").write_text("f\n")
                (self.state / "events.jsonl").unlink(missing_ok=True)

                # When
                code, out, err = self.review()

                # Then
                self.assertEqual((2, ""), (code, out), err)
                self.assertEqual(0, self.requested_passes())
                reason = self.assert_one_end("refused")["reason"]
                self.assertIn("nothing could be reviewed", reason)
                self.assertIn(path, reason)
                self.assertIn(path, err)
                shutil.rmtree(self.repo / "nested", ignore_errors=True)

    def test_runs_without_a_result_leave_no_folder_and_keep_the_paid_report(self):
        # Given
        code, out, err = self.review()
        self.assertEqual(0, code, err)
        git(self.repo, "checkout", "-q", "--", "app.py")

        # When
        refused = [self.review()[0] for _ in range(10)]
        canary_code = self.review("canary")[0]

        # Then
        self.assertEqual(([2] * 10, 0), (refused, canary_code))
        self.assertTrue(Path(out.strip()).is_file())
        self.assertEqual([Path(out.strip()).parent.name], [path.name for path in self.runs.glob("r-*")])

    def test_a_second_run_of_the_same_repository_is_refused_at_once(self):
        # Given
        held = record.lock_repo(self.state, record.repo_key(self.repo))
        self.addCleanup(os.close, held)

        # When
        code, _, err = self.review()

        # Then
        self.assertEqual(2, code)
        self.assertIn("another pr-review run", err)
        self.assertEqual([], self.events())

    def test_an_exception_or_keyboard_interrupt_still_ends_the_run_once(self):
        # Given
        for error, code, state in ((RuntimeError, 3, "error"), (KeyboardInterrupt, 130, "interrupted")):
            with self.subTest(error.__name__):
                shutil.rmtree(self.state, ignore_errors=True)

                def broken(*_, **__):
                    raise error("boom " + TOKEN)

                # When
                got, _, err = self.review(canary=broken)

                # Then
                self.assertEqual(code, got, err)
                self.assertNotIn(TOKEN, err)
                self.assertNotIn(TOKEN, self.assert_one_end(state)["reason"])

    def test_out_is_written_only_outside_the_repository_or_where_git_ignores_it(self):
        # Given
        victim = self.base / "victim"
        victim.write_text("keep")
        linked = self.base / "linked"
        linked.mkdir()
        (linked / "report.md").symlink_to(victim)
        ignored = self.repo / "ignored-out"

        # When
        tracked = self.review("--out", str(self.repo / "reports"))
        inside_git = self.review("--out", str(self.repo / ".git" / "reports"))
        through_link = self.review("--out", str(linked))
        requests = self.requested_passes()
        accepted = self.review("--out", str(ignored))

        # Then
        self.assertEqual([2, 2, 2], [tracked[0], inside_git[0], through_link[0]])
        self.assertEqual(0, requests)
        self.assertEqual("keep", victim.read_text())
        self.assertEqual(0, accepted[0], accepted[2])
        self.assertEqual(str(ignored / "report.md"), accepted[1].strip())
        self.assertEqual(["findings.json", "report.md"], sorted(path.name for path in ignored.iterdir()))

    def test_an_unusable_out_is_refused_and_a_late_write_failure_still_shows_the_report(self):
        # Given
        parent = self.base / "file"
        parent.write_text("x")
        write = review._write_all

        def full_disk(folder, outputs):
            if folder == self.base / "out":
                raise OSError("disk full")
            write(folder, outputs)

        # When
        refused = self.review("--out", str(parent / "reports"))
        requests = self.requested_passes()
        with mock.patch.object(review, "_write_all", full_disk):
            code, out, err = self.review("--out", str(self.base / "out"))

        # Then
        self.assertEqual((2, 0), (refused[0], requests), refused[2])
        self.assertEqual(3, code, err)
        self.assertIn("--out was not written", err)
        self.assertEqual("complete", self.result(out)[0]["state"])
        self.assertTrue(Path(out.strip()).is_relative_to(self.runs))
        self.assertIn("--out", self.events()[-1]["reason"])

    def test_an_unwritable_end_event_still_shows_the_report(self):
        # Given
        append = record._append

        def full_disk(path, event):
            if event["event"] == "end":
                raise OSError(28, "No space left on device")
            append(path, event)

        # When
        with mock.patch.object(record, "_append", full_disk):
            code, out, err = self.review()

        # Then
        self.assertEqual(0, code, err)
        self.assertEqual("complete", self.result(out)[0]["state"])
        self.assertIn("the end event was not written", err)

    def test_an_old_side_finding_of_a_renamed_file_uses_the_new_path(self):
        # Given
        git(self.repo, "checkout", "-q", "--", "app.py")
        (self.repo / "long.py").write_text("".join(f"value_{number} = {number}\n" for number in range(1, 31)))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "long")
        git(self.repo, "branch", "-f", "main")
        git(self.repo, "mv", "long.py", "moved.py")
        text = (self.repo / "moved.py").read_text().replace("value_20 = 20\n", "")
        (self.repo / "moved.py").write_text(text)
        self.install({"main": {"findings": [finding(path="moved.py", side="old", line=20)]}})

        # When
        code, out, err = self.review()

        # Then
        self.assertEqual(0, code, err)
        found = self.result(out)[0]
        self.assertEqual(0, found["malformed"])
        self.assertEqual([("moved.py", False)], [(f["path"], f["outside_hunk"]) for f in found["findings"]])
        self.assertEqual(100.0, found["coverage"]["percent"])

    def test_a_new_pass_row_runs_and_a_bad_pipeline_is_refused(self):
        # Given
        skill = self.base / "skill"
        shutil.copytree(SKILL / "lenses", skill / "lenses")
        shutil.copyfile(SKILL / "prescan.json", skill / "prescan.json")
        config = json.loads((SKILL / "pipeline.json").read_text())
        row = {"lenses": ["docs"]}

        def run_with(passes: dict) -> tuple[int, str, str]:
            (skill / "pipeline.json").write_text(json.dumps({**config, "passes": passes}))
            return self.review(skill_dir=skill)

        # When
        unknown = run_with({"main": row, "other": {"lenses": ["absent"]}})
        bad_name = run_with({"main": row, "../other": row})
        no_main = run_with({"other": row})
        config["max_parallel"] = 0
        no_slot = run_with({"main": row})
        config["max_parallel"] = 3
        requests = self.requested_passes()
        added = run_with({"main": {"lenses": ["main"]}, "extra": row})

        # Then
        self.assertEqual([2, 2, 2, 2], [unknown[0], bad_name[0], no_main[0], no_slot[0]])
        self.assertEqual(0, requests)
        self.assertEqual(0, added[0], added[2])
        self.assertEqual(["main", "extra"], [p["name"] for p in self.result(added[1])[0]["passes"]])

    def test_the_cli_runs_through_a_linked_skill_folder(self):
        # Given
        link = self.base / "linked-skill"
        link.symlink_to(SKILL)

        # When
        done = subprocess.run(
            ["/usr/bin/python3", "-B", str(link / "scripts" / "review.py"), "--repo", str(self.repo)],
            env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=60,
        )

        # Then
        # the fake binary is a script, which the real harness refuses: every module has loaded by then
        self.assertEqual(2, done.returncode, done.stderr)
        self.assertIn("is a script", done.stderr)

    def spawn_driver(self, repo: Path) -> subprocess.Popen:
        process = subprocess.Popen(
            ["/usr/bin/python3", "-B", str(TESTS / "review_driver.py"), str(self.binary), self.upstream.url,
             str(self.home), "--repo", str(repo), "--base", "main"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
        )
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        return process

    def start_driver(self) -> tuple[subprocess.Popen, set[int]]:
        process = self.spawn_driver(self.repo)
        deadline = time.monotonic() + 60
        while len(list(self.runs.glob("*/passes/*/work/beat"))) < len(PASSES):
            self.assertIsNone(process.poll(), "the run ended early")
            self.assertLess(time.monotonic(), deadline, "the passes did not start")
            time.sleep(0.05)
        return process, descendants(process.pid)

    def assert_all_gone(self, pids: set[int]) -> None:
        deadline = time.monotonic() + 10
        while any(map(alive, pids)) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual([], [pid for pid in pids if alive(pid)])

    def test_a_signal_ends_the_run_once_and_leaves_no_child(self):
        # Given
        self.install({name: {"mode": "sleep"} for name in PASSES})
        for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            with self.subTest(number.name):
                shutil.rmtree(self.state, ignore_errors=True)
                shutil.rmtree(self.runs, ignore_errors=True)
                process, children = self.start_driver()

                # When
                process.send_signal(number)
                process.wait(timeout=20)

                # Then
                self.assertEqual(128 + number, process.returncode)
                self.assertGreaterEqual(len(children), len(PASSES))
                self.assert_all_gone(children)
                end = self.assert_one_end("interrupted")
                self.assertIn(number.name, end["reason"])
                self.assertFalse(end["cost_complete"])

    def cache_canary(self) -> None:
        code, _, err = self.review("canary")
        self.assertEqual(0, code, err)
        self.upstream.records.clear()
        self.upstream.peak = 0

    def hold_replies_in_pairs(self) -> None:
        # the barrier makes two requests overlap however slowly a pass starts, the hold shows a third one
        self.upstream.barrier = threading.Barrier(2)
        self.upstream.hold_s = 1.0

    def fail_instead_of_hanging(self) -> None:
        # a slot that is never freed would block the run forever
        faulthandler.dump_traceback_later(90, exit=True)
        self.addCleanup(faulthandler.cancel_dump_traceback_later)

    def test_one_run_has_no_more_passes_at_once_than_max_parallel(self):
        # Given
        self.fail_instead_of_hanging()
        self.cache_canary()
        self.configure(max_parallel=2)
        self.hold_replies_in_pairs()

        # When
        code, _, err = self.review()

        # Then
        self.assertEqual(0, code, err)
        self.assertEqual((len(PASSES), 2), (self.requested_passes(), self.upstream.peak))
        self.assertEqual(1, err.count("waiting for a free pass slot"), err)

    def test_runs_of_two_repositories_share_the_cap(self):
        # Given
        self.cache_canary()
        self.configure(max_parallel=2)
        self.hold_replies_in_pairs()
        repos = [self.repo, self.make_repo("second")]

        # When
        processes = [self.spawn_driver(repo) for repo in repos]
        errors = [process.communicate(timeout=90)[1] for process in processes]

        # Then
        self.assertEqual([0, 0], [process.returncode for process in processes], errors)
        self.assertEqual((2 * len(PASSES), 2), (self.requested_passes(), self.upstream.peak))

    def test_a_failed_pass_frees_its_slot(self):
        # Given
        self.fail_instead_of_hanging()
        self.cache_canary()
        self.configure(max_parallel=1)
        self.install({"tests": {"mode": "exit"}})
        run_pass = confinedrun.run_pass

        def broken_for_main(adapter, pin, spec, *args):
            if spec.name == "main":
                raise RuntimeError("boom")
            return run_pass(adapter, pin, spec, *args)

        # When
        with mock.patch.object(confinedrun, "run_pass", broken_for_main):
            code, out, err = self.review()

        # Then
        self.assertEqual(3, code, err)
        statuses = {entry["name"]: entry["status"] for entry in self.result(out)[0]["passes"]}
        self.assertEqual({name: "failed" if name in ("main", "tests") else "ok" for name in PASSES}, statuses)

    def test_a_wait_for_a_slot_is_reported_once_and_does_not_count_against_the_timeout(self):
        # Given
        self.fail_instead_of_hanging()
        self.cache_canary()
        self.configure(max_parallel=1)
        slot = record.Slots(self.state, 1, lambda: None).hold()
        slot.__enter__()
        released = threading.Event()
        say, run_pass = review._say, confinedrun.run_pass
        started: list[tuple[bool, float]] = []

        def release_on_wait(message, hidden) -> None:
            say(message, hidden)
            if "waiting for a free pass slot" in message and not released.is_set():
                released.set()
                slot.__exit__(None, None, None)

        def recording(adapter, pin, spec, *args):
            started.append((released.is_set(), spec.timeout_s))
            return run_pass(adapter, pin, spec, *args)

        # When
        with mock.patch.object(review, "_say", release_on_wait), \
                mock.patch.object(confinedrun, "run_pass", recording):
            code, _, err = self.review()

        # Then
        self.assertEqual(0, code, err)
        # each pass starts after the wait and still has its whole timeout
        self.assertEqual([(True, 60)] * len(PASSES), started)
        self.assertEqual(1, err.count("waiting for a free pass slot"), err)

    def test_a_signal_ends_a_run_that_waits_for_a_slot(self):
        # the canary waits in the main thread, the passes in their own
        for name, cached in (("passes", True), ("canary", False)):
            with self.subTest(name):
                # Given
                shutil.rmtree(self.state, ignore_errors=True)
                if cached:
                    self.cache_canary()
                self.upstream.records.clear()
                self.configure(max_parallel=1)
                with record.Slots(self.state, 1, lambda: None).hold():
                    process = self.spawn_driver(self.repo)
                    self.assertTrue(select.select([process.stderr], [], [], 60)[0], "no waiting message")
                    self.assertIn(b"waiting for a free pass slot", process.stderr.readline())

                    # When
                    process.send_signal(signal.SIGTERM)
                    process.wait(timeout=20)

                # Then
                self.assertEqual(128 + signal.SIGTERM, process.returncode)
                self.assertEqual(0, self.requested_passes())
                self.assert_one_end("interrupted")

    def test_a_max_parallel_that_is_not_a_positive_integer_is_refused(self):
        for value in (0, -1, 1.5, True, "3"):
            with self.subTest(value=value):
                # Given
                self.configure(max_parallel=value)

                # When
                code, _, err = self.review()

                # Then
                self.assertEqual(2, code, err)
                self.assertIn('"max_parallel" must be a positive integer', err)
        self.assertEqual(0, self.requested_passes())

    def test_the_next_run_closes_a_run_that_was_killed(self):
        # Given
        self.install({name: {"mode": "sleep"} for name in PASSES})
        process, children = self.start_driver()
        process.kill()
        process.wait(timeout=20)
        self.assert_all_gone(children)
        with (self.state / "events.jsonl").open("a") as events:
            events.write('{"torn')
        self.install({})

        # When
        code, _, err = self.review()

        # Then
        self.assertEqual(0, code, err)
        events = self.events()
        self.assertEqual(["start", "end", "start", "end"], [event["event"] for event in events])
        self.assertEqual((events[0]["run_id"], "lost"), (events[1]["run_id"], events[1]["reason"]))


class PruneTest(unittest.TestCase):
    def test_only_old_unused_run_folders_are_removed_and_no_link_is_followed(self):
        # Given
        base = scratch_dir(self)
        runs, outside = base / "runs", base / "outside"
        outside.mkdir()
        (outside / "kept.txt").write_text("x")
        made = [f"r-2026010{day}T000000-0000000{day}" for day in range(1, 5)]
        locks = [record.make_run_dir(runs, name, 10)[1] for name in made]
        for descriptor in locks[1:]:
            os.close(descriptor)
        self.addCleanup(os.close, locks[0])
        for name in made:
            (runs / name / "report.md").write_text("x")
        (runs / made[1] / "link").symlink_to(outside)
        (runs / "r-20250101T000000-00000000").symlink_to(outside)
        (runs / "other").mkdir()

        # When
        _, newest = record.make_run_dir(runs, "r-20260105T000000-00000005", 2)

        # Then
        self.addCleanup(os.close, newest)
        left = sorted(path.name for path in runs.iterdir() if path.name != ".lock")
        self.assertEqual(
            ["other", "r-20250101T000000-00000000", made[0], made[2], made[3], "r-20260105T000000-00000005"], left
        )
        self.assertTrue((outside / "kept.txt").exists())

    def test_folders_without_a_report_evict_nothing_and_go_when_unlocked(self):
        # Given
        runs = scratch_dir(self) / "runs"
        made = [f"r-2026010{day}T000000-0000000{day}" for day in range(1, 6)]
        locks = [record.make_run_dir(runs, name, 10)[1] for name in made[:4]]
        self.addCleanup(os.close, locks[2])
        for descriptor in (locks[0], locks[1], locks[3]):
            os.close(descriptor)
        (runs / made[0] / "findings.json").write_text("x")
        # killed between the folder and its lock file
        (runs / made[1] / ".lock").unlink()

        # When
        _, newest = record.make_run_dir(runs, made[4], 1)

        # Then
        self.addCleanup(os.close, newest)
        left = sorted(path.name for path in runs.iterdir() if path.name != ".lock")
        self.assertEqual([made[0], made[2], made[4]], left)

    def test_a_report_written_while_the_pruner_runs_survives(self):
        # Given
        runs = scratch_dir(self) / "runs"
        made = [f"r-2026010{day}T000000-0000000{day}" for day in range(1, 3)]
        other = record.make_run_dir(runs, made[0], 10)[1]
        flock = record.fcntl.flock

        def finish_other_run_then_lock(descriptor, operation):
            nonlocal other
            if other is not None and operation & record.fcntl.LOCK_NB:
                (runs / made[0] / "report.md").write_text("x")
                os.close(other)
                other = None
            flock(descriptor, operation)

        # When
        with mock.patch.object(record.fcntl, "flock", finish_other_run_then_lock):
            _, newest = record.make_run_dir(runs, made[1], 10)

        # Then
        self.addCleanup(os.close, newest)
        self.assertIsNone(other)
        self.assertTrue((runs / made[0] / "report.md").exists())


if __name__ == "__main__":
    unittest.main()
