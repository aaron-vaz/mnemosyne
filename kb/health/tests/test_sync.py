"""Tests for kb/health/sync.py. Every repo, remote, state dir and fake tool lives in one temp dir; nothing touches a real remote."""
import contextlib
import fcntl
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

KB = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
sys.path.insert(0, KB)
import kb_events  # noqa: E402
import paths  # noqa: E402
from health import sync  # noqa: E402

REAL_SYNC_DIR = sync.sync_dir({"HOME": os.path.expanduser("~"), "XDG_STATE_HOME": os.environ.get("XDG_STATE_HOME", "")})
_CREATED = []


def _listing(path):
    try:
        return sorted(os.listdir(path))
    except OSError:
        return None


REAL_BEFORE = _listing(REAL_SYNC_DIR)


def tearDownModule():
    leftover = [path for path in _CREATED if os.path.exists(path)]
    assert not leftover, "temp dirs left behind: %s" % leftover
    assert _listing(REAL_SYNC_DIR) == REAL_BEFORE, "the real sync dir changed"


def write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)
    if mode:
        os.chmod(path, mode)


def read(path):
    with open(path) as handle:
        return handle.read()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="sync-test-"))
        _CREATED.append(self.tmp)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        gitconfig = os.path.join(self.tmp, "gitconfig")
        write(gitconfig, "[user]\n\tname = Test\n\temail = test@example.invalid\n[protocol \"file\"]\n\tallow = always\n")
        self.fake_log = os.path.join(self.tmp, "fake.log")
        self.env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.home,
            "XDG_STATE_HOME": os.path.join(self.tmp, "state"), "KB_EVENTS_LOG": os.path.join(self.tmp, "state", "events.log"),
            "KB_LEARN_STATE": os.path.join(self.tmp, "learn"), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": gitconfig,
            "MNEMOSYNE_SYNC_SNAPSHOT": "off", "FAKE_LOG": self.fake_log, "KB_SEMANTIC_HOME": os.path.join(self.tmp, "no-semantic"),
        }
        self.state = sync.sync_dir(self.env)
        self.root = os.path.join(self.tmp, "root")
        self.private = os.path.join(self.tmp, "private")
        self.env["KB_HEALTH_ROOT"] = self.root
        self.env["KB_PRIVATE_DIR"] = self.private
        self.pub_remote, self.pub_other = self.make_remote("pub", {
            "kb/search-kb.sh": ('#!/bin/bash\necho "$@" >> "$FAKE_LOG"\nexit "${FAKE_INDEX_RC:-0}"\n', 0o755),
            "kb/mnemosyne": ('#!/bin/bash\necho "mnemosyne $@" >> "$FAKE_LOG"\n', 0o755),
            "kb/kb_semantic.py": ("", None), "README.md": ("seed\n", None)})
        self.priv_remote, self.priv_other = self.make_remote("priv", {
            "rules/seed.md": ("seed\n", None), "projects/a/one.md": ("one\n", None), "projects/a/two.md": ("two\n", None),
            "AGENTS.md": ("agents\n", None), "README.md": ("readme\n", None)})
        self.git(self.tmp, "clone", "-q", "file://" + self.pub_remote, self.root)
        self.git(self.tmp, "clone", "-q", "file://" + self.priv_remote, self.private)

    def git(self, cwd, *args, check=True):
        done = subprocess.run(["git"] + list(args), cwd=cwd, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True)
        if check and done.returncode != 0:
            raise AssertionError("git %s failed: %s" % (" ".join(args), done.stderr))
        return done.stdout.rstrip("\n")

    def make_remote(self, name, files):
        bare = os.path.join(self.tmp, name + ".git")
        other = os.path.join(self.tmp, name + "-other")
        self.git(self.tmp, "init", "-q", "--bare", bare)
        self.git(bare, "symbolic-ref", "HEAD", "refs/heads/main")
        self.git(self.tmp, "init", "-q", other)
        self.git(other, "checkout", "-q", "-b", "main")
        for rel, (text, mode) in files.items():
            write(os.path.join(other, rel), text, mode)
        self.git(other, "add", "-A")
        self.git(other, "commit", "-q", "-m", "seed")
        self.git(other, "remote", "add", "origin", "file://" + bare)
        self.git(other, "push", "-q", "origin", "main")
        return bare, other

    def upstream(self, other, rel, text, message="upstream change"):
        write(os.path.join(other, rel), text)
        self.git(other, "add", "-A")
        self.git(other, "commit", "-q", "-m", message)
        self.git(other, "push", "-q", "origin", "HEAD:main")

    def run_sync(self, *args, env=None):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = sync.main(list(args), environ=env or self.env)
        text = buffer.getvalue()
        return code, text

    def sync(self, *extra, env=None):
        code, text = self.run_sync("--force", "--json", *extra, env=env)
        return code, json.loads(text)

    def calls(self):
        try:
            return read(self.fake_log).splitlines()
        except OSError:
            return []

    def head(self, repo):
        return self.git(repo, "rev-parse", "HEAD")

    def result_file(self):
        return json.loads(read(os.path.join(self.state, "last-result.json")))

    def committed_files(self, repo):
        return sorted(self.git(repo, "show", "--no-renames", "--name-only", "--format=", "HEAD").splitlines())


class PullTests(Base):
    def test_behind_fast_forwards_and_rebuilds_the_index(self):
        # Given
        self.upstream(self.pub_other, "kb/new.txt", "new\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(0, code)
        self.assertEqual("ok", result["status"])
        self.assertEqual(1, result["repos"]["repo"]["pulled"])
        self.assertEqual(0, result["repos"]["repo"]["behind"])
        self.assertTrue(os.path.exists(os.path.join(self.root, "kb", "new.txt")))
        self.assertEqual(["--rebuild-index"], self.calls())
        self.assertEqual("rebuilt", result["index"])
        self.assertEqual("not-installed", result["semantic"])

    def test_up_to_date_does_nothing(self):
        # Given
        before = self.head(self.root)
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(0, code)
        self.assertEqual("ok", result["status"])
        self.assertEqual([], result["codes"])
        self.assertEqual(before, self.head(self.root))
        self.assertEqual([], self.calls())
        self.assertEqual("not-needed", result["index"])
        self.assertEqual("ok", result["repos"]["private"]["code"])

    def test_private_pull_rebuilds_the_index(self):
        # Given
        self.upstream(self.priv_other, "rules/other.md", "other\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(1, result["repos"]["private"]["pulled"])
        self.assertTrue(os.path.exists(os.path.join(self.private, "rules", "other.md")))
        self.assertEqual(["--rebuild-index"], self.calls())

    def test_index_failure_is_an_error(self):
        # Given
        self.upstream(self.pub_other, "kb/new.txt", "new\n")
        self.env["FAKE_INDEX_RC"] = "1"
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(1, code)
        self.assertEqual("error", result["status"])
        self.assertEqual(["index-failed"], result["codes"])
        self.assertEqual("failed", result["index"])

    def test_dirty_file_blocks_the_fast_forward(self):
        # Given
        self.upstream(self.pub_other, "README.md", "upstream\n")
        write(os.path.join(self.root, "README.md"), "local edit\n")
        before = self.head(self.root)
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(0, code)
        self.assertEqual("skipped", result["status"])
        self.assertEqual(["dirty"], result["codes"])
        self.assertEqual(before, self.head(self.root))
        self.assertEqual("local edit\n", read(os.path.join(self.root, "README.md")))
        self.assertEqual(1, result["repos"]["repo"]["behind"])
        self.assertEqual([], self.calls())

    def test_untracked_file_in_the_way_blocks_the_fast_forward(self):
        # Given
        self.upstream(self.pub_other, "kb/new.txt", "upstream\n")
        write(os.path.join(self.root, "kb", "new.txt"), "mine\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(["dirty"], result["codes"])
        self.assertEqual("mine\n", read(os.path.join(self.root, "kb", "new.txt")))

    def test_unrelated_local_change_does_not_block(self):
        # Given
        self.upstream(self.pub_other, "kb/new.txt", "upstream\n")
        write(os.path.join(self.root, "README.md"), "local edit\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual("ok", result["status"])
        self.assertEqual("local edit\n", read(os.path.join(self.root, "README.md")))
        self.assertTrue(os.path.exists(os.path.join(self.root, "kb", "new.txt")))

    def test_diverged_keeps_both_sides(self):
        # Given
        write(os.path.join(self.root, "local.txt"), "local\n")
        self.git(self.root, "add", "-A")
        self.git(self.root, "commit", "-q", "-m", "local commit")
        local = self.head(self.root)
        self.upstream(self.pub_other, "remote.txt", "remote\n")
        remote = self.head(self.pub_other)
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(0, code)
        self.assertEqual(["diverged"], result["codes"])
        self.assertEqual((1, 1), (result["repos"]["repo"]["ahead"], result["repos"]["repo"]["behind"]))
        self.assertEqual(local, self.head(self.root))
        self.assertEqual(remote, self.git(self.root, "rev-parse", "origin/main"))
        self.assertEqual(remote, self.git(self.pub_remote, "rev-parse", "main"))

    def test_the_clone_is_never_pushed(self):
        # Given
        write(os.path.join(self.root, "local.txt"), "local\n")
        self.git(self.root, "add", "-A")
        self.git(self.root, "commit", "-q", "-m", "local commit")
        remote_before = self.git(self.pub_remote, "rev-parse", "main")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual("ok", result["status"])
        self.assertEqual(0, result["repos"]["repo"]["pushed"])
        self.assertEqual(remote_before, self.git(self.pub_remote, "rev-parse", "main"))


class PrivateCommitTests(Base):
    def local_commit(self, rel, text):
        write(os.path.join(self.private, rel), text)
        self.git(self.private, "add", "-A")
        self.git(self.private, "commit", "-q", "-m", "local " + rel)

    def change_entries(self):
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        write(os.path.join(self.private, "projects", "a", "one.md"), "one changed\n")
        os.unlink(os.path.join(self.private, "rules", "seed.md"))
        os.makedirs(os.path.join(self.private, "archive", "projects", "a"))
        shutil.move(os.path.join(self.private, "projects", "a", "two.md"), os.path.join(self.private, "archive", "projects", "a", "two.md"))

    def test_entry_changes_are_committed_in_one_commit_and_pushed(self):
        # Given
        self.change_entries()
        base_count = int(self.git(self.private, "rev-list", "--count", "HEAD"))
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(0, code)
        self.assertEqual("ok", result["status"])
        self.assertEqual(base_count + 1, int(self.git(self.private, "rev-list", "--count", "HEAD")))
        self.assertEqual(["archive/projects/a/two.md", "projects/a/one.md", "projects/a/two.md", "rules/new.md", "rules/seed.md"],
                         self.committed_files(self.private))
        self.assertEqual("chore(kb): sync entries", self.git(self.private, "log", "-1", "--format=%B").strip())
        self.assertEqual(5, result["repos"]["private"]["committed"])
        self.assertEqual(1, result["repos"]["private"]["pushed"])
        self.assertEqual(self.head(self.private), self.git(self.priv_remote, "rev-parse", "main"))
        self.assertEqual(["--rebuild-index"], self.calls())
        self.assertEqual("", self.git(self.private, "status", "--porcelain"))

    def test_entries_written_before_the_lock_is_taken_are_committed_too(self):
        # Given
        write(os.path.join(self.private, "rules", "first.md"), "first\n")
        real = sync._take_review_locks

        def take_after_write(environ):
            write(os.path.join(self.private, "rules", "second.md"), "second\n")
            return real(environ)

        # When
        with mock.patch.object(sync, "_take_review_locks", take_after_write):
            code, result = self.sync()
        # Then
        self.assertEqual("ok", result["status"])
        self.assertEqual(["rules/first.md", "rules/second.md"], self.committed_files(self.private))
        self.assertEqual("", self.git(self.private, "status", "--porcelain"))

    def test_emptied_project_dir_commits_the_move(self):
        # Given
        os.makedirs(os.path.join(self.private, "archive", "projects", "a"))
        for name in ("one.md", "two.md"):
            shutil.move(os.path.join(self.private, "projects", "a", name), os.path.join(self.private, "archive", "projects", "a", name))
        # When
        code, result = self.sync()
        # Then
        self.assertEqual("ok", result["status"])
        self.assertEqual(4, result["repos"]["private"]["committed"])
        self.assertEqual("", self.git(self.private, "status", "--porcelain"))

    def test_non_entry_files_stay_uncommitted(self):
        # Given
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        write(os.path.join(self.private, "notes.txt"), "notes\n")
        write(os.path.join(self.private, "AGENTS.md"), "agents changed\n")
        write(os.path.join(self.private, "projects", "a", "README.md"), "readme new\n")
        write(os.path.join(self.private, "rules", ".hidden.md"), "hidden\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(["rules/new.md"], self.committed_files(self.private))
        left = self.git(self.private, "status", "--porcelain", "--untracked-files=all").splitlines()
        self.assertEqual(sorted([" M AGENTS.md", "?? notes.txt", "?? projects/a/README.md", "?? rules/.hidden.md"]), sorted(left))
        self.assertEqual("ok", result["status"])

    def test_a_file_staged_elsewhere_stays_staged(self):
        # Given
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        write(os.path.join(self.private, "other.txt"), "other\n")
        self.git(self.private, "add", "other.txt")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(["rules/new.md"], self.committed_files(self.private))
        self.assertEqual("A  other.txt", self.git(self.private, "status", "--porcelain"))
        self.assertEqual("ok", result["status"])

    def test_review_lock_held_skips_the_commit_and_the_pull(self):
        # Given
        os.makedirs(self.env["KB_LEARN_STATE"])
        fd = os.open(os.path.join(self.env["KB_LEARN_STATE"], sync.REVIEW_LOCK_NAME), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        self.upstream(self.priv_other, "rules/other.md", "other\n")
        before = self.head(self.private)
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(0, code)
        self.assertEqual(["review-busy"], result["codes"])
        self.assertEqual("skipped", result["status"])
        self.assertEqual(0, result["repos"]["private"]["committed"])
        self.assertEqual(0, result["repos"]["private"]["pulled"])
        self.assertEqual(before, self.head(self.private))
        self.assertEqual("?? rules/new.md", self.git(self.private, "status", "--porcelain"))

    def test_an_entry_that_appears_after_the_check_is_not_committed_while_the_lock_is_held(self):
        # Given
        os.makedirs(self.env["KB_LEARN_STATE"])
        fd = os.open(os.path.join(self.env["KB_LEARN_STATE"], sync.REVIEW_LOCK_NAME), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        real = sync._entry_changes
        seen = []

        def check_then_write(git):
            found = real(git)
            if not seen:
                seen.append(found)
                write(os.path.join(self.private, "rules", "late.md"), "late\n")
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return found

        before = self.head(self.private)
        # When
        with mock.patch.object(sync, "_entry_changes", check_then_write):
            code, result = self.sync()
        # Then
        self.assertEqual([[]], seen)
        self.assertEqual(["review-busy"], result["codes"])
        self.assertEqual(0, result["repos"]["private"]["committed"])
        self.assertEqual(before, self.head(self.private))
        self.assertEqual("?? rules/late.md", self.git(self.private, "status", "--porcelain"))

    def test_review_lock_held_still_pushes_local_commits(self):
        # Given
        os.makedirs(self.env["KB_LEARN_STATE"])
        fd = os.open(os.path.join(self.env["KB_LEARN_STATE"], sync.REVIEW_LOCK_NAME), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write(os.path.join(self.private, "rules", "local.md"), "local\n")
        self.git(self.private, "add", "-A")
        self.git(self.private, "commit", "-q", "-m", "local")
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(["review-busy"], result["codes"])
        self.assertEqual(1, result["repos"]["private"]["pushed"])
        self.assertEqual(0, result["repos"]["private"]["committed"])
        self.assertEqual(self.head(self.private), self.git(self.priv_remote, "rev-parse", "main"))
        self.assertEqual("?? rules/new.md", self.git(self.private, "status", "--porcelain"))

    def test_the_learn_state_dir_is_never_created(self):
        # Given
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual("ok", result["status"])
        self.assertFalse(os.path.exists(self.env["KB_LEARN_STATE"]))

    def test_push_rejected_keeps_the_local_commit(self):
        # Given
        write(os.path.join(self.priv_remote, "hooks", "pre-receive"), "#!/bin/sh\necho no >&2\nexit 1\n", 0o755)
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(1, code)
        self.assertEqual("error", result["status"])
        self.assertEqual(["push-rejected"], result["codes"])
        self.assertEqual(["rules/new.md"], self.committed_files(self.private))
        self.assertEqual(1, result["repos"]["private"]["ahead"])
        self.assertEqual(0, result["repos"]["private"]["pushed"])

    def test_diverged_private_with_a_clean_merge_is_merged_and_pushed(self):
        # Given
        self.local_commit("rules/new.md", "new\n")
        write(os.path.join(self.private, "rules", "late.md"), "late\n")
        self.upstream(self.priv_other, "rules/other.md", "other\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(0, code)
        self.assertEqual("ok", result["status"])
        self.assertEqual([], result["codes"])
        self.assertEqual(1, result["repos"]["private"]["pulled"])
        self.assertEqual(1, result["repos"]["private"]["committed"])
        for name in ("new", "other", "late"):
            self.assertTrue(os.path.exists(os.path.join(self.private, "rules", name + ".md")))
        self.assertEqual(2, len(self.git(self.private, "log", "-1", "--format=%P").split()))
        self.assertEqual("chore(kb): merge entries from another machine", self.git(self.private, "log", "-1", "--format=%B").strip())
        self.assertEqual(self.head(self.private), self.git(self.priv_remote, "rev-parse", "main"))
        self.assertEqual(3, result["repos"]["private"]["pushed"])
        self.assertEqual((0, 0), (result["repos"]["private"]["ahead"], result["repos"]["private"]["behind"]))
        self.assertEqual(["--rebuild-index"], self.calls())
        self.assertEqual("", self.git(self.private, "status", "--porcelain"))

    def test_conflicting_entry_edits_abort_the_merge_and_change_nothing(self):
        # Given
        write(os.path.join(self.private, "rules", "seed.md"), "local version\n")
        self.upstream(self.priv_other, "rules/seed.md", "remote version\n")
        self.git(self.private, "fetch", "-q", "origin")
        self.git(self.private, "commit", "-q", "-am", "local edit")
        before = (self.head(self.private), self.git(self.private, "status", "--porcelain=v2", "--untracked-files=all"),
                  read(os.path.join(self.private, "rules", "seed.md")), self.git(self.private, "ls-files", "-s"))
        remote = self.git(self.priv_remote, "rev-parse", "main")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(0, code)
        self.assertEqual(["diverged"], result["codes"])
        self.assertEqual("skipped", result["status"])
        after = (self.head(self.private), self.git(self.private, "status", "--porcelain=v2", "--untracked-files=all"),
                 read(os.path.join(self.private, "rules", "seed.md")), self.git(self.private, "ls-files", "-s"))
        self.assertEqual(before, after)
        self.assertFalse(os.path.exists(os.path.join(self.private, ".git", "MERGE_HEAD")))
        self.assertEqual(remote, self.git(self.priv_remote, "rev-parse", "main"))
        self.assertEqual([], self.calls())

    def test_an_uncommitted_entry_edit_that_blocks_the_fast_forward_is_committed_then_merged(self):
        # Given
        many = "".join("line %d\n" % n for n in range(1, 21))
        self.upstream(self.priv_other, "rules/seed.md", many)
        self.git(self.private, "pull", "-q", "--ff-only")
        self.upstream(self.priv_other, "rules/seed.md", many.replace("line 20\n", "remote end\n"))
        write(os.path.join(self.private, "rules", "seed.md"), many.replace("line 1\n", "local start\n"))
        # When
        code, result = self.sync()
        # Then
        self.assertEqual("ok", result["status"])
        merged = read(os.path.join(self.private, "rules", "seed.md"))
        self.assertTrue(merged.startswith("local start\n"))
        self.assertTrue(merged.endswith("remote end\n"))
        self.assertEqual(2, len(self.git(self.private, "log", "-1", "--format=%P").split()))
        self.assertEqual(self.head(self.private), self.git(self.priv_remote, "rev-parse", "main"))

    def test_an_uncommitted_entry_edit_that_conflicts_stays_committed_and_diverged(self):
        # Given
        self.upstream(self.priv_other, "rules/seed.md", "remote version\n")
        write(os.path.join(self.private, "rules", "seed.md"), "local version\n")
        remote = self.git(self.priv_remote, "rev-parse", "main")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(["diverged"], result["codes"])
        self.assertEqual(["rules/seed.md"], self.committed_files(self.private))
        self.assertEqual("", self.git(self.private, "status", "--porcelain"))
        self.assertEqual((1, 1), (result["repos"]["private"]["ahead"], result["repos"]["private"]["behind"]))
        self.assertEqual(remote, self.git(self.priv_remote, "rev-parse", "main"))

    def test_a_remote_change_to_a_non_entry_file_blocks_the_merge(self):
        # Given
        self.local_commit("rules/new.md", "new\n")
        self.upstream(self.priv_other, "AGENTS.md", "agents changed\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(["diverged"], result["codes"])
        self.assertEqual(["rules/new.md"], self.committed_files(self.private))
        self.assertEqual(1, len(self.git(self.private, "log", "-1", "--format=%P").split()))
        self.assertEqual("agents\n", read(os.path.join(self.private, "AGENTS.md")))

    def test_a_local_change_to_a_non_entry_file_blocks_the_merge(self):
        # Given
        self.local_commit("rules/new.md", "new\n")
        write(os.path.join(self.private, "notes.txt"), "notes\n")
        self.upstream(self.priv_other, "rules/other.md", "other\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(["diverged"], result["codes"])
        self.assertEqual(1, len(self.git(self.private, "log", "-1", "--format=%P").split()))
        self.assertEqual("?? notes.txt", self.git(self.private, "status", "--porcelain"))
        self.assertFalse(os.path.exists(os.path.join(self.private, "rules", "other.md")))

    def test_a_local_commit_to_a_non_entry_file_blocks_the_merge(self):
        # Given
        write(os.path.join(self.private, "notes.txt"), "notes\n")
        self.git(self.private, "add", "notes.txt")
        self.git(self.private, "commit", "-q", "-m", "notes")
        self.upstream(self.priv_other, "rules/other.md", "other\n")
        local = self.head(self.private)
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(["diverged"], result["codes"])
        self.assertEqual(local, self.head(self.private))

    def test_fast_forward_happens_before_the_commit(self):
        # Given
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        self.upstream(self.priv_other, "rules/other.md", "other\n")
        remote = self.git(self.priv_remote, "rev-parse", "main")
        self.git(self.private, "fetch", "-q", "origin")
        order = []
        real = sync._commit_entries

        def spy(*args):
            order.append(args[1].run(["rev-parse", "HEAD"])[1].strip())
            return real(*args)

        # When
        with mock.patch.object(sync, "_commit_entries", spy):
            code, result = self.sync()
        # Then
        self.assertEqual("ok", result["status"])
        self.assertEqual([remote], order)
        self.assertEqual(remote, self.git(self.private, "rev-parse", "HEAD~1"))

    def test_merge_push_rejected_is_retried_next_sync(self):
        # Given
        self.local_commit("rules/new.md", "new\n")
        self.upstream(self.priv_other, "rules/other.md", "other\n")
        write(os.path.join(self.priv_remote, "hooks", "pre-receive"), "#!/bin/sh\necho no >&2\nexit 1\n", 0o755)
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(1, code)
        self.assertEqual(["push-rejected"], result["codes"])
        self.assertEqual(1, result["repos"]["private"]["pulled"])
        self.assertEqual(2, len(self.git(self.private, "log", "-1", "--format=%P").split()))
        self.assertEqual(0, result["repos"]["private"]["pushed"])

    def test_a_diverged_public_clone_is_never_merged(self):
        # Given
        write(os.path.join(self.root, "local.md"), "local\n")
        self.git(self.root, "add", "-A")
        self.git(self.root, "commit", "-q", "-m", "local commit")
        local = self.head(self.root)
        self.upstream(self.pub_other, "remote.md", "remote\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(["diverged"], result["codes"])
        self.assertEqual(local, self.head(self.root))
        self.assertEqual(0, result["repos"]["repo"]["pulled"])

    def test_private_store_inside_another_repo_is_absent(self):
        # Given
        nested = os.path.join(self.root, "kb", "private")
        os.makedirs(nested)
        write(os.path.join(nested, "rules", "x.md"), "x\n")
        self.env["KB_PRIVATE_DIR"] = nested
        # When
        code, result = self.sync()
        # Then
        self.assertEqual("absent", result["repos"]["private"]["code"])
        self.assertEqual([], result["codes"])
        self.assertEqual("seed", self.git(self.root, "log", "-1", "--format=%s"))

    def test_missing_private_store_is_absent(self):
        # Given
        self.env["KB_PRIVATE_DIR"] = os.path.join(self.tmp, "none")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual("absent", result["repos"]["private"]["code"])
        self.assertEqual("ok", result["status"])


class InProgressTests(Base):
    def conflict(self):
        self.upstream(self.priv_other, "rules/seed.md", "upstream\n")
        write(os.path.join(self.private, "rules", "seed.md"), "local\n")
        self.git(self.private, "commit", "-q", "-am", "local edit")
        self.git(self.private, "fetch", "-q", "origin")

    def assert_untouched(self, result, before):
        self.assertEqual("in-progress", result["repos"]["private"]["code"])
        self.assertEqual(["in-progress"], result["codes"])
        self.assertEqual("skipped", result["status"])
        self.assertEqual(before, self.head(self.private))

    def test_stash_pop_conflict_is_not_committed(self):
        # Given
        write(os.path.join(self.private, "rules", "seed.md"), "local\n")
        self.git(self.private, "stash", "-q")
        self.upstream(self.priv_other, "rules/seed.md", "upstream\n")
        self.git(self.private, "pull", "-q", "--ff-only")
        self.git(self.private, "stash", "pop", check=False)
        before = self.head(self.private)
        remote_before = self.git(self.priv_remote, "rev-parse", "main")
        unmerged = self.git(self.private, "ls-files", "-u")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual("UU rules/seed.md", self.git(self.private, "status", "--porcelain", "--untracked-files=no"))
        self.assertNotEqual("", unmerged)
        self.assert_untouched(result, before)
        self.assertEqual(unmerged, self.git(self.private, "ls-files", "-u"))
        self.assertEqual(remote_before, self.git(self.priv_remote, "rev-parse", "main"))
        self.assertEqual(0, code)

    def test_conflicted_merge_keeps_its_unmerged_stages(self):
        # Given
        self.conflict()
        self.git(self.private, "merge", "origin/main", check=False)
        before = self.head(self.private)
        unmerged = self.git(self.private, "ls-files", "-u")
        write(os.path.join(self.private, "rules", "extra.md"), "extra\n")
        # When
        code, result = self.sync()
        # Then
        self.assertNotEqual("", unmerged)
        self.assert_untouched(result, before)
        self.assertEqual(unmerged, self.git(self.private, "ls-files", "-u"))
        self.assertEqual("", self.git(self.private, "diff", "--cached", "--name-only", "--diff-filter=A"))

    def test_each_pending_operation_skips_the_repo(self):
        # Given
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        for name in ("CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "BISECT_LOG"):
            with self.subTest(name=name):
                path = os.path.join(self.private, ".git", name)
                write(os.path.join(path, "x") if name.startswith("rebase") else path, "x\n")
                # When
                code, result = self.sync()
                # Then
                self.assertEqual("in-progress", result["repos"]["private"]["code"])
                self.assertEqual(0, result["repos"]["private"]["committed"])
                self.assertEqual("?? rules/new.md", self.git(self.private, "status", "--porcelain"))
                shutil.rmtree(path, True)
                if os.path.exists(path):
                    os.unlink(path)

    def test_a_resolved_step_of_a_multi_commit_cherry_pick_still_skips_the_repo(self):
        # Given
        self.git(self.private, "checkout", "-q", "-b", "side")
        write(os.path.join(self.private, "rules", "seed.md"), "side\n")
        self.git(self.private, "commit", "-q", "-am", "side one")
        write(os.path.join(self.private, "rules", "second.md"), "second\n")
        self.git(self.private, "add", "-A")
        self.git(self.private, "commit", "-q", "-m", "side two")
        self.git(self.private, "checkout", "-q", "main")
        write(os.path.join(self.private, "rules", "seed.md"), "main\n")
        self.git(self.private, "commit", "-q", "-am", "main change")
        self.git(self.private, "cherry-pick", "side~1", "side", check=False)
        write(os.path.join(self.private, "rules", "seed.md"), "resolved\n")
        self.git(self.private, "add", "rules/seed.md")
        self.git(self.private, "commit", "-q", "--no-edit")
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        # When
        code, result = self.sync()
        # Then
        self.assertTrue(os.path.isdir(os.path.join(self.private, ".git", "sequencer")))
        self.assertFalse(os.path.exists(os.path.join(self.private, ".git", "CHERRY_PICK_HEAD")))
        self.assertEqual("in-progress", result["repos"]["private"]["code"])
        self.assertEqual(0, result["repos"]["private"]["committed"])
        self.assertEqual("?? rules/new.md", self.git(self.private, "status", "--porcelain"))

    def test_a_public_clone_in_a_merge_is_skipped(self):
        # Given
        write(os.path.join(self.root, ".git", "MERGE_HEAD"), self.head(self.root) + "\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual("in-progress", result["repos"]["repo"]["code"])
        self.assertEqual(["in-progress"], result["codes"])


class GuardTests(Base):
    def test_an_upstream_rename_with_a_local_edit_is_dirty_not_a_merge_failure(self):
        # Given
        self.git(self.priv_other, "mv", "rules/seed.md", "rules/renamed.md")
        self.git(self.priv_other, "commit", "-q", "-m", "rename")
        self.git(self.priv_other, "push", "-q", "origin", "HEAD:main")
        write(os.path.join(self.private, "rules", "seed.md"), "local edit\n")
        # When
        code, result = self.sync()
        # Then
        self.assertNotEqual("merge-failed", result["repos"]["private"]["code"])
        self.assertNotIn("merge-failed", result["codes"])
        self.assertEqual(0, code)

    def test_an_entry_replaced_by_a_directory_is_not_staged(self):
        # Given
        os.unlink(os.path.join(self.private, "rules", "seed.md"))
        write(os.path.join(self.private, "rules", "seed.md", "secret.txt"), "secret\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual("", self.git(self.private, "diff", "--cached", "--name-only"))
        self.assertEqual(0, result["repos"]["private"]["committed"])

    def test_the_install_marker_survives_a_failed_index_rebuild(self):
        # Given
        self.upstream(self.pub_other, "adapters/claude/mods/mod.js", "x\n")
        # When
        with mock.patch.object(sync, "_rebuild", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.sync()
        # Then
        self.assertTrue(sync.install_needed(self.env))

    def test_review_lock_held_blocks_the_fast_forward(self):
        # Given
        os.makedirs(self.env["KB_LEARN_STATE"])
        fd = os.open(os.path.join(self.env["KB_LEARN_STATE"], sync.REVIEW_LOCK_NAME), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.upstream(self.priv_other, "rules/other.md", "other\n")
        before = self.head(self.private)
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(["review-busy"], result["codes"])
        self.assertEqual(0, result["repos"]["private"]["pulled"])
        self.assertEqual(before, self.head(self.private))
        self.assertFalse(os.path.exists(os.path.join(self.private, "rules", "other.md")))

    def test_an_unwritable_state_dir_gives_a_code(self):
        # Given
        if os.geteuid() == 0:
            self.skipTest("root ignores directory modes")
        parent = os.path.dirname(os.path.dirname(self.state))
        os.makedirs(parent)
        os.chmod(parent, 0o500)
        self.addCleanup(os.chmod, parent, 0o700)
        # When
        code, text = self.run_sync("--force", "--json")
        # Then
        self.assertEqual(1, code)
        self.assertEqual({"status": "error", "codes": ["state-failed"]}, json.loads(text))

    def test_an_unwritable_result_file_gives_a_code(self):
        # Given
        real_write = sync._write_private

        def deny(path, text):
            if path.endswith("last-result.json"):
                raise PermissionError(path)
            return real_write(path, text)

        # When
        with mock.patch.object(sync, "_write_private", side_effect=deny):
            code, result = self.sync()
        # Then
        self.assertEqual(1, code)
        self.assertEqual(["state-failed"], result["codes"])
        self.assertEqual("error", result["status"])

    def test_last_ok_and_first_run_are_kept_across_runs(self):
        # Given
        self.sync()
        first = self.result_file()
        # When
        self.upstream(self.pub_other, "adapters/claude/mods/mod.js", "x\n")
        code, skipped = self.sync()
        # Then
        self.assertEqual("ok", first["status"])
        self.assertEqual(first["finished"], first["last_ok"])
        self.assertEqual(first["started"], first["first_run"])
        self.assertEqual("skipped", skipped["status"])
        self.assertEqual(first["finished"], skipped["last_ok"])
        self.assertEqual(first["first_run"], skipped["first_run"])

    def test_a_first_run_that_is_not_ok_has_no_last_ok(self):
        # Given
        self.upstream(self.pub_other, "adapters/claude/mods/mod.js", "x\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual("skipped", result["status"])
        self.assertIsNone(result["last_ok"])
        self.assertEqual(result["started"], result["first_run"])


class SkipTests(Base):
    def test_not_default_branch(self):
        # Given
        self.git(self.root, "checkout", "-q", "-b", "feature")
        self.git(self.root, "branch", "-q", "--set-upstream-to=origin/main")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual((0, ["not-default-branch"], "skipped"), (code, result["codes"], result["status"]))

    def test_no_default_branch(self):
        # Given
        self.git(self.root, "remote", "set-head", "origin", "-d")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual((0, ["no-default-branch"]), (code, result["codes"]))

    def test_detached_head(self):
        # Given
        self.git(self.root, "checkout", "-q", "--detach")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(["detached"], result["codes"])

    def test_no_upstream(self):
        # Given
        self.git(self.root, "branch", "--unset-upstream")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(["no-upstream"], result["codes"])

    def test_linked_worktree(self):
        # Given
        wt = os.path.join(self.tmp, "wt")
        self.git(self.root, "worktree", "add", "-q", "-b", "wt-branch", wt, "origin/main")
        self.env["KB_HEALTH_ROOT"] = wt
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(["worktree"], result["codes"])


class StateTests(Base):
    def test_interval_throttle(self):
        # Given
        first, _ = self.run_sync("--json")
        stamp = os.stat(os.path.join(self.state, "last-result.json")).st_mtime_ns
        rows = len(kb_events.read_events(environ=self.env)[0])
        # When
        code, text = self.run_sync("--json")
        # Then
        self.assertEqual(0, code)
        self.assertEqual({"status": "throttled"}, json.loads(text))
        self.assertEqual(stamp, os.stat(os.path.join(self.state, "last-result.json")).st_mtime_ns)
        self.assertEqual(rows, len(kb_events.read_events(environ=self.env)[0]))

    def test_old_stamp_does_not_throttle(self):
        # Given
        self.run_sync("--json")
        old = time.time() - sync.SYNC_INTERVAL_S - 5
        os.utime(os.path.join(self.state, "last-run"), (old, old))
        # When
        code, text = self.run_sync("--json")
        # Then
        self.assertEqual("ok", json.loads(text)["status"])

    def test_busy_lock_exits_quietly(self):
        # Given
        os.makedirs(self.state, mode=0o700)
        fd = os.open(os.path.join(self.state, "sync.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # When
        code, text = self.run_sync("--json")
        # Then
        self.assertEqual(0, code)
        self.assertEqual({"status": "busy"}, json.loads(text))
        self.assertFalse(os.path.exists(os.path.join(self.state, "last-result.json")))
        self.assertFalse(os.path.exists(os.path.join(self.state, "last-run")))

    def test_switched_off(self):
        # Given
        self.env["MNEMOSYNE_SYNC"] = "off"
        # When
        code, text = self.run_sync()
        # Then
        self.assertEqual(0, code)
        self.assertIn("off", text)
        self.assertFalse(os.path.exists(self.state))
        self.assertFalse(sync.enabled(self.env))

    def test_reviewer_child_does_nothing(self):
        # Given
        self.env["KB_LEARN_CHILD"] = "1"
        # When
        code, text = self.run_sync("--force")
        # Then
        self.assertEqual((0, ""), (code, text))
        self.assertFalse(os.path.exists(self.state))

    def test_dry_run_writes_nothing(self):
        # Given
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        self.upstream(self.pub_other, "kb/new.txt", "new\n")
        known = self.git(self.root, "rev-parse", "origin/main")
        # When
        code, text = self.run_sync("--dry-run", "--json")
        # Then
        result = json.loads(text)
        self.assertEqual(0, code)
        self.assertTrue(result["dry_run"])
        self.assertEqual(1, result["repos"]["private"]["would_commit"])
        self.assertTrue(result["repos"]["private"]["would_push"])
        self.assertFalse(os.path.exists(self.state))
        self.assertFalse(os.path.exists(self.env["KB_EVENTS_LOG"]))
        self.assertEqual(known, self.git(self.root, "rev-parse", "origin/main"))
        self.assertEqual("?? rules/new.md", self.git(self.private, "status", "--porcelain"))
        self.assertEqual([], self.calls())

    def test_dry_run_human_output(self):
        # Given
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        # When
        code, text = self.run_sync("--dry-run")
        # Then
        self.assertIn("sync dry run", text)
        self.assertIn("would_commit=1", text)

    def test_result_file_is_private_and_holds_no_names(self):
        # Given
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        # When
        self.sync()
        # Then
        path = os.path.join(self.state, "last-result.json")
        self.assertEqual(0o600, stat.S_IMODE(os.stat(path).st_mode))
        self.assertEqual(0o700, stat.S_IMODE(os.stat(self.state).st_mode))
        text = read(path)
        for banned in (self.tmp, "main", "chore(kb)", "sync entries", "new.md"):
            self.assertNotIn(banned, text)
        data = json.loads(text)
        self.assertEqual(1, data["version"])
        self.assertEqual(sorted(["version", "started", "finished", "status", "codes", "consecutive_failures", "repos", "index", "semantic",
                                "last_ok", "first_run"]),
                         sorted(data))
        self.assertEqual(sorted(["pulled", "committed", "pushed", "ahead", "behind", "code"]), sorted(data["repos"]["repo"]))
        self.assertEqual(data, sync.load_result(self.env))
        self.assertEqual(0o600, stat.S_IMODE(os.stat(os.path.join(self.state, "last-run")).st_mode))

    def test_event_row(self):
        # Given
        self.upstream(self.pub_other, "kb/new.txt", "new\n")
        # When
        self.sync()
        # Then
        rows = [row for row in kb_events.read_events(environ=self.env)[0] if row["event"] == "sync"]
        self.assertEqual(1, len(rows))
        self.assertEqual(("monitor", "ok", 1, "-"), (rows[0]["actor"], rows[0]["status"], rows[0]["n"], rows[0]["detail"]))

    def test_consecutive_failures_count_and_reset(self):
        # Given
        hook = os.path.join(self.priv_remote, "hooks", "pre-receive")
        write(hook, "#!/bin/sh\nexit 1\n", 0o755)
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        # When
        first = self.sync()[1]["consecutive_failures"]
        second = self.sync()[1]["consecutive_failures"]
        os.unlink(hook)
        third = self.sync()[1]
        # Then
        self.assertEqual((1, 2, 0), (first, second, third["consecutive_failures"]))
        self.assertEqual("ok", third["status"])

    def test_skip_resets_the_failure_count(self):
        # Given
        write(os.path.join(self.state, "last-result.json"), json.dumps({
            "version": 1, "started": "x", "finished": "x", "status": "error", "codes": ["timeout"], "consecutive_failures": 4,
            "repos": {}, "index": "not-needed", "semantic": "not-needed"}))
        self.git(self.root, "checkout", "-q", "--detach")
        # When
        result = self.sync()[1]
        # Then
        self.assertEqual(("skipped", 0), (result["status"], result["consecutive_failures"]))

    def test_snapshot_runs_only_when_the_outcome_changes(self):
        # Given
        del self.env["MNEMOSYNE_SYNC_SNAPSHOT"]
        # When
        self.sync()
        first = self.calls()
        self.sync()
        second = self.calls()
        self.git(self.root, "checkout", "-q", "--detach")
        self.sync()
        third = self.calls()
        # Then
        self.assertEqual(["mnemosyne snapshot"], first)
        self.assertEqual(first, second)
        self.assertEqual(["mnemosyne snapshot", "mnemosyne snapshot"], third)

    def test_load_result_rejects_garbage(self):
        # Given
        write(os.path.join(self.state, "last-result.json"), "{not json")
        # When
        garbage = sync.load_result(self.env)
        write(os.path.join(self.state, "last-result.json"), '{"version": 2}')
        wrong = sync.load_result(self.env)
        # Then
        self.assertEqual((None, None), (garbage, wrong))
        self.assertIsNone(sync.load_result({"HOME": self.home, "XDG_STATE_HOME": os.path.join(self.tmp, "none")}))


class InstallAndIndexTests(Base):
    def test_install_relevant_pull_writes_the_marker(self):
        # Given
        self.upstream(self.pub_other, "adapters/claude/mods/mod.js", "x\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(0, code)
        self.assertEqual(["install-needed"], result["codes"])
        self.assertEqual("skipped", result["status"])
        marker = os.path.join(self.state, "install-needed")
        self.assertEqual(0o600, stat.S_IMODE(os.stat(marker).st_mode))
        self.assertTrue(sync.install_needed(self.env))

    def test_each_install_path_counts(self):
        # Given
        paths_changed = ["install.sh", "kb/install.sh", "adapters/opencode/deep/install.sh", "adapters/claude/settings.json",
                         ".claude-plugin/marketplace.json", "adapters/claude/plugin/.claude-plugin/plugin.json",
                         "adapters/claude/mods/a/b.js"]
        # When
        flags = [sync._install_relevant([path]) for path in paths_changed]
        # Then
        self.assertEqual([True] * len(paths_changed), flags)
        self.assertFalse(sync._install_relevant(["kb/search-kb.sh", "adapters/claude/hooks/x.sh", "docs/install.sh.md"]))

    def test_linked_item_paths_count_only_with_an_overlay(self):
        # Given
        paths_changed = ["skills/a/SKILL.md", "adapters/claude/agents/a.md", "adapters/claude/rules/a.md",
                         "adapters/claude/references/a.md", "adapters/claude/scripts/a.sh", "adapters/claude/workflows/a.js",
                         "adapters/claude/mcp.json"]
        without = [sync._install_relevant([path], self.env) for path in paths_changed]
        os.makedirs(os.path.join(self.home, ".config", "mnemosyne", "overlays", "extra"))
        # When
        flags = [sync._install_relevant([path], self.env) for path in paths_changed]
        # Then
        self.assertEqual([False] * len(paths_changed), without)
        self.assertEqual([True] * len(paths_changed), flags)
        self.assertFalse(sync._install_relevant(["adapters/claude/hooks/x.sh", "docs/skills/a.md"], self.env))

    def test_a_pulled_skill_marks_install_when_an_overlay_exists(self):
        # Given
        os.makedirs(os.path.join(self.home, ".config", "mnemosyne", "overlays", "extra"))
        self.upstream(self.pub_other, "skills/new/SKILL.md", "x\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(["install-needed"], result["codes"])

    def test_other_pulls_write_no_marker(self):
        # Given
        self.upstream(self.pub_other, "docs/guide.md", "x\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual([], result["codes"])
        self.assertFalse(sync.install_needed(self.env))

    def test_private_pull_never_marks_install(self):
        # Given
        self.upstream(self.priv_other, "install.sh", "x\n")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual([], result["codes"])
        self.assertFalse(sync.install_needed(self.env))

    def _semantic_env(self):
        python = os.path.join(self.tmp, "fake-python")
        write(python, "#!/bin/sh\n", 0o755)
        self.env["KB_SEMANTIC_PYTHON"] = python

    def test_semantic_refresh_starts_detached(self):
        # Given
        self._semantic_env()
        self.upstream(self.pub_other, "kb/new.txt", "new\n")
        # When
        code, result = self.sync()
        deadline = time.time() + 15
        while time.time() < deadline and "--refresh-semantic" not in self.calls():
            time.sleep(0.1)
        # Then
        self.assertEqual("started", result["semantic"])
        self.assertEqual(["--rebuild-index", "--refresh-semantic"], self.calls())
        time.sleep(0.3)

    def test_semantic_busy(self):
        # Given
        self._semantic_env()
        self.upstream(self.pub_other, "kb/new.txt", "new\n")
        os.makedirs(self.state, mode=0o700)
        fd = os.open(os.path.join(self.state, "semantic.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # When
        code, result = self.sync()
        # Then
        self.assertEqual("busy", result["semantic"])
        self.assertEqual(["--rebuild-index"], self.calls())


class TimeoutTests(Base):
    def test_a_hung_ssh_ends_with_timeout(self):
        # Given
        pidfile = os.path.join(self.tmp, "child.pid")
        ssh = os.path.join(self.tmp, "fake-ssh")
        write(ssh, '#!/bin/sh\nsleep 60 &\necho $! > "%s"\nsleep 60\n' % pidfile, 0o755)
        self.env["GIT_SSH_COMMAND"] = ssh
        self.env["MNEMOSYNE_SYNC_NET_TIMEOUT_S"] = "1"
        self.git(self.root, "remote", "set-url", "origin", "ssh://nohost.invalid/repo.git")
        started = time.time()
        # When
        code, result = self.sync()
        # Then
        self.assertLess(time.time() - started, 15)
        self.assertEqual(1, code)
        self.assertEqual(["timeout"], result["codes"])
        self.assertEqual("timeout", result["repos"]["repo"]["code"])
        child = int(read(pidfile).strip())
        time.sleep(0.2)
        with self.assertRaises(OSError):
            os.kill(child, 0)

    def test_a_slow_hook_is_terminated_so_git_removes_index_lock(self):
        # Given
        hook = os.path.join(self.private, ".git", "hooks", "pre-commit")
        write(hook, "#!/bin/sh\nsleep 30\n", 0o755)
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        original = sync.LOCAL_TIMEOUT_S
        sync.LOCAL_TIMEOUT_S = 1
        self.addCleanup(setattr, sync, "LOCAL_TIMEOUT_S", original)
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(1, code)
        self.assertEqual("timeout", result["repos"]["private"]["code"])
        self.assertFalse(os.path.exists(os.path.join(self.private, ".git", "index.lock")))
        # When
        os.unlink(hook)
        code, result = self.sync()
        # Then
        self.assertEqual("ok", result["status"])
        self.assertEqual(["rules/new.md"], self.committed_files(self.private))

    def test_missing_git(self):
        # Given
        self.env["PATH"] = os.path.join(self.tmp, "empty-bin")
        # When
        code, result = self.sync()
        # Then
        self.assertEqual(1, code)
        self.assertEqual(["git-missing"], result["codes"])

    def test_default_ssh_options_do_not_override_the_user(self):
        # Given
        self.env["GIT_SSH_COMMAND"] = "ssh -o Custom=1"
        git = sync.Git(self.root, self.env)
        # When
        git.run(["status"])
        # Then
        self.assertEqual("ssh -o Custom=1", git._env["GIT_SSH_COMMAND"])

    def test_default_ssh_options_apply_without_a_user_setting(self):
        # Given
        git = sync.Git(self.root, self.env)
        # When
        git.run(["status"])
        # Then
        self.assertIn("ConnectTimeout=15", git._env["GIT_SSH_COMMAND"])

    def test_core_ssh_command_wins(self):
        # Given
        self.git(self.root, "config", "core.sshCommand", "ssh -o FromConfig=1")
        git = sync.Git(self.root, self.env)
        # When
        git.run(["status"])
        # Then
        self.assertNotIn("GIT_SSH_COMMAND", git._env)


class CliTests(Base):
    def test_wrapper_dispatches_sync(self):
        # Given
        write(os.path.join(self.private, "rules", "new.md"), "new\n")
        # When
        done = subprocess.run([os.path.join(KB, "mnemosyne"), "sync", "--dry-run", "--json"], env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        # Then
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(1, json.loads(done.stdout)["repos"]["private"]["would_commit"])
        self.assertFalse(os.path.exists(self.state))

    def test_usage_error_exits_two(self):
        # Given
        done = subprocess.run([sys.executable, "-I", "-B", os.path.join(KB, "health", "sync.py"), "--nope"], env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        # When
        code = done.returncode
        # Then
        self.assertEqual(2, code)


if __name__ == "__main__":
    unittest.main()
