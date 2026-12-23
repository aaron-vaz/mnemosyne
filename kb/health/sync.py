"""Keep the clone and the private KB store current: `kb/mnemosyne sync [--force] [--dry-run] [--json]`. Python 3.9, stdlib only.

One run pulls the clone (fast-forward only). For the private store it fetches, fast-forwards, commits entry files, merges a diverged upstream when the merge is clean and entry-only, then pushes.
It never rebases, stashes, resets, forces or runs an installer, and never merges the clone. State and result format: kb/health/AGENTS.md.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

_KB = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if _KB not in sys.path:
    sys.path.insert(0, _KB)
import kb_events  # noqa: E402
import paths  # noqa: E402

try:
    from learn.review import LOCK_NAME as REVIEW_LOCK_NAME  # noqa: E402
except Exception:  # pragma: no cover
    REVIEW_LOCK_NAME = ".review.lock"

SYNC_INTERVAL_S = 1800
LOCAL_TIMEOUT_S = 20
TERM_GRACE_S = 2
NET_TIMEOUT_S = 90
INDEX_TIMEOUT_S = 120
SNAPSHOT_TIMEOUT_S = 60
SEMANTIC_TIMEOUT_S = 3600
COMMIT_MESSAGE = "chore(kb): sync entries"
MERGE_MESSAGE = "chore(kb): merge entries from another machine"
RESULT_VERSION = 1

OK_CODES = ("ok", "absent")
SKIP_CODES = ("worktree", "detached", "no-upstream", "no-default-branch", "not-default-branch", "dirty", "diverged", "install-needed", "review-busy", "in-progress")
FAIL_CODES = ("fetch-failed", "merge-failed", "commit-failed", "push-rejected", "push-failed", "timeout", "git-missing", "index-failed", "state-failed")
STATUSES = ("ok", "skipped", "error")

ENTRY_NAMES_EXCLUDED = ("AGENTS.md", "README.md")
_ENTRY_PATH = re.compile(r"(?:archive/)?(?:[^/]+|rules/[^/]+|projects/[^/.][^/]*/[^/]+)\.md")

_INSTALL_FILES = (
    "install.sh", "kb/install.sh", "adapters/claude/settings.json", ".claude-plugin/marketplace.json",
    "adapters/claude/plugin/.claude-plugin/plugin.json")
_DROP_GIT_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX", "GIT_OBJECT_DIRECTORY")
_SSH_DEFAULT = "ssh -o ConnectTimeout=15 -o ServerAliveInterval=10 -o ServerAliveCountMax=3"
_TIME = "%Y-%m-%dT%H:%M:%SZ"
_IN_PROGRESS_PATHS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "BISECT_LOG",
                     "sequencer")


class SyncError(Exception):
    """A subprocess could not run: code is `timeout` or `git-missing`."""

    def __init__(self, code):
        Exception.__init__(self, code)
        self.code = code


# ---------------------------------------------------------------- module API

def _env(environ):
    return os.environ if environ is None else environ


def sync_dir(environ=None):
    return os.path.join(paths.state_dir(environ), "sync")


def enabled(environ=None):
    return _env(environ).get("MNEMOSYNE_SYNC") != "off"


def load_result(environ=None):
    try:
        with open(os.path.join(sync_dir(environ), "last-result.json"), "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != RESULT_VERSION or data.get("status") not in STATUSES:
        return None
    if not isinstance(data.get("codes"), list) or not isinstance(data.get("repos"), dict):
        return None
    return data


def install_needed(environ=None):
    return os.path.exists(os.path.join(sync_dir(environ), "install-needed"))


def _root(environ):
    return _env(environ).get("KB_HEALTH_ROOT") or os.path.dirname(_KB)


def _private_dir(environ):
    return _env(environ).get("KB_PRIVATE_DIR") or os.path.join(_root(environ), "kb", "private")


# ---------------------------------------------------------------- processes

def _kill_group(proc):
    """SIGTERM first so git can remove its lock files, then SIGKILL the whole group (ssh grandchildren too)."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (OSError, ProcessLookupError):
        pass
    try:
        proc.wait(timeout=TERM_GRACE_S)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass
    try:
        proc.kill()
    except OSError:
        pass
    proc.wait()


def _exec(argv, cwd, env, timeout):
    """(returncode, stdout, stderr). Output goes to temp files, so a grandchild that holds a pipe cannot block the read."""
    out = tempfile.TemporaryFile()
    err = tempfile.TemporaryFile()
    try:
        try:
            proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                    start_new_session=True)
        except OSError:
            raise SyncError("git-missing")
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            raise SyncError("timeout")
        out.seek(0)
        err.seek(0)
        return proc.returncode, out.read().decode("utf-8", "replace"), err.read().decode("utf-8", "replace")
    finally:
        out.close()
        err.close()


def _net_timeout(environ):
    try:
        value = float(_env(environ).get("MNEMOSYNE_SYNC_NET_TIMEOUT_S", ""))
    except ValueError:
        return NET_TIMEOUT_S
    return value if value > 0 else NET_TIMEOUT_S


class Git:
    def __init__(self, repo, environ):
        self.repo = repo
        self.environ = environ
        self.net_timeout = _net_timeout(environ)
        self._env = None

    def _build_env(self):
        env = {k: v for k, v in _env(self.environ).items() if k not in _DROP_GIT_ENV}
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GIT_OPTIONAL_LOCKS"] = "0"
        env["LC_ALL"] = "C"
        if "GIT_SSH_COMMAND" not in env and "GIT_SSH" not in env:
            configured = self._raw(["config", "core.sshCommand"], env)[1].strip()
            if not configured:
                env["GIT_SSH_COMMAND"] = _SSH_DEFAULT
        return env

    def _raw(self, args, env):
        return _exec(["git"] + list(args), self.repo, env, LOCAL_TIMEOUT_S)

    def run(self, args, network=False):
        if self._env is None:
            self._env = self._build_env()
        timeout = self.net_timeout if network else LOCAL_TIMEOUT_S
        return _exec(["git"] + list(args), self.repo, self._env, timeout)

    def ok(self, args, network=False):
        return self.run(args, network)[0] == 0


# ---------------------------------------------------------------- git helpers

def _status_entries(text):
    """Paths in `git status --porcelain -z` output: [(xy, path)], renames and copies also list the origin."""
    parts = text.split("\0")
    if parts and parts[-1] == "":
        parts.pop()
    entries = []
    index = 0
    while index < len(parts):
        item = parts[index]
        index += 1
        if len(item) < 4:
            continue
        xy, path = item[:2], item[3:]
        entries.append((xy, path))
        if xy[0] in "RC" or xy[1] in "RC":
            if index < len(parts):
                entries.append((xy, parts[index]))
            index += 1
    return entries


def _touches(path, other):
    return path == other or path.startswith(other + "/") or other.startswith(path + "/")


def _new_record():
    return {"pulled": 0, "committed": 0, "pushed": 0, "ahead": 0, "behind": 0, "code": "ok"}


def _counts(git):
    rc, out, _ = git.run(["rev-list", "--left-right", "--count", "HEAD...@{u}"])
    parts = out.split()
    if rc != 0 or len(parts) != 2 or not all(p.isdigit() for p in parts):
        return None
    return int(parts[0]), int(parts[1])


def _in_progress(git, repo):
    """True when a merge, cherry-pick, revert, rebase, bisect or an unmerged path is pending: the user's to finish."""
    for name in _IN_PROGRESS_PATHS:
        rc, out, _ = git.run(["rev-parse", "--git-path", name])
        if rc == 0 and out.strip() and os.path.lexists(os.path.join(repo, out.strip())):
            return True
    rc, out, _ = git.run(["status", "--porcelain", "-z", "--untracked-files=no"])
    if rc != 0:
        return False
    return any("U" in xy or xy in ("AA", "DD") for xy, _ in _status_entries(out))


def _check_eligible(git, repo):
    """The skip code for this repo, or None when it may sync."""
    rc, out, _ = git.run(["rev-parse", "--git-dir", "--git-common-dir"])
    lines = out.split("\n")
    if rc != 0 or len(lines) < 2:
        return "no-upstream"
    git_dir, common = (os.path.realpath(os.path.join(repo, line)) for line in lines[:2])
    if git_dir != common:
        return "worktree"
    if _in_progress(git, repo):
        return "in-progress"
    rc, branch, _ = git.run(["symbolic-ref", "-q", "--short", "HEAD"])
    branch = branch.strip()
    if rc != 0 or not branch:
        return "detached"
    rc, upstream, _ = git.run(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"])
    upstream = upstream.strip()
    if rc != 0 or not upstream:
        return "no-upstream"
    rc, head, _ = git.run(["symbolic-ref", "-q", "refs/remotes/origin/HEAD"])
    prefix = "refs/remotes/origin/"
    head = head.strip()
    if rc != 0 or not head.startswith(prefix) or len(head) == len(prefix):
        return "no-default-branch"
    default = head[len(prefix):]
    if branch != default or upstream != "origin/" + default:
        return "not-default-branch"
    return None


# Linked one by one once an overlay exists, so a new one needs the installer.
_OVERLAY_LINKED = ("skills/", "adapters/claude/agents/", "adapters/claude/rules/", "adapters/claude/references/",
                   "adapters/claude/scripts/", "adapters/claude/workflows/")


def _has_overlay(environ):
    env = _env(environ)
    overlays = os.path.join(env.get("HOME") or os.path.expanduser("~"), ".config", "mnemosyne", "overlays")
    try:
        names = os.listdir(overlays)
    except OSError:
        return False
    return any(not name.startswith(".") and os.path.isdir(os.path.join(overlays, name)) for name in names)


def _install_relevant(paths_changed, environ=None):
    overlay = _has_overlay(environ)
    for path in paths_changed:
        if overlay and (path.startswith(_OVERLAY_LINKED) or path == "adapters/claude/mcp.json"):
            return True
        if path in _INSTALL_FILES or path.startswith("adapters/claude/mods/"):
            return True
        if path.startswith("adapters/") and path.endswith("/install.sh"):
            return True
    return False


def _learn_state_dirs(environ):
    env = _env(environ)
    home = env.get("HOME") or os.path.expanduser("~")
    found = []
    for candidate in (env, {"HOME": home}):
        base = candidate.get("KB_LEARN_STATE") or os.path.join(paths.state_dir(candidate), "learn")
        real = os.path.realpath(os.path.expanduser(base))
        if real not in found:
            found.append(real)
    return found


def _take_review_locks(environ):
    """(fds, busy). Locks every existing learn state dir without blocking; never creates a dir."""
    fds = []
    for directory in _learn_state_dirs(environ):
        if not os.path.isdir(directory) or fcntl is None:
            continue
        try:
            fd = os.open(os.path.join(directory, REVIEW_LOCK_NAME), os.O_RDWR | os.O_CREAT, 0o600)
        except OSError:
            _release(fds)
            return [], True
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            _release(fds)
            return [], True
        fds.append(fd)
    return fds, False


def _release(fds):
    for fd in fds:
        try:
            os.close(fd)
        except OSError:
            pass


# ---------------------------------------------------------------- one repo

class Run:
    def __init__(self, environ, dry, state=None):
        self.environ = environ
        self.dry = dry
        self.state = state
        self.install_needed = False
        self.review_busy = False
        self.changed = False


def _write_marker(run):
    """Record at once that the clone pulled install files: a kill before the end of the run must not lose it."""
    if run.state is None:
        return
    try:
        _write_private(os.path.join(run.state, "install-needed"), "1\n")
    except OSError:
        pass


def _is_entry(path):
    name = path.rsplit("/", 1)[-1]
    return bool(_ENTRY_PATH.fullmatch(path)) and not name.startswith(".") and name not in ENTRY_NAMES_EXCLUDED


def _stageable(full):
    """False for a path that is now a directory or a special file; a missing path is a deletion and stays."""
    try:
        mode = os.lstat(full).st_mode
    except OSError:
        return True
    return stat.S_ISREG(mode) or stat.S_ISLNK(mode)


def _entry_changes(git):
    """[(path, needs_add)] for the changed entry files. An entry is a top-level, rules/ or projects/<name>/ *.md, live or archived."""
    rc, out, _ = git.run(["status", "--porcelain", "-z", "--untracked-files=all"])
    if rc != 0:
        return []
    found = {}
    for xy, path in _status_entries(out):
        if _is_entry(path) and _stageable(os.path.join(git.repo, path)):
            found[path] = found.get(path, False) or xy[1] != " "
    return sorted(found.items())


def _commit_entries(run, git, rec, locked=False):
    """Commit the entry files of the private store, and only those. Returns True when a commit was made.

    Literal pathspecs: git fails on a glob that matches nothing, and `commit --only` keeps every other staged file staged.
    Without `locked` the review lock is taken before the status read, so the reviewer cannot write between read and commit.
    """
    if locked or run.dry:
        return _commit_changes(run, git, rec)
    fds, busy = _take_review_locks(run.environ)
    try:
        if not busy:
            return _commit_changes(run, git, rec)
        if _entry_changes(git):
            run.review_busy = True
        return False
    finally:
        _release(fds)


def _commit_changes(run, git, rec):
    changes = _entry_changes(git)
    if run.dry:
        rec["would_commit"] = len(changes)
        return False
    if not changes:
        return False
    specs = [":(literal)" + path for path, _ in changes]
    to_add = [":(literal)" + path for path, needs_add in changes if needs_add]
    if to_add and git.run(["add", "-A", "--"] + to_add)[0] != 0:
        rec["code"] = "commit-failed"
        return False
    if git.run(["commit", "--only", "-m", COMMIT_MESSAGE, "--"] + specs)[0] != 0:
        rec["code"] = "commit-failed"
        return False
    rec["committed"] = len(changes)
    return True


def _sync_repo(run, repo, private):
    rec = _new_record()
    try:
        _sync_repo_steps(run, repo, private, rec)
    except SyncError as error:
        if rec["code"] == "ok":
            rec["code"] = error.code
    return rec


def _sync_repo_steps(run, repo, private, rec):
    git = Git(repo, run.environ)
    skip = _check_eligible(git, repo)
    if skip:
        rec["code"] = skip
        return
    if run.dry:
        _dry_steps(run, git, private, rec)
        return
    rc, _, _ = git.run(["fetch", "origin"], network=True)
    if rc != 0:
        rec["code"] = "fetch-failed"
        return
    counts = _counts(git)
    if counts is None:
        rec["code"] = "no-upstream"
        return
    ahead, behind = counts
    rec["ahead"], rec["behind"] = ahead, behind
    if not private:
        _sync_clone(run, git, rec)
        return
    _sync_private(run, git, rec)


def _sync_private(run, git, rec):
    """Fast-forward, commit and merge under the review lock, then push without it."""
    fds = []
    locked = rec["behind"] > 0 or bool(_entry_changes(git))
    if locked:
        fds, busy = _take_review_locks(run.environ)
        if busy:
            run.review_busy = True
            _push_ahead(git, rec)
            return
    try:
        if not _update_private(run, git, rec, locked):
            return
    finally:
        _release(fds)
    _push_ahead(git, rec)


def _push_ahead(git, rec):
    if rec["ahead"] > 0 and rec["behind"] == 0:
        _push(git, rec)
        _finish_counts(git, rec)


def _update_private(run, git, rec, locked):
    """True when the push step may follow."""
    ahead, behind = rec["ahead"], rec["behind"]
    blocked = False
    if behind > 0 and ahead == 0:
        if not _fast_forward(run, git, True, rec, behind):
            if rec["code"] != "dirty":
                _finish_counts(git, rec)
                return False
            blocked = True
            rec["code"] = "ok"
    if _commit_entries(run, git, rec, locked):
        run.changed = True
    if rec["code"] != "ok":
        return False
    _finish_counts(git, rec)
    if rec["ahead"] > 0 and rec["behind"] > 0:
        _merge_diverged(run, git, rec)
        _finish_counts(git, rec)
        if rec["code"] != "ok":
            return False
    elif blocked and rec["behind"] > 0:
        rec["code"] = "dirty"
        return False
    return True


def _dry_steps(run, git, private, rec):
    if private:
        _commit_entries(run, git, rec)
    counts = _counts(git)
    rec["ahead"], rec["behind"] = counts or (0, 0)
    rec["would_pull"] = rec["behind"]
    diverged = rec["ahead"] > 0 and rec["behind"] > 0
    if diverged:
        rec["code"] = "diverged"
    rec["would_push"] = private and not diverged and (rec["ahead"] > 0 or rec.get("would_commit", 0) > 0)


def _sync_clone(run, git, rec):
    if rec["ahead"] > 0 and rec["behind"] > 0:
        rec["code"] = "diverged"
        return
    if rec["behind"] > 0 and not _fast_forward(run, git, False, rec, rec["behind"]):
        _finish_counts(git, rec)
        return
    _finish_counts(git, rec)


def _is_clean(git):
    rc, out, _ = git.run(["status", "--porcelain", "-z", "--untracked-files=all"])
    return rc == 0 and not out


def _changed_names(git, base, tip):
    """Paths changed between two commits, renames listed as delete plus add; None when git fails."""
    rc, out, _ = git.run(["diff", "--name-only", "--no-renames", "-z", base, tip])
    if rc != 0:
        return None
    return [path for path in out.split("\0") if path]


def _merge_allowed(git):
    if not _is_clean(git):
        return False
    rc, base, _ = git.run(["merge-base", "HEAD", "@{u}"])
    base = base.strip()
    if rc != 0 or not base:
        return False
    ours = _changed_names(git, base, "HEAD")
    theirs = _changed_names(git, base, "@{u}")
    if ours is None or theirs is None:
        return False
    return all(_is_entry(path) for path in ours + theirs)


def _abort_merge(git):
    """Undo a started merge; True when no merge is left in progress."""
    try:
        git.run(["merge", "--abort"])
    except SyncError:
        pass
    try:
        return git.run(["rev-parse", "-q", "--verify", "MERGE_HEAD"])[0] != 0
    except SyncError:
        return False


def _merge_diverged(run, git, rec):
    """Merge the upstream into a diverged private store when only entry files changed and the merge is clean."""
    if not _merge_allowed(git):
        rec["code"] = "diverged"
        return
    behind = rec["behind"]
    try:
        merged = git.run(["merge", "--no-ff", "--no-edit", "-m", MERGE_MESSAGE, "@{u}"])[0] == 0
    except SyncError:
        _abort_merge(git)
        raise
    if not merged:
        rec["code"] = "diverged" if _abort_merge(git) else "merge-failed"
        return
    rec["pulled"] = behind
    run.changed = True


def _fast_forward(run, git, private, rec, behind):
    rc, out, _ = git.run(["diff", "--name-only", "--no-renames", "-z", "HEAD", "@{u}"])
    if rc != 0:
        rec["code"] = "merge-failed"
        return False
    incoming = [p for p in out.split("\0") if p]
    rc, out, _ = git.run(["status", "--porcelain", "-z", "--untracked-files=all"])
    if rc != 0:
        rec["code"] = "merge-failed"
        return False
    local = [path for _, path in _status_entries(out)]
    if any(_touches(path, other) for path in incoming for other in local):
        rec["code"] = "dirty"
        return False
    if git.run(["merge", "--ff-only", "@{u}"])[0] != 0:
        rec["code"] = "merge-failed"
        return False
    rec["pulled"] = behind
    run.changed = True
    if not private and _install_relevant(incoming, run.environ):
        run.install_needed = True
        _write_marker(run)
    return True


def _push(git, rec):
    rc, branch, _ = git.run(["symbolic-ref", "-q", "--short", "HEAD"])
    branch = branch.strip()
    if rc != 0 or not branch:
        rec["code"] = "detached"
        return
    ahead = rec["ahead"]
    rc, _, err = git.run(["push", "origin", "HEAD:refs/heads/" + branch], network=True)
    if rc == 0:
        rec["pushed"] = ahead
        return
    text = err.lower()
    rejected = "rejected" in text or "non-fast-forward" in text or "fetch first" in text
    rec["code"] = "push-rejected" if rejected else "push-failed"


def _finish_counts(git, rec):
    counts = _counts(git)
    if counts is not None:
        rec["ahead"], rec["behind"] = counts


def _private_record(run, private_dir):
    """A record, or None when the private store is not the top of its own git repo."""
    if not os.path.isdir(private_dir):
        return None
    real = os.path.realpath(private_dir)
    try:
        rc, out, _ = Git(real, run.environ).run(["rev-parse", "--show-toplevel"])
    except SyncError:
        return None
    if rc != 0 or os.path.realpath(out.strip()) != real:
        return None
    return _sync_repo(run, real, True)


# ---------------------------------------------------------------- index

def _search_kb(root, environ, args, timeout):
    env = dict(_env(environ))
    return _exec([os.path.join(root, "kb", "search-kb.sh")] + list(args), root, env, timeout)


def _semantic_installed(root, environ):
    env = _env(environ)
    home = env.get("KB_SEMANTIC_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".local", "share", "agent-kb")
    python = env.get("KB_SEMANTIC_PYTHON") or os.path.join(home, "venv", "bin", "python")
    return os.path.isfile(python) and os.access(python, os.X_OK) and os.path.isfile(os.path.join(root, "kb", "kb_semantic.py"))


def _try_lock(path):
    """The locked fd, or -1 when held."""
    if fcntl is None:
        return -1
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return -1
    return fd


def _rebuild(run, root):
    """(index, semantic) status words."""
    try:
        rc, _, _ = _search_kb(root, run.environ, ["--rebuild-index"], INDEX_TIMEOUT_S)
    except SyncError:
        rc = 1
    if rc != 0:
        return "failed", "not-needed"
    if not _semantic_installed(root, run.environ):
        return "rebuilt", "not-installed"
    fd = _try_lock(os.path.join(sync_dir(run.environ), "semantic.lock"))
    if fd < 0:
        return "rebuilt", "busy"
    os.close(fd)
    try:
        launcher = subprocess.Popen(
            ["/bin/sh", "-c", '"$@" &', "sh", sys.executable, "-I", "-B", os.path.realpath(__file__), "--semantic-child"],
            env=dict(_env(run.environ)), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True, cwd=root)
    except OSError:
        return "rebuilt", "not-installed"
    try:
        launcher.wait(timeout=LOCAL_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        launcher.kill()
        launcher.wait()
        return "rebuilt", "failed"
    return "rebuilt", "started"


def _semantic_child(environ):
    sdir = sync_dir(environ)
    if kb_events._inside_clone(os.path.join(sdir, "semantic.lock")):
        return 0
    kb_events._make_dirs(sdir)
    fd = _try_lock(os.path.join(sdir, "semantic.lock"))
    if fd < 0:
        return 0
    try:
        _search_kb(_root(environ), environ, ["--refresh-semantic"], SEMANTIC_TIMEOUT_S)
    except SyncError:
        pass
    finally:
        os.close(fd)
    return 0


# ---------------------------------------------------------------- state files

def _now():
    return time.strftime(_TIME, time.gmtime())


def _write_private(path, text):
    directory = os.path.dirname(path)
    fd, temp = tempfile.mkstemp(prefix=".tmp-", dir=directory)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temp, path)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def _touch_private(path):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
    os.close(fd)
    os.chmod(path, 0o600)
    os.utime(path, None)


def _summarise(repos, run, index, semantic):
    codes = set()
    for rec in repos.values():
        if rec["code"] not in OK_CODES:
            codes.add(rec["code"])
    if run.install_needed:
        codes.add("install-needed")
    if run.review_busy:
        codes.add("review-busy")
    if index == "failed":
        codes.add("index-failed")
    if any(code in FAIL_CODES for code in codes):
        status = "error"
    elif codes:
        status = "skipped"
    else:
        status = "ok"
    return status, sorted(codes)


def _format(result):
    if result.get("dry_run"):
        head = "sync dry run"
    else:
        head = "sync: " + result["status"]
    codes = ",".join(result.get("codes", [])) or "-"
    lines = ["%s (codes: %s)" % (head, codes)]
    for name in ("repo", "private"):
        rec = result["repos"][name]
        parts = ["%s=%s" % (key, rec[key]) for key in ("code", "pulled", "committed", "pushed", "ahead", "behind") if key in rec]
        parts += ["%s=%s" % (key, rec[key]) for key in ("would_commit", "would_pull", "would_push") if key in rec]
        lines.append("  %s: %s" % (name, " ".join(parts)))
    if "index" in result:
        lines.append("  index: %s, semantic: %s" % (result["index"], result["semantic"]))
    return "\n".join(lines)


def _codes_suffix(result):
    return " (codes: %s)" % ",".join(result["codes"]) if result.get("codes") else ""


def _emit(args, result):
    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        print(_format(result) if "repos" in result else "sync: " + result["status"] + _codes_suffix(result))


# ---------------------------------------------------------------- main

def _parser():
    parser = argparse.ArgumentParser(prog="mnemosyne sync", description="Pull the clone and the private KB store; push the private one.")
    parser.add_argument("--force", action="store_true", help="ignore the %d s interval" % SYNC_INTERVAL_S)
    parser.add_argument("--dry-run", action="store_true", help="show what a run would do from local state; write nothing")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    parser.add_argument("--semantic-child", action="store_true", help=argparse.SUPPRESS)
    return parser


def _snapshot(root, environ):
    if _env(environ).get("MNEMOSYNE_SYNC_SNAPSHOT") == "off":
        return
    try:
        _exec([os.path.join(root, "kb", "mnemosyne"), "snapshot"], root, dict(_env(environ)), SNAPSHOT_TIMEOUT_S)
    except SyncError:
        pass


def main(argv=None, environ=None):
    args = _parser().parse_args(argv)
    env = _env(environ)
    if args.semantic_child:
        return _semantic_child(env)
    if "KB_LEARN_CHILD" in env:
        return 0
    if not enabled(env):
        _emit(args, {"status": "off"})
        return 0
    root = _root(env)
    private_dir = _private_dir(env)
    if args.dry_run:
        return _dry_run(args, env, root, private_dir)

    sdir = sync_dir(env)
    if kb_events._inside_clone(os.path.join(sdir, "sync.lock")) or fcntl is None:
        _emit(args, {"status": "off"})
        return 0
    old_umask = os.umask(0o077)
    try:
        kb_events._make_dirs(sdir)
        lock_fd = _try_lock(os.path.join(sdir, "sync.lock"))
    except OSError:
        return _state_failed(args)
    finally:
        os.umask(old_umask)
    if lock_fd < 0:
        _emit(args, {"status": "busy"})
        return 0
    try:
        stamp = os.path.join(sdir, "last-run")
        if not args.force:
            try:
                age = time.time() - os.stat(stamp).st_mtime
            except OSError:
                age = None
            if age is not None and 0 <= age < SYNC_INTERVAL_S:
                _emit(args, {"status": "throttled"})
                return 0
        try:
            _touch_private(stamp)
        except OSError:
            return _state_failed(args)
        return _real_run(args, env, root, private_dir, sdir)
    finally:
        os.close(lock_fd)


def _state_failed(args):
    _emit(args, {"status": "error", "codes": ["state-failed"]})
    return 1


def _dry_run(args, env, root, private_dir):
    run = Run(env, True)
    repos = {"repo": _sync_repo(run, root, False)}
    repos["private"] = _private_record(run, private_dir) or dict(_new_record(), code="absent")
    status, codes = _summarise(repos, run, "not-needed", "not-needed")
    result = {"dry_run": True, "status": status, "codes": codes, "repos": repos}
    _emit(args, result)
    return 0


def _real_run(args, env, root, private_dir, sdir):
    started_at = _now()
    began = time.time()
    previous = load_result(env)
    run = Run(env, False, sdir)
    repos = {"repo": _sync_repo(run, root, False)}
    repos["private"] = _private_record(run, private_dir) or dict(_new_record(), code="absent")
    index, semantic = "not-needed", "not-needed"
    if run.changed:
        index, semantic = _rebuild(run, root)
    state_ok = True
    if run.install_needed:
        try:
            _write_private(os.path.join(sdir, "install-needed"), "1\n")
        except OSError:
            state_ok = False
    status, codes = _summarise(repos, run, index, semantic)
    failures = 0
    if status == "error":
        failures = (previous.get("consecutive_failures", 0) if previous else 0)
        failures = (failures if isinstance(failures, int) and not isinstance(failures, bool) and failures >= 0 else 0) + 1
    finished = _now()
    last_ok = finished if status == "ok" else (previous or {}).get("last_ok")
    first_run = (previous or {}).get("first_run")
    result = {
        "version": RESULT_VERSION, "started": started_at, "finished": finished, "status": status, "codes": codes,
        "consecutive_failures": failures, "repos": repos, "index": index, "semantic": semantic,
        "last_ok": last_ok if isinstance(last_ok, str) else None,
        "first_run": first_run if isinstance(first_run, str) else started_at}
    try:
        _write_private(os.path.join(sdir, "last-result.json"), json.dumps(result, sort_keys=True) + "\n")
    except OSError:
        state_ok = False
    if not state_ok:
        result["status"] = status = "error"
        result["codes"] = codes = sorted(set(codes) | {"state-failed"})
    kb_events.record("sync", "run", status, ms=int((time.time() - began) * 1000),
                     n=repos["repo"]["pulled"] + repos["private"]["pulled"], detail=",".join(codes) or "-", actor="monitor",
                     environ=env)
    if previous is None or previous.get("status") != status or previous.get("codes") != codes:
        _snapshot(root, env)
    _emit(args, result)
    return 1 if status == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
