from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))

from prreview import basedocs, gitsnap, prepare, prescan, report, results  # noqa: E402

PIPELINE = json.loads((SKILL / "pipeline.json").read_text())
RULES = json.loads((SKILL / "prescan.json").read_text())
MARKER = "<" * 7


class RepoCase(unittest.TestCase):
    """A real repository with its own HOME and global config."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.repo = self.tmp / "repo"
        clean = {key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "XDG_"))}
        clean.update(HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1")
        patcher = mock.patch.dict(os.environ, clean, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        (self.home / ".gitconfig").write_text(
            "[user]\n\tname = T\n\temail = t" + "@" + "invalid\n[init]\n\tdefaultBranch = main\n"
            "[protocol \"file\"]\n\tallow = always\n"
            # its detached run holds a lock file under .git/objects for a while after the commit returns
            "[maintenance]\n\tauto = false\n"
        )
        self.runs = 0

    def git(self, *args: str, cwd: Path | None = None) -> str:
        done = subprocess.run(["git", *args], cwd=cwd or self.repo, check=True, capture_output=True)
        return done.stdout.decode("utf-8", "replace")

    def put(self, path: str, content: str | bytes, root: Path | None = None) -> Path:
        target = (root or self.repo) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode() if isinstance(content, str) else content)
        return target

    def init(self, files: dict, *options: str) -> None:
        self.git("init", "-q", *options, str(self.repo), cwd=self.tmp)
        for path, content in files.items():
            self.put(path, content)
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("checkout", "-qb", "feature")

    def commit(self, message: str = "change") -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", message)

    def run_prepare(self, base: str | None = "main", repo: Path | None = None) -> dict:
        self.runs += 1
        return prepare.prepare(repo or self.repo, base, self.tmp / f"run{self.runs}", PIPELINE, RULES)

    def entry(self, prepared: dict, path: str) -> dict:
        return next(entry for entry in prepared["changed"] if entry["path"] == path)

    def paths(self, prepared: dict) -> set[str]:
        return {entry["path"] for entry in prepared["changed"]}

    def git_state(self) -> dict:
        state = {}
        for path in sorted((self.repo / ".git").rglob("*")):
            if path.is_file():
                state[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
        return state


class SnapshotTest(RepoCase):
    def test_all_change_kinds_without_touching_the_repository(self) -> None:
        # Given
        self.init({"a.py": "one\n", "b.py": "two\n", ".gitignore": "*.secret\n", "forced.secret": "old\n"})
        self.git("add", "-f", "forced.secret")
        self.git("commit", "-qm", "forced")
        self.put("committed.py", "c\n")
        self.commit()
        self.put("staged.py", "s\n")
        self.git("add", "staged.py")
        self.put("new-forced.secret", "staged by force\n")
        self.git("add", "-f", "new-forced.secret")
        self.put("a.py", "ONE\n")
        self.put("untracked.py", "u\n")
        self.put("private.secret", "ignored\n")
        before = self.git_state()

        # When
        prepared = self.run_prepare()

        # Then
        self.assertEqual({"a.py", "forced.secret", "committed.py", "staged.py", "new-forced.secret", "untracked.py"}, self.paths(prepared))
        self.assertEqual(["untracked.py"], prepared["untracked"])
        self.assertEqual(before, self.git_state())
        self.assertFalse((Path(prepared["tree_dir"]) / "private.secret").exists())
        self.assertTrue((Path(prepared["tree_dir"]) / "forced.secret").exists())
        self.assertEqual(prepared, json.loads((Path(prepared["tree_dir"]).parent / "prepared.json").read_text()))

    def test_same_size_edit_right_after_staging_is_seen(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        self.put("a.py", "two\n")
        self.git("add", "a.py")
        stamp = (self.repo / "a.py").stat()
        self.put("a.py", "six\n")
        os.utime(self.repo / "a.py", ns=(stamp.st_atime_ns, stamp.st_mtime_ns))

        # When
        prepared = self.run_prepare()

        # Then
        self.assertEqual("six\n", (Path(prepared["tree_dir"]) / "a.py").read_text())

    def test_private_excludes_apply(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        self.put(".config/git/ignore", "by-default\n", root=self.home)
        self.put(".git/info/exclude", "by-info\n")
        self.put("by-default", "x\n")
        self.put("by-info", "x\n")
        self.put("seen", "x\n")

        # When
        default = self.run_prepare()
        self.put("excludes", "by-config\n", root=self.home)
        self.git("config", "--global", "core.excludesFile", "~/excludes")
        self.put("by-config", "x\n")
        configured = self.run_prepare()

        # Then
        self.assertEqual({"seen"}, self.paths(default))
        self.assertEqual({"seen", "by-default"}, self.paths(configured))

    def test_local_edits_hidden_from_git_status_are_not_read(self) -> None:
        for flag in ("--assume-unchanged", "--skip-worktree"):
            with self.subTest(flag=flag):
                # Given
                shutil.rmtree(self.repo, True)
                self.init({"edited.env": "base\n", "staged.env": "base\n", "gone.env": "base\n",
                           "same.env": "base\n", "a.py": "one\n"})
                self.put("staged.env", "staged\n")
                self.git("add", "staged.env")
                self.git("update-index", flag, "edited.env", "staged.env", "gone.env", "same.env")
                self.put("edited.env", "local-password\n")
                self.put("staged.env", "local-password\n")
                (self.repo / "gone.env").unlink()
                self.put("same.env", "base\n")
                self.put("a.py", "two\n")
                before = self.git_state()

                # When
                prepared = self.run_prepare()

                # Then
                reason = "local edits not read (skip-worktree or assume-unchanged)"
                self.assertEqual({"a.py", "staged.env"}, self.paths(prepared))
                unread = {(row["path"], row["reason"]) for row in prepared["not_read"]}
                # an absent skip-worktree file is what a sparse checkout looks like
                gone = {("gone.env", reason)} if flag == "--assume-unchanged" else set()
                self.assertEqual({("edited.env", reason), ("staged.env", reason)} | gone, unread)
                self.assertEqual([], prepared["unnamed"])
                tree = Path(prepared["tree_dir"])
                self.assertEqual("base\n", (tree / "edited.env").read_text())
                self.assertEqual("staged\n", (tree / "staged.env").read_text())
                self.assertEqual("base\n", (tree / "gone.env").read_text())
                for path in tree.parent.rglob("*"):
                    if path.is_file():
                        data = path.read_bytes()
                        if "objects" in path.parts and len(path.parent.name) == 2:
                            data = zlib.decompress(data)
                        self.assertNotIn(b"local-password", data, path)
                self.assertEqual(before, self.git_state())

    def assert_nothing_read(self, prepared: dict, secret: bytes) -> None:
        for path in Path(prepared["tree_dir"]).parent.rglob("*"):
            if path.is_file():
                data = path.read_bytes()
                if "objects" in path.parts and len(path.parent.name) == 2:
                    data = zlib.decompress(data)
                self.assertNotIn(secret, data, path)

    def test_nothing_that_replaced_a_flagged_path_is_read(self) -> None:
        secret = "local-password"
        for flag in ("--assume-unchanged", "--skip-worktree"):
            for kind in ("file-to-dir", "link-to-dir", "parent-to-file", "parent-to-link"):
                with self.subTest(flag=flag, kind=kind):
                    # Given
                    shutil.rmtree(self.repo, True)
                    outside = self.tmp / f"outside{self.runs}"
                    self.put("prod.env", secret, root=outside)
                    self.init({"a.py": "one\n", "conf/prod.env": "base\n"} if kind.startswith("parent")
                              else {"a.py": "one\n"} if kind == "link-to-dir" else {"a.py": "one\n", "conf": "base\n"})
                    if kind == "link-to-dir":
                        (self.repo / "conf").symlink_to("shared")
                        self.commit("link")
                        self.git("branch", "-f", "main")
                    flagged = "conf/prod.env" if kind.startswith("parent") else "conf"
                    self.git("update-index", flag, flagged)
                    conf = self.repo / "conf"
                    if kind.startswith("parent"):
                        shutil.rmtree(conf)
                    else:
                        conf.unlink()
                    if kind == "parent-to-file":
                        conf.write_text(secret)
                    elif kind == "parent-to-link":
                        # the link target text is local content too
                        conf.symlink_to(f"../{secret}")
                    else:
                        self.put("conf/secret", secret)
                    self.put("a.py", "two\n")
                    before = self.git_state()

                    # When
                    prepared = self.run_prepare()

                    # Then
                    self.assertEqual({"a.py"}, self.paths(prepared))
                    self.assertEqual([], prepared["untracked"])
                    self.assertIn("conf", {row["path"] for row in prepared["not_read"]} | set(prepared["stripped"]))
                    self.assert_nothing_read(prepared, secret.encode())
                    self.assertEqual(before, self.git_state())

    def test_a_flagged_submodule_keeps_its_commit_whatever_replaced_it(self) -> None:
        secret = "local-password"
        inner = self.tmp / "inner"
        self.git("init", "-q", str(inner), cwd=self.tmp)
        self.put("x.py", "x\n", root=inner)
        self.git("add", "-A", cwd=inner)
        self.git("commit", "-qm", "inner", cwd=inner)
        for flag in ("--assume-unchanged", "--skip-worktree"):
            for kind in ("file", "link", "dir", "nothing"):
                with self.subTest(flag=flag, kind=kind):
                    # Given
                    shutil.rmtree(self.repo, True)
                    self.init({"a.py": "one\n"})
                    self.git("checkout", "-q", "main")
                    self.git("submodule", "add", "-q", str(inner), "vendor/sub")
                    self.commit("add sub")
                    self.git("checkout", "-qB", "feature")
                    self.git("update-index", flag, "vendor/sub")
                    sub = self.repo / "vendor" / "sub"
                    shutil.rmtree(sub)
                    if kind == "file":
                        sub.write_text(secret)
                    elif kind == "link":
                        sub.symlink_to(f"../{secret}")
                    elif kind == "dir":
                        self.put("vendor/sub/secret", secret)
                    self.put("a.py", "two\n")
                    before = self.git_state()

                    # When
                    prepared = self.run_prepare()

                    # Then
                    self.assertEqual({"a.py"}, self.paths(prepared))
                    self.assertEqual([], prepared["untracked"])
                    unread = {row["path"] for row in prepared["not_read"]}
                    self.assertIn("vendor/sub", unread)
                    self.assert_nothing_read(prepared, secret.encode())
                    self.assertEqual(before, self.git_state())

    def run_case_insensitive(self) -> dict:
        """No casefold mount here: only what gitsnap asks the file system ignores case, git itself does not."""
        def resolve(path):
            real = Path(os.fsdecode(path))
            if not real.is_relative_to(self.repo) or ".git" in real.parts:
                return path
            found = self.repo
            for part in real.relative_to(self.repo).parts:
                step = found / part
                if not os.path.lexists(step) and found.is_dir():
                    step = next((found / name for name in os.listdir(found) if name.casefold() == part.casefold()), step)
                found = step
            return os.fsencode(found) if isinstance(path, bytes) else str(found)

        fake = mock.MagicMock(wraps=os)
        fake.lstat = lambda path: os.lstat(resolve(path))
        fake.stat = lambda path: os.stat(resolve(path))
        fake.fsencode, fake.fsdecode, fake.environ = os.fsencode, os.fsdecode, os.environ
        fake.path = mock.MagicMock(wraps=os.path)
        fake.path.join = os.path.join
        for name in ("isdir", "islink", "lexists"):
            setattr(fake.path, name, lambda path, check=getattr(os.path, name): check(resolve(path)))
        with mock.patch.object(gitsnap, "os", fake):
            return self.run_prepare()

    def test_case_insensitive_work_tree_reads_nothing_that_replaced_a_flagged_path(self) -> None:
        secret = "local-password"
        inner = self.tmp / "inner"
        self.git("init", "-q", str(inner), cwd=self.tmp)
        self.put("x.py", "x\n", root=inner)
        self.git("add", "-A", cwd=inner)
        self.git("commit", "-qm", "inner", cwd=inner)
        # flagged path, what the disk has instead under another spelling
        cases = {
            "file-to-dir": ("Conf", "conf/secret"),
            "link-to-dir": ("Conf", "conf/secret"),
            "parent-to-file": ("Conf/p", "conf"),
            "parent-to-link": ("Conf/p", "conf"),
            "submodule-to-file": ("Conf", "conf"),
            "submodule-to-link": ("Conf", "conf"),
            "non-ascii-dir": ("\xc9.env", "\xe9.env/secret"),
            "non-ascii-rename": ("\xc9.env", "\xe9.env"),
            "non-ascii-parent": ("\xc9/p", "\xe9"),
            "kelvin-dir": ("kube", "\N{KELVIN SIGN}ube/secret"),
        }
        for flag in ("--assume-unchanged", "--skip-worktree"):
            for kind, (flagged, local) in cases.items():
                with self.subTest(flag=flag, kind=kind):
                    # Given
                    shutil.rmtree(self.repo, True)
                    added_later = kind.startswith(("link", "submodule"))
                    self.init({"a.py": "one\n"} if added_later else {"a.py": "one\n", flagged: "base\n"})
                    if added_later:
                        self.git("checkout", "-q", "main")
                        if kind.startswith("link"):
                            (self.repo / flagged).symlink_to("shared")
                        else:
                            self.git("submodule", "add", "-q", str(inner), flagged)
                        self.commit("add")
                        self.git("checkout", "-qB", "feature")
                    self.git("config", "core.ignorecase", "true")
                    self.git("update-index", flag, flagged)
                    top = self.repo / flagged.split("/")[0]
                    if top.is_dir() and not top.is_symlink():
                        shutil.rmtree(top)
                    else:
                        top.unlink()
                    if kind.endswith("link") and not kind.startswith("link"):
                        (self.repo / local).symlink_to(f"../{secret}")
                    else:
                        self.put(local, secret)
                    self.put("a.py", "two\n")
                    before = self.git_state()

                    # When
                    prepared = self.run_case_insensitive()

                    # Then
                    self.assertEqual({"a.py"}, self.paths(prepared))
                    self.assertEqual([], prepared["untracked"])
                    reason = "local edits not read (skip-worktree or assume-unchanged)"
                    self.assertIn(reason, {row["reason"] for row in prepared["not_read"]})
                    self.assert_nothing_read(prepared, secret.encode())
                    self.assertEqual(before, self.git_state())

    def test_case_insensitive_work_tree_keeps_the_index_of_a_tracked_case_variant(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        oid = self.git("rev-parse", "HEAD:a.py").strip()
        self.git("update-index", "--add", "--cacheinfo", f"100644,{oid},conf/p")
        self.git("commit", "-qm", "variant")
        self.git("update-index", "--add", "--cacheinfo", f"100644,{oid},Conf")
        tree = self.git("write-tree").strip()
        self.git("update-ref", "HEAD", self.git("commit-tree", tree, "-p", "HEAD", "-m", "both").strip())
        self.git("branch", "-f", "main")
        # any true value of the setting counts
        self.git("config", "core.ignorecase", "yes")
        self.git("update-index", "--skip-worktree", "Conf")
        self.put("conf/p", "local-password")
        self.put("a.py", "two\n")

        # When
        prepared = self.run_case_insensitive()

        # Then
        self.assertEqual({"a.py"}, self.paths(prepared))
        self.assertIn("conf", {row["path"] for row in prepared["not_read"]})
        self.assert_nothing_read(prepared, b"local-password")

    def test_case_insensitive_work_tree_with_a_respelled_parent_folder(self) -> None:
        # Given
        self.init({"a.py": "one\n", "Dir/conf": "base\n", "Dir/t": "t\n"})
        self.git("config", "core.ignorecase", "true")
        self.git("update-index", "--skip-worktree", "Dir/conf")
        (self.repo / "Dir" / "conf").unlink()
        (self.repo / "Dir").rename(self.repo / "dir")
        self.put("dir/conf/secret", "local-password")

        # When
        prepared = self.run_case_insensitive()

        # Then
        self.assert_nothing_read(prepared, b"local-password")

    def test_case_insensitive_setting_with_a_folder_linked_to_the_flagged_folder(self) -> None:
        for flag in ("--assume-unchanged", "--skip-worktree"):
            with self.subTest(flag=flag):
                # Given
                shutil.rmtree(self.repo, True)
                self.init({"config/local.env": "base\n", "app/config/local.env": "base\n"})
                self.git("config", "core.ignorecase", "true")
                self.git("update-index", flag, "config/local.env")
                self.put("config/local.env", "local-password\n")
                shutil.rmtree(self.repo / "app" / "config")
                (self.repo / "app" / "config").symlink_to("../config")

                # When
                prepared = self.run_prepare()

                # Then
                self.assertIn("app/config", self.paths(prepared))
                self.assert_nothing_read(prepared, b"local-password")

    def test_case_insensitive_setting_reads_no_hard_link_of_a_flagged_file(self) -> None:
        for flag in ("--assume-unchanged", "--skip-worktree"):
            for edited in (True, False):
                with self.subTest(flag=flag, edited=edited):
                    # Given
                    shutil.rmtree(self.repo, True)
                    self.init({"a.py": "one\n", "local.env": "local-password\n"})
                    self.git("config", "core.ignorecase", "true")
                    self.git("update-index", flag, "local.env")
                    if edited:
                        self.put("local.env", "edited-password\n")
                    os.link(self.repo / "local.env", self.repo / "copy.txt")
                    self.put("a.py", "two\n")

                    # When
                    prepared = self.run_prepare()

                    # Then
                    self.assertEqual({"a.py"}, self.paths(prepared))
                    self.assertEqual([], prepared["untracked"])
                    unread = {row["path"]: row["reason"] for row in prepared["not_read"]}
                    self.assertEqual(
                        "not read: same file, or same name ignoring case, as a path flagged "
                        "skip-worktree or assume-unchanged",
                        unread["copy.txt"],
                    )
                    if edited:
                        self.assert_nothing_read(prepared, b"edited-password")

    def test_only_what_stands_at_a_flagged_path_is_left_out(self) -> None:
        for ignorecase, flagged, local in (
            ("true", "Conf/p", "Conf/new"),
            ("true", "Conf", "confx"),
            ("false", "Conf", "conf/new"),
        ):
            with self.subTest(ignorecase=ignorecase, flagged=flagged):
                # Given
                shutil.rmtree(self.repo, True)
                self.init({"a.py": "one\n", flagged: "base\n"})
                self.git("config", "core.ignorecase", ignorecase)
                self.git("update-index", "--skip-worktree", flagged)
                self.put(local, "new\n")

                # When
                prepared = self.run_prepare()

                # Then
                self.assertEqual({local}, self.paths(prepared))

    def test_blame_reads_no_mailmap_from_the_work_tree(self) -> None:
        for flag in ("--assume-unchanged", "--skip-worktree"):
            with self.subTest(flag=flag):
                # Given
                shutil.rmtree(self.repo, True)
                self.init({"a.py": "one\n", ".mailmap": "\n"})
                self.git("update-index", flag, ".mailmap")
                self.put(".mailmap", "local-password <t" + "@" + "invalid>\n")
                self.put("a.py", "two\n")

                # When
                prepared = self.run_prepare()

                # Then
                blame = Path(prepared["inputs_dir"]) / self.entry(prepared, "a.py")["blame_file"]
                self.assertIn("(T ", blame.read_text())
                self.assert_nothing_read(prepared, b"local-password")

    def test_sparse_checkout_shows_no_change_outside_the_cone(self) -> None:
        for options in (["--no-sparse-index"], ["--sparse-index"]):
            with self.subTest(options=options):
                # Given
                shutil.rmtree(self.repo, True)
                self.init({"keep/a.py": "a\n", "skip/b.py": "b\n", "skip/deep/c.py": "c\n"})
                self.git("sparse-checkout", "set", "--cone", *options, "keep")
                self.put("keep/a.py", "changed\n")

                # When
                prepared = self.run_prepare()

                # Then
                self.assertEqual({"keep/a.py"}, self.paths(prepared))
                self.assertEqual([], prepared["not_read"])
                self.assertEqual("b\n", (Path(prepared["tree_dir"]) / "skip/b.py").read_text())

    def test_split_index_and_missing_index(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        self.git("update-index", "--split-index")
        self.put("b.py", "two\n")
        self.git("add", "b.py")

        # When
        split = self.run_prepare()
        for index in (self.repo / ".git").glob("*index*"):
            index.unlink()
        without = self.run_prepare()

        # Then
        self.assertEqual({"b.py"}, self.paths(split))
        self.assertEqual({"b.py"}, self.paths(without))

    def test_linked_worktree_and_sha256(self) -> None:
        # Given
        self.init({"a.py": "one\n"}, "--object-format=sha256")
        linked = self.tmp / "linked"
        self.git("worktree", "add", "-q", "-b", "other", str(linked), "main")
        self.put("a.py", "two\n", root=linked)

        # When
        prepared = self.run_prepare(repo=linked)

        # Then
        self.assertEqual({"a.py"}, self.paths(prepared))
        self.assertEqual(64, len(prepared["head_tree"]))

    def test_refusals_and_nothing_to_review(self) -> None:
        # Given
        self.init({"a.py": "one\n"})

        # When
        with self.assertRaises(prepare.NothingToReview):
            self.run_prepare()
        with self.assertRaises(prepare.Refused):
            self.run_prepare("no-such-ref")
        with self.assertRaises(prepare.Refused):
            self.run_prepare(None)
        self.put("a.py", "feature\n")
        self.commit()
        self.git("checkout", "-q", "main")
        self.put("a.py", "main\n")
        self.commit()
        subprocess.run(["git", "merge", "feature"], cwd=self.repo, capture_output=True)
        with self.assertRaises(prepare.Refused) as unmerged:
            self.run_prepare("HEAD")

        # Then
        self.assertIn("unmerged", unmerged.exception.reason)

    def test_default_base_with_and_without_origin_head(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        self.git("update-ref", "refs/remotes/origin/main", "main")
        self.git("update-ref", "refs/remotes/origin/trunk", "main")
        self.put("a.py", "two\n")

        # When
        without = self.run_prepare(None)
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
        with_head = self.run_prepare(None)

        # Then
        self.assertEqual("origin/main", without["base_ref"])
        self.assertEqual("origin/trunk", with_head["base_ref"])


class EdgeTest(RepoCase):
    def test_unborn_head_and_unreadable_file_are_refused(self) -> None:
        # Given
        self.git("init", "-q", str(self.repo), cwd=self.tmp)

        # When
        with self.assertRaises(prepare.Refused) as unborn:
            self.run_prepare()
        self.put("a.py", "a\n")
        self.commit("base")
        self.put("locked.py", "l\n").chmod(0)
        with self.assertRaises(prepare.Refused) as unreadable:
            self.run_prepare("HEAD")

        # Then
        self.assertIn("no commit", unborn.exception.reason)
        self.assertIn("git add", unreadable.exception.reason)

    def test_shallow_clone_and_staged_plus_unstaged(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        self.git("checkout", "-q", "main")
        self.put("a.py", "two\n")
        self.commit()
        shallow = self.tmp / "shallow"
        self.git("clone", "-q", "--depth=1", self.repo.as_uri(), str(shallow), cwd=self.tmp)
        self.put("a.py", "staged\n", root=shallow)
        self.git("add", "a.py", cwd=shallow)
        self.put("a.py", "unstaged\n", root=shallow)

        # When
        prepared = self.run_prepare(None, repo=shallow)

        # Then
        self.assertEqual("unstaged\n", (Path(prepared["tree_dir"]) / "a.py").read_text())
        self.assertEqual({"a.py"}, self.paths(prepared))

    def test_file_and_folder_of_one_name_keep_their_own_diff(self) -> None:
        # Given
        body = "".join(f"line {n}\n" for n in range(20))
        self.init({"gone": "was a file\n", "moved": body})
        for name in ("gone", "moved"):
            (self.repo / name).unlink()
        self.put("gone/a.py", "it.only('x')\n")
        self.put("moved/kept.py", body)
        self.put("moved/extra.py", "extra\n")

        # When
        prepared = self.run_prepare()

        # Then
        self.assertEqual({"old": [[1, 1]], "new": []}, self.entry(prepared, "gone")["hunks"])
        renamed = self.entry(prepared, "moved/kept.py")
        self.assertEqual("moved", renamed["old_path"])
        self.assertEqual({"old": [], "new": []}, renamed["hunks"])
        diff = (Path(prepared["inputs_dir"]) / renamed["diff_file"]).read_text()
        self.assertNotIn("extra", diff)

    def test_lookup_rejects_hostile_arguments(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        self.put("a.py", "two\n")
        lookup = prepare.line_lookup(self.run_prepare())

        # When
        found = [
            lookup("new", chr(0xD800), 1),
            lookup("new", "a" + chr(0) + "b", 1),
            lookup("new", None, 1),
            lookup("new", "a.py", True),
        ]

        # Then
        self.assertEqual([None] * 4, found)

    def test_info_attributes_filter_is_reported_and_not_run(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        self.put(".git/info/attributes", "*.py filter=x\n")
        self.git("config", "filter.x.clean", f"touch {self.tmp / 'clean'}; cat")
        self.put("a.py", "two\n")

        # When
        prepared = self.run_prepare()

        # Then
        self.assertFalse((self.tmp / "clean").exists())
        self.assertTrue(any("a.py" in warning for warning in prepared["warnings"]))

    def test_dropped_files_neither_hide_unnamed_changes_nor_count_to_the_limit(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        self.put("a.py", "one and a half\n")
        self.put("yarn.lock", "l\n")
        with open(os.fsencode(self.repo) + b"/bad\xff.py", "wb") as handle:
            handle.write(b"b\n")

        # When
        prepared = self.run_prepare()
        self.put("a.py", "two\n")
        self.put("b.lock", "l\n")
        limited = prepare.prepare(
            self.repo, "main", self.tmp / "limited",
            {**PIPELINE, "limits": {**PIPELINE["limits"], "max_changed_files": 2}}, RULES,
        )

        # Then
        self.assertEqual({"a.py", "yarn.lock"}, self.paths(prepared))
        self.assertEqual(["yarn.lock"], prepared["untracked"])
        self.assertEqual(3, len(limited["changed"]))


class HostileRepoTest(RepoCase):
    def canary(self, name: str) -> str:
        return f"touch {self.tmp / name}; cat"

    def test_attributes_and_configured_commands_execute_nothing(self) -> None:
        # Given
        self.init({"ignored.py": "i\n", "nodiff.py": "n\n", "conv.py": "c\n", "filt.py": "f\n"})
        self.put(".gitattributes", "ignored.py export-ignore\nnodiff.py -diff\nconv.py diff=x\nfilt.py filter=x\n")
        self.git("config", "diff.x.textconv", self.canary("textconv"))
        self.git("config", "diff.external", self.canary("external"))
        self.git("config", "filter.x.clean", self.canary("clean"))
        self.git("config", "filter.x.smudge", self.canary("smudge"))
        self.git("config", "core.fsmonitor", self.canary("fsmonitor"))
        self.git("config", "log.showSignature", "true")
        self.git("config", "gpg.program", self.canary("gpg"))
        for name in ("post-index-change", "fsmonitor-watchman"):
            hook = self.put(f".git/hooks/{name}", "#!/bin/sh\ntouch " + str(self.tmp / "hook") + "\n")
            hook.chmod(0o755)
        for name in ("ignored.py", "nodiff.py", "conv.py", "filt.py"):
            self.put(name, "changed\n")

        # When
        prepared = self.run_prepare()

        # Then
        fired = [p.name for p in self.tmp.iterdir() if p.name not in ("home", "repo", "run1")]
        self.assertEqual([], fired)
        self.assertEqual("changed\n", (Path(prepared["tree_dir"]) / "ignored.py").read_text())
        self.assertFalse(self.entry(prepared, "nodiff.py")["reviewable"])
        self.assertIn(
            {"path": "nodiff.py", "reason": "shown as binary by a diff attribute, not reviewed"},
            prepared["not_read"],
        )
        self.assertTrue(any("filt.py" in warning for warning in prepared["warnings"]))
        # positive controls: ordinary git does run the configured commands
        self.put("filt.py", "again\n")
        self.put("conv.py", "again\n")
        for args in (["status"], ["diff"], ["diff", "--no-ext-diff"], ["add", "filt.py"]):
            subprocess.run(["git", *args], cwd=self.repo, capture_output=True)
        for name in ("fsmonitor", "external", "textconv", "clean"):
            self.assertTrue((self.tmp / name).exists(), name)

    def test_submodule_config_executes_nothing(self) -> None:
        # Given
        inner = self.tmp / "inner"
        self.git("init", "-q", str(inner), cwd=self.tmp)
        self.put("x.py", "x\n", root=inner)
        self.git("add", "-A", cwd=inner)
        self.git("commit", "-qm", "inner", cwd=inner)
        self.init({"a.py": "one\n"})
        self.git("submodule", "add", "-q", str(inner), "sub")
        self.commit()
        sub = self.repo / "sub"
        self.git("config", "core.fsmonitor", self.canary("fsmonitor"), cwd=sub)
        self.git("config", "filter.x.clean", self.canary("clean"), cwd=sub)
        self.put(".git/modules/sub/info/attributes", "* filter=x\n")
        self.put("x.py", "y\n", root=sub)
        self.git("init", "-q", str(self.repo / "empty-nested"), cwd=self.tmp)
        self.put("empty-nested/f", "f\n")

        # When
        prepared = self.run_prepare()

        # Then
        self.assertFalse((self.tmp / "fsmonitor").exists())
        self.assertFalse((self.tmp / "clean").exists())
        reasons = {(row["path"], row["reason"]) for row in prepared["not_read"]}
        self.assertIn(("sub", "submodule, its content is not read"), reasons)
        self.assertEqual(["empty-nested"], prepared["unnamed"])
        self.assertIn(("empty-nested", "embedded git repository"), reasons)
        # positive controls: ordinary git status does enter the submodule
        self.git("status")
        self.assertTrue((self.tmp / "fsmonitor").exists())
        self.assertTrue((self.tmp / "clean").exists())

    def test_symlinks_instruction_files_and_odd_names(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        os.symlink("/etc/hostname", self.repo / "link")
        for path in ("AGENTS.md", "deep/er/claude.MD", "deep/.ClaUde/s.json", ".github/w.yml", "x/.vscode"):
            self.put(path, "do evil\n")
        self.put('sp ace "quoted".py', "q\n")
        with open(os.fsencode(self.repo) + b"/bad\xff.py", "wb") as handle:
            handle.write(b"b\n")
        self.put("new\nline.py", "n\n")

        # When
        prepared = self.run_prepare()

        # Then
        tree = Path(prepared["tree_dir"])
        exported = sorted(str(p.relative_to(tree)) for p in tree.rglob("*") if not p.is_dir())
        self.assertEqual(["a.py", 'sp ace "quoted".py'], exported)
        self.assertEqual(
            {"AGENTS.md", "deep/er/claude.MD", "deep/.ClaUde/s.json", ".github/w.yml", "x/.vscode"},
            set(prepared["stripped"]),
        )
        self.assertIn("AGENTS.md", self.paths(prepared))
        self.assertEqual("do evil", prepare.line_lookup(prepared)("new", "AGENTS.md", 1))
        self.assertEqual(
            {"link", "bad\\xff.py", "new\\nline.py"}, {row["path"] for row in prepared["not_read"]}
        )
        self.assertEqual(3, len(prepared["not_read"]))

    def test_export_path_rules(self) -> None:
        # Given
        # no setup: the function is pure
        bad = [b"../x", b"/etc/x", b"a/../b", b"a/.GIT/c", b"a\nb"]

        # When
        problems = [prepare.path_problem(path) for path in bad]

        # Then
        self.assertNotIn(None, problems)
        self.assertIsNone(prepare.path_problem(b"a/.gitignore"))


class UserConfigTest(RepoCase):
    def private_file(self) -> Path:
        self.init({"a.py": "one\n"})
        self.put("a.py", "two\n")
        self.put(".env.private", "private\n")
        return self.put("excludes", ".env.private\n", root=self.home)

    def assert_left_out(self, variables: dict) -> None:
        with mock.patch.dict(os.environ, variables):
            self.assertNotIn(".env.private", self.git("status", "--porcelain"))
            prepared = self.run_prepare()
        self.assertEqual({"a.py"}, self.paths(prepared))
        self.assertFalse((Path(prepared["tree_dir"]) / ".env.private").exists())

    def test_excludes_from_git_config_global_and_system(self) -> None:
        # Given
        excludes = self.private_file()
        config = self.put("other-config", f"[core]\n\texcludesFile = {excludes}\n", root=self.home)

        for variables in ({"GIT_CONFIG_GLOBAL": str(config)},
                          {"GIT_CONFIG_SYSTEM": str(config), "GIT_CONFIG_NOSYSTEM": "0"}):
            with self.subTest(variables=sorted(variables)):
                # When / Then
                self.assert_left_out(variables)

    def test_excludes_from_git_config_count_and_parameters(self) -> None:
        # Given
        excludes = self.private_file()

        for variables in ({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.excludesFile",
                           "GIT_CONFIG_VALUE_0": "~/excludes"},
                          {"GIT_CONFIG_PARAMETERS": f"'core.excludesFile'='{excludes}'"}):
            with self.subTest(variables=sorted(variables)):
                # When / Then
                self.assert_left_out(variables)

    def test_empty_excludes_setting_turns_the_default_off(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        self.put(".config/git/ignore", "seen\n", root=self.home)
        self.put("seen", "x\n")
        self.git("config", "core.excludesFile", "")
        self.assertIn("seen", self.git("status", "--porcelain"))

        # When
        prepared = self.run_prepare()

        # Then
        self.assertEqual({"seen"}, self.paths(prepared))

    def test_unreadable_excludes_and_broken_config_are_refused(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        self.put("a.py", "two\n")
        (self.home / "folder").mkdir()
        broken = self.put("broken", "[core\n", root=self.home)

        for variables in ({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.excludesFile",
                           "GIT_CONFIG_VALUE_0": str(self.home / "folder")},
                          {"GIT_CONFIG_COUNT": "x"},
                          {"GIT_CONFIG_GLOBAL": str(broken)}):
            with self.subTest(variables=sorted(variables)), mock.patch.dict(os.environ, variables):
                # When / Then
                with self.assertRaises(prepare.Refused):
                    self.run_prepare()

        for value in ("/dev/null", str(self.home / "absent")):
            with self.subTest(value=value):
                self.git("config", "core.excludesFile", value)
                self.assertEqual({"a.py"}, self.paths(self.run_prepare()))


class InputsTest(RepoCase):
    def test_rename_delete_drop_and_line_lookup(self) -> None:
        # Given
        body = "".join(f"line {n}\n" for n in range(1, 21))
        self.init({"old.py": body, "gone.py": "g1\ng2\n", "package-lock.json": "{}\n"})
        self.git("mv", "old.py", "new.py")
        self.put("new.py", body.replace("line 5\n", "LINE\x0c5\n"))
        self.git("rm", "-q", "gone.py")
        self.put("package-lock.json", "[]\n")
        self.put("tests/test_a.py", "t\n")
        self.put("web/a.test.ts", MARKER + " HEAD\nit.only('x')\nprofit(1)\n")

        # When
        prepared = self.run_prepare()

        # Then
        lookup = prepare.line_lookup(prepared)
        renamed = self.entry(prepared, "new.py")
        self.assertEqual(("R", "old.py"), (renamed["status"], renamed["old_path"]))
        self.assertEqual({"old": [[5, 5]], "new": [[5, 5]]}, renamed["hunks"])
        self.assertEqual("line 5", lookup("old", "old.py", 5))
        self.assertEqual("line 5", lookup("old", "new.py", 5))
        self.assertEqual("LINE\x0c5", lookup("new", "new.py", 5))
        self.assertEqual("g2", lookup("old", "gone.py", 2))
        self.assertIsNone(lookup("new", "gone.py", 1))
        self.assertIsNone(lookup("old", "gone.py", 3))
        self.assertIsNone(lookup("new", "nothing", 1))
        inputs = Path(prepared["inputs_dir"])
        self.assertIn("line 5", (inputs / renamed["blame_file"]).read_text())
        self.assertEqual([{"path": "package-lock.json", "reason": "lock file"}], prepared["dropped"])
        self.assertIsNone(self.entry(prepared, "package-lock.json")["diff_file"])
        self.assertTrue(self.entry(prepared, "tests/test_a.py")["test"])
        self.assertFalse(renamed["test"])
        self.assertEqual(
            [("merge-conflict-marker", 1), ("focused-test", 2)],
            [(hit["rule"], hit["line"]) for hit in prepared["prescan"]],
        )
        self.assertTrue((inputs / "log.txt").read_text().startswith("commit "))

    def test_large_diff_is_split(self) -> None:
        # Given
        self.init({"big.txt": "x\n"})
        content = "".join(f"row {n} {'y' * 60}\n" for n in range(3000))
        self.put("big.txt", content)

        # When
        prepared = self.run_prepare()

        # Then
        parts = self.entry(prepared, "big.txt")["diff_parts"]
        sizes = [(Path(prepared["inputs_dir"]) / part).stat().st_size for part in parts]
        self.assertGreater(sum(sizes), 128 * 1024)
        self.assertLessEqual(max(sizes), PIPELINE["limits"]["max_diff_part_bytes"])
        self.assertEqual([[1, 3000]], self.entry(prepared, "big.txt")["hunks"]["new"])

    def test_base_docs_come_from_the_base_only(self) -> None:
        # Given
        self.init({
            "AGENTS.md": "root [run](docs/run.md) [out](../../etc/x.md) [web](https://invalid/x.md)\n",
            "src/CLAUDE.md": "nested\n",
            "other/AGENTS.md": "unrelated\n",
            "docs/run.md": "runbook\n",
            "src/a.py": "a\n",
            "REVIEW.md": "r" * 70000,
        })
        os.symlink("AGENTS.md", self.repo / "CLAUDE.md")
        self.git("checkout", "-q", "main")
        self.commit("link")
        self.git("checkout", "-q", "feature")
        self.git("merge", "-q", "main")
        self.put("AGENTS.md", "rewritten by the change\n")
        self.put("src/a.py", "b\n")

        # When
        prepared = self.run_prepare()

        # Then
        docs = Path(prepared["base_docs_dir"])
        self.assertEqual(["AGENTS.md", "src/CLAUDE.md", "docs/run.md"], [row["path"] for row in prepared["base_docs"]])
        self.assertIn("root [run]", (docs / "001.txt").read_text())
        self.assertEqual({"001.txt", "002.txt", "003.txt", "index.json"}, {p.name for p in docs.iterdir()})
        self.assertTrue(any("REVIEW.md" in warning for warning in prepared["warnings"]))
        self.assertTrue(any("CLAUDE.md" in warning for warning in prepared["warnings"]))


def review_of(prepared: dict, findings: list = (), examined: list | None = None) -> dict:
    """The real merge over passes that all finished; only main reports the findings."""
    if examined is None:
        examined = [entry["path"] for entry in prepared["changed"]]
    lookup = prepare.line_lookup(prepared)
    passes = []
    for name in PIPELINE["passes"]:
        body = {"findings": list(findings) if name == "main" else [], "files_examined": examined,
                "verdict": "ready", "confidence": 95, "briefing": "b"}
        parsed = results.parse_output(f"BEGIN-m\n{json.dumps(body)}\nEND-m", "m", name, lookup)
        passes.append({"name": name, "status": "ok", "reason": "", "model": "m", "cost_usd": 0.1,
                       "duration_s": 1.0, "parsed": parsed})
    return results.merge(passes, prepared, PIPELINE, lookup, [])


class CoverageGapTest(RepoCase):
    def assert_gap(self, prepared: dict, missing: list) -> None:
        review = review_of(prepared)
        self.assertEqual(missing, review["coverage"]["missing"])
        self.assertEqual("not_ready", review["verdict"])
        self.assertNotIn("\nNo findings.\n", report.render(review))

    def test_changed_files_that_cannot_be_named_are_missing_coverage(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        self.put("a.py", "two\n")
        self.put("new\nline.py", "n\n")
        with open(os.fsencode(self.repo) + b"/bad\xff.py", "wb") as handle:
            handle.write(b"b\n")

        # When
        prepared = self.run_prepare()

        # Then
        self.assertEqual(["bad\\xff.py", "new\\nline.py"], sorted(prepared["unnamed"]))
        self.assert_gap(prepared, ["bad\\xff.py", "new\\nline.py"])
        self.assertEqual(3, review_of(prepared)["coverage"]["total"])

    def test_only_unnamed_changes_are_neither_clean_nor_nothing_to_review(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        self.put("new\nline.py", "n\n")

        # When
        with self.assertRaises(prepare.Refused) as refused:
            self.run_prepare()

        # Then
        self.assertIn("nothing could be reviewed", refused.exception.reason)
        self.assertIn("new\\nline.py", refused.exception.reason)

    def test_embedded_repository_is_missing_coverage(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        self.git("init", "-q", str(self.repo / "nested"), cwd=self.tmp)
        self.put("nested/f", "f\n")
        self.put("a.py", "two\n")

        # When
        prepared = self.run_prepare()

        # Then
        self.assert_gap(prepared, ["nested"])

    def test_the_list_of_unread_paths_is_bounded(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        for number in range(30):
            self.put(f"{number:02d}\r{'x' * 200}\n.py", "n\n")

        # When
        with self.assertRaises(prepare.Refused) as refused:
            self.run_prepare()

        # Then
        reason = refused.exception.reason
        self.assertIn("30 changed paths", reason)
        self.assertIn("and 10 more", reason)
        self.assertNotIn("\r", reason)
        self.assertLess(len(reason), 3000)

    @unittest.skipIf(os.geteuid() == 0, "root reads every folder")
    def test_unreadable_folder_is_missing_coverage(self) -> None:
        # Given
        self.init({"a.py": "one\n"})
        self.put("a.py", "two\n")
        self.put("locked/f", "f\n")
        (self.repo / "locked").chmod(0)
        self.addCleanup((self.repo / "locked").chmod, 0o700)

        # When
        prepared = self.run_prepare()

        # Then
        self.assertEqual("not_ready", review_of(prepared)["verdict"])
        self.assertEqual(1, len(review_of(prepared)["coverage"]["missing"]))

    def test_findings_on_symlinks_and_submodules_are_accepted(self) -> None:
        # Given
        inner = self.tmp / "inner"
        self.git("init", "-q", str(inner), cwd=self.tmp)
        self.put("x", "1\n", root=inner)
        self.git("add", "-A", cwd=inner)
        self.git("commit", "-qm", "one", cwd=inner)
        self.init({"a.py": "one\n", "turns-link": "text\n"})
        self.git("checkout", "-q", "main")
        os.symlink("old-target", self.repo / "edited")
        os.symlink("gone-target", self.repo / "removed")
        os.symlink("was-link", self.repo / "turns-file")
        self.git("submodule", "add", "-q", str(inner), "sub")
        self.put(".gitmodules", (self.repo / ".gitmodules").read_text() + "\tignore = all\n")
        self.commit("links")
        self.git("checkout", "-qB", "feature")
        old_oid = self.git("rev-parse", "HEAD", cwd=self.repo / "sub").strip()
        self.put("x", "2\n", root=self.repo / "sub")
        self.git("commit", "-qam", "two", cwd=self.repo / "sub")
        new_oid = self.git("rev-parse", "HEAD", cwd=self.repo / "sub").strip()
        for name in ("edited", "removed", "turns-file", "turns-link"):
            (self.repo / name).unlink()
        os.symlink("/etc/passwd", self.repo / "added")
        os.symlink("new-target", self.repo / "edited")
        os.symlink("now-link", self.repo / "turns-link")
        self.put("turns-file", "now a file\n")
        self.git("add", "-A")
        self.git("update-index", "--cacheinfo", f"160000,{new_oid},sub")
        self.git("commit", "-qm", "change")
        expected = [
            ("added", "new", "/etc/passwd"), ("edited", "new", "new-target"), ("edited", "old", "old-target"),
            ("removed", "old", "gone-target"), ("turns-link", "new", "now-link"), ("turns-link", "old", "text"),
            ("turns-file", "new", "now a file"), ("turns-file", "old", "was-link"),
            ("sub", "new", f"Subproject commit {new_oid}"), ("sub", "old", f"Subproject commit {old_oid}"),
        ]

        # When
        prepared = self.run_prepare()

        # Then
        lookup = prepare.line_lookup(prepared)
        for path, side, text in expected:
            with self.subTest(path=path, side=side):
                self.assertEqual(text, lookup(side, path, 1))
                self.assertIsNone(lookup(side, path, 2))
                entry = self.entry(prepared, path)
                self.assertTrue(entry["reviewable"])
                self.assertTrue((Path(prepared["inputs_dir"]) / entry["diff_file"]).is_file())
        findings = [
            {"path": path, "line": 1, "side": side, "severity": "blocking", "confidence": 95, "category": "c",
             "title": f"{side} {path}", "body": "b"}
            for path, side, _ in expected
        ]
        review = review_of(prepared, findings)
        self.assertEqual((0, len(expected)), (review["malformed"], len(review["findings"])))
        self.assertEqual([], [found["title"] for found in review["findings"] if found["outside_hunk"]])


class SubmoduleHeadTest(RepoCase):
    def setUp(self) -> None:
        super().setUp()
        inner = self.tmp / "inner"
        self.git("init", "-q", str(inner), cwd=self.tmp)
        self.put("x.py", "x\n", root=inner)
        self.git("add", "-A", cwd=inner)
        self.git("commit", "-qm", "inner", cwd=inner)
        self.init({"a.py": "one\n"})
        self.git("checkout", "-q", "main")
        self.git("submodule", "add", "-q", str(inner), "sub")
        self.commit("add sub")
        self.git("checkout", "-qB", "feature")
        self.put("a.py", "two\n")
        self.sub = self.repo / "sub"

    def move_submodule(self) -> None:
        self.put("x.py", "y\n", root=self.sub)
        self.git("commit", "-qam", "moved", cwd=self.sub)

    def assert_unread(self, prepared: dict, reason: str) -> None:
        review = review_of(prepared)
        self.assertEqual(["sub"], review["coverage"]["missing"])
        self.assertEqual("not_ready", review["verdict"])
        self.assertIn(("sub", reason), {(row["path"], row["reason"]) for row in prepared["not_read"]})

    def test_a_moved_submodule_is_missing_coverage(self) -> None:
        # Given
        self.move_submodule()

        # When
        prepared = self.run_prepare()

        # Then
        self.assert_unread(prepared, "submodule, its checked out commit is not in the reviewed tree")

    def test_a_moved_submodule_with_a_git_folder_and_packed_refs_is_seen(self) -> None:
        # Given
        self.git("submodule", "deinit", "-q", "-f", "sub")
        self.git("clone", "-q", str(self.tmp / "inner"), str(self.sub), cwd=self.tmp)
        self.move_submodule()
        self.git("pack-refs", "--all", cwd=self.sub)

        # When
        prepared = self.run_prepare()

        # Then
        self.assert_unread(prepared, "submodule, its checked out commit is not in the reviewed tree")

    def test_a_staged_bump_with_a_further_move_is_counted_once(self) -> None:
        # Given
        self.move_submodule()
        self.git("add", "sub")
        self.put("x.py", "z\n", root=self.sub)
        self.git("commit", "-qam", "again", cwd=self.sub)

        # When
        coverage = review_of(self.run_prepare())["coverage"]

        # Then
        self.assertEqual((["sub"], 1, 2), (coverage["missing"], coverage["examined"], coverage["total"]))

    def test_an_unmoved_or_uninitialised_submodule_is_no_change(self) -> None:
        # Given
        # setUp leaves the submodule at its recorded commit
        unmoved = review_of(self.run_prepare())
        self.git("submodule", "deinit", "-q", "-f", "sub")

        # When
        uninitialised = review_of(self.run_prepare())

        # Then
        for review in (unmoved, uninitialised):
            self.assertEqual(([], "ready"), (review["coverage"]["missing"], review["verdict"]))

    def test_a_submodule_head_that_cannot_be_resolved_is_missing_coverage(self) -> None:
        # Given
        cases = {
            "broken pointer": lambda: (self.sub / ".git").write_text("gitdir: nowhere\n"),
            "empty git folder": lambda: ((self.sub / ".git").unlink(), (self.sub / ".git").mkdir()),
            "fifo": lambda: ((self.sub / ".git").rmdir(), os.mkfifo(self.sub / ".git")),
        }
        for name, damage in cases.items():
            with self.subTest(name):
                damage()

                # When
                prepared = self.run_prepare()

                # Then
                self.assert_unread(prepared, "submodule, its checked out commit cannot be resolved")

    def test_reading_the_head_executes_nothing_from_the_submodule_config(self) -> None:
        # Given
        self.move_submodule()
        for key, name in (("core.fsmonitor", "fsmonitor"), ("filter.x.clean", "clean"), ("core.pager", "pager")):
            script = self.put(f"{name}.sh", f"#!/bin/sh\ntouch '{self.tmp / name}'\ncat\n", root=self.tmp)
            script.chmod(0o755)
            self.git("config", key, str(script), cwd=self.sub)
        self.put(".git/modules/sub/info/attributes", "* filter=x\n")
        self.put("x.py", "dirty\n", root=self.sub)

        # When
        prepared = self.run_prepare()

        # Then
        self.assertEqual(["sub"], prepared["unnamed"])
        self.assertEqual([], [name for name in ("fsmonitor", "clean", "pager") if (self.tmp / name).exists()])
        # positive control: ordinary git status does enter the submodule
        self.git("status")
        self.assertTrue((self.tmp / "fsmonitor").exists())


class DamagedObjectTest(RepoCase):
    def test_a_blob_that_ends_early_is_refused(self) -> None:
        # Given
        self.init({"a.py": "one\n", "kept.bin": os.urandom(300_000)})
        oid = self.git("rev-parse", "HEAD:kept.bin").strip()
        loose = self.repo / ".git" / "objects" / oid[:2] / oid[2:]
        loose.chmod(0o600)
        loose.write_bytes(loose.read_bytes()[:150_000])
        shadow = gitsnap.make_shadow(gitsnap.open_repo(self.repo), self.tmp / "shadow")

        for limit in (None, 1000):
            with self.subTest(limit=limit):
                # When
                with gitsnap.Blobs(shadow) as blobs, self.assertRaises(prepare.Refused) as refused:
                    blobs.read(oid, limit)

                # Then
                self.assertIn(oid, refused.exception.reason)


class DamagedAfterPrepareTest(RepoCase):
    def assert_report_survives_damage(self, name: str) -> None:
        # Given
        self.init({"a.py": "one\n"})
        self.put("a.py", "two\n")
        prepared = self.run_prepare()
        oid = self.git("rev-parse", name).strip()
        loose = self.repo / ".git" / "objects" / oid[:2] / oid[2:]
        loose.chmod(0o600)
        loose.write_bytes(loose.read_bytes()[:5])
        found = {"path": "a.py", "line": 1, "side": "old", "severity": "blocking", "confidence": 90,
                 "category": "bug", "title": "t", "body": "b"}

        # When
        review = review_of(prepared, [found])

        # Then
        self.assertIsNone(prepare.line_lookup(prepared)("old", "a.py", 1))
        self.assertEqual(("not_ready", 1), (review["verdict"], review["lost_blocking"]["count"]))
        self.assertIn("## Malformed findings that could be blocking", report.render(review))
        damaged = oid if name == "HEAD:a.py" else prepared["base_sha"]
        [warning] = [text for text in review["warnings"] if "line text not read" in text]
        self.assertIn(damaged, warning)

    def test_a_blob_damaged_after_the_passes_still_gives_a_report(self) -> None:
        self.assert_report_survives_damage("HEAD:a.py")

    def test_a_tree_damaged_after_the_passes_still_gives_a_report(self) -> None:
        self.assert_report_survives_damage("HEAD^{tree}")


class DropRuleTest(RepoCase):
    def test_a_rename_is_dropped_only_when_both_names_match(self) -> None:
        # Given
        text = "".join(f"line {number}\n" for number in range(50))
        self.init({"src/auth.py": text, "vendor/lib.py": text.replace("line", "other")})
        self.git("mv", "src/auth.py", "vendor/auth.py")
        self.git("mv", "vendor/lib.py", "vendor/lib2.py")
        self.put("vendor/auth.py", text.replace("line 7\n", "changed\n"))

        # When
        prepared = self.run_prepare()

        # Then
        moved = self.entry(prepared, "vendor/auth.py")
        self.assertEqual(("src/auth.py", None, True), (moved["old_path"], moved["dropped"], moved["reviewable"]))
        self.assertEqual(["vendor/lib2.py"], [row["path"] for row in prepared["dropped"]])


class PureTest(unittest.TestCase):
    def test_link_resolution_and_globs(self) -> None:
        # Given
        # no setup: the functions are pure

        # When
        resolved = basedocs.resolve_link("a/b.md", "../c.md#part")

        # Then
        self.assertEqual("c.md", resolved)
        self.assertIsNone(basedocs.resolve_link("b.md", "../c.md"))
        self.assertTrue(prescan.glob_match("fixtures/a.json", "**/fixtures/**"))
        self.assertTrue(prescan.glob_match("a/b/yarn.lock", "*.lock"))


if __name__ == "__main__":
    unittest.main()
