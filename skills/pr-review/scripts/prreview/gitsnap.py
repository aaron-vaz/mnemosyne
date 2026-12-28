"""Read-only snapshot of a working tree, built in a throwaway GIT_DIR.

The repository's own config never applies to a command that could execute something.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

GIT_TIMEOUT_S = 600
INERT_SETTINGS = ("core.autocrlf", "core.filemode", "core.ignorecase", "core.symlinks")
SAFE_OVERRIDES = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null")
USER_CONFIG = re.compile(r"GIT_CONFIG_(?:GLOBAL|SYSTEM|NOSYSTEM|COUNT|PARAMETERS|KEY_\d+|VALUE_\d+)")


class Refused(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def base_env() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        GIT_NO_LAZY_FETCH="1",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_OPTIONAL_LOCKS="0",
        GIT_TERMINAL_PROMPT="0",
        LC_ALL="C",
    )
    return env


def user_config_env() -> dict[str, str]:
    """For config reads only, so that they see what the user's own git sees."""
    env = base_env()
    env.update({key: value for key, value in os.environ.items() if USER_CONFIG.fullmatch(key)})
    return env


def read_setting(cwd: Path, *args: str) -> str | None:
    """None when unset. A config read that fails is a refusal: an ignore rule could be lost."""
    done = run_git(["config", *args], user_config_env(), cwd, check=False)
    if done.returncode == 1:
        return None
    if done.returncode != 0:
        raise Refused("git cannot read the configuration: check the git config files and GIT_CONFIG_* variables")
    return os.fsdecode(done.stdout).rstrip("\n")


def run_git(
    args: list[str], env: dict[str, str], cwd: Path, data: bytes | None = None, check: bool = True
) -> subprocess.CompletedProcess:
    done = subprocess.run(
        ["git", *SAFE_OVERRIDES, *args],
        cwd=cwd,
        env=env,
        input=data if data is not None else b"",
        capture_output=True,
        timeout=GIT_TIMEOUT_S,
    )
    if check and done.returncode != 0:
        message = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise Refused(f"git {args[0]} failed: {message[-1] if message else done.returncode}")
    return done


def split_z(output: bytes) -> list[bytes]:
    return [item for item in output.split(b"\0") if item]


_WORKTREE_LABELS = ("HEAD", "branch", "bare", "detached", "locked", "prunable")


@dataclass
class RealRepo:
    top: Path
    git_dir: Path
    common_dir: Path
    object_format: str
    settings: dict[str, str]
    excludes_file: Path | None

    def query(self, *args: str, check: bool = True) -> str:
        done = run_git(list(args), base_env(), self.top, check=check)
        if done.returncode != 0:
            return ""
        return os.fsdecode(done.stdout).rstrip("\n")

    def checkouts(self) -> list[Path]:
        """Every working tree of the repository, the main one and the linked ones."""
        command = ["worktree", "list", "--porcelain"]
        done = run_git([*command, "-z"], base_env(), self.top, check=False)
        separator = "\0"
        # -z needs git 2.36
        if done.returncode != 0:
            done, separator = run_git(command, base_env(), self.top), "\n"
        paths, start = [], True
        for line in os.fsdecode(done.stdout).rstrip(separator).split(separator):
            label, _, value = line.partition(" ")
            if start and label == "worktree" and os.path.isabs(value):
                paths.append(Path(value))
            # a line break in a path ends up here without -z
            elif line and (start or label not in _WORKTREE_LABELS):
                raise Refused("cannot read the list of worktrees")
            start = not line
        if not paths:
            raise Refused("cannot read the list of worktrees")
        return paths

    def commit_of(self, ref: str) -> str:
        return self.query("rev-parse", "--verify", "--quiet", "--end-of-options", ref + "^{commit}", check=False)


def open_repo(path: Path) -> RealRepo:
    """Only rev-parse, symbolic-ref and config reads: none of them executes anything."""
    if not path.is_dir():
        raise Refused(f"not a directory: {path}")

    def query(cwd: Path, *args: str, check: bool = True) -> str:
        done = run_git(list(args), base_env(), cwd, check=check)
        return os.fsdecode(done.stdout).rstrip("\n") if done.returncode == 0 else ""

    top_text = query(path, "rev-parse", "--show-toplevel", check=False)
    if not top_text:
        raise Refused(f"not a git working tree: {path}")
    top = Path(top_text).resolve()
    git_dir = Path(query(top, "rev-parse", "--absolute-git-dir"))
    common_dir = Path(query(top, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    object_format = query(top, "rev-parse", "--show-object-format")
    settings = {}
    for key in INERT_SETTINGS:
        # --type=bool: a bare "ignorecase" line is true, and every spelling of true becomes "true"
        kind = ["--type=bool"] if key == "core.ignorecase" else []
        value = read_setting(top, *kind, "--get", key)
        if value:
            settings[key] = value
    return RealRepo(top, git_dir, common_dir, object_format, settings, _excludes_file(top))


def _excludes_file(top: Path) -> Path | None:
    configured = read_setting(top, "--type=path", "--get", "core.excludesFile")
    if configured == "":
        return None
    xdg = os.environ.get("XDG_CONFIG_HOME")
    home = os.environ.get("HOME")
    if configured is not None:
        path = top / configured
    elif xdg:
        path = top / xdg / "git" / "ignore"
    elif home:
        path = top / home / ".config" / "git" / "ignore"
    else:
        return None
    try:
        with path.open("rb") as handle:
            handle.read(1)
    except (FileNotFoundError, NotADirectoryError):
        pass
    except OSError as error:
        raise Refused(f"cannot read the git excludes file {path}: {error.strerror}") from None
    return path


def _config_quote(value: str) -> str:
    if "\n" in value:
        raise Refused("a configured path contains a newline")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _object_dirs(objects: Path) -> list[Path]:
    """The real object store and every alternate it chains to, as absolute paths."""
    found: list[Path] = []
    queue = [objects]
    while queue:
        current = queue.pop(0).resolve()
        if current in found or not current.is_dir():
            continue
        found.append(current)
        listing = current / "info" / "alternates"
        if not listing.is_file():
            continue
        for line in listing.read_bytes().split(b"\n"):
            if line and not line.startswith(b"#"):
                queue.append(current / os.fsdecode(line))
    return found


@dataclass
class Shadow:
    """The throwaway GIT_DIR, with a clean config and its own index and objects."""

    git_dir: Path
    work_tree: Path
    env: dict[str, str] = field(default_factory=dict)

    def git(self, *args: str, data: bytes | None = None, check: bool = True, literal: bool = False):
        env = dict(self.env, GIT_LITERAL_PATHSPECS="1") if literal else self.env
        return run_git(list(args), env, self.work_tree, data=data, check=check)

    def out(self, *args: str, **kwargs) -> bytes:
        return self.git(*args, **kwargs).stdout


def shadow_env(git_dir: Path, work_tree: Path) -> dict[str, str]:
    env = base_env()
    env.update(
        GIT_DIR=str(git_dir),
        GIT_WORK_TREE=str(work_tree),
        GIT_INDEX_FILE=str(git_dir / "index"),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL="/dev/null",
        GIT_ATTR_NOSYSTEM="1",
        HOME=str(git_dir),
        XDG_CONFIG_HOME=str(git_dir),
    )
    return env


def make_shadow(real: RealRepo, git_dir: Path) -> Shadow:
    git_dir.mkdir(mode=0o700)
    (git_dir / "refs").mkdir()
    (git_dir / "info").mkdir()
    (git_dir / "objects" / "info").mkdir(parents=True)
    (git_dir / "HEAD").write_text("ref: refs/heads/snapshot\n")
    alternates = b"".join(os.fsencode(path) + b"\n" for path in _object_dirs(real.common_dir / "objects"))
    (git_dir / "objects" / "info" / "alternates").write_bytes(alternates)

    core = {
        "repositoryformatversion": "0" if real.object_format == "sha1" else "1",
        "bare": "false",
        "fsmonitor": "false",
        "untrackedcache": "false",
        "hookspath": "/dev/null",
        "attributesfile": "/dev/null",
    }
    core.update({key.split(".", 1)[1]: value for key, value in real.settings.items()})
    if real.excludes_file is not None:
        core["excludesfile"] = str(real.excludes_file)
    lines = ["[core]"] + [f"\t{key} = {_config_quote(value)}" for key, value in core.items()]
    if real.object_format != "sha1":
        lines += ["[extensions]", f"\tobjectformat = {real.object_format}"]
    (git_dir / "config").write_bytes(os.fsencode("\n".join(lines) + "\n"))

    for source, target in ((real.common_dir / "info" / "exclude", git_dir / "info" / "exclude"),
                           (real.common_dir / "info" / "attributes", git_dir / "info" / "attributes"),
                           (real.common_dir / "shallow", git_dir / "shallow")):
        if source.is_file():
            shutil.copyfile(source, target)
    return Shadow(git_dir, real.top, shadow_env(git_dir, real.top))


@dataclass
class Snapshot:
    head_tree: str
    untracked: list[bytes]
    submodules: list[bytes]
    embedded: list[bytes]
    filtered: list[bytes]
    unread_submodules: dict[bytes, str]
    warnings: list[str]
    unread_folders: list[str]
    local_edits: list[bytes]
    aliases: list[bytes]


def _nul(paths: list[bytes]) -> bytes:
    return b"".join(path + b"\0" for path in paths)


def _seed_index(real: RealRepo, shadow: Shadow, head_sha: str) -> None:
    index = real.git_dir / "index"
    if not index.is_file():
        shadow.git("read-tree", head_sha)
        return
    # copy2 keeps the mtime: a newer index would defeat git's racy-clean check.
    shutil.copy2(index, shadow.git_dir / "index")
    for shared in real.git_dir.glob("sharedindex.*"):
        shutil.copy2(shared, shadow.git_dir / shared.name)


def _flags(shadow: Shadow) -> dict[bytes, tuple[bool, bool]]:
    """path -> (assume-unchanged, skip-worktree) of every flagged entry. Read before the index changes."""
    flags = {}
    for entry in split_z(shadow.out("ls-files", "-v", "-z")):
        tag, path = entry[:1], entry[2:]
        assumed, skipped = tag.islower(), tag in (b"S", b"s")
        if assumed or skipped:
            flags[path] = (assumed, skipped)
    return flags


def _occupant(root: bytes, path: bytes) -> bytes | None:
    """What sits in the work tree at a tracked path: the path itself, a parent that is no longer
    a directory (a file or a symlink), or None."""
    parts = path.split(b"/")
    for depth in range(1, len(parts) + 1):
        prefix = b"/".join(parts[:depth])
        try:
            mode = os.lstat(os.path.join(root, prefix)).st_mode
        except FileNotFoundError:
            return None
        # unreadable: assume something is there
        except OSError:
            return path
        if depth < len(parts) and not stat.S_ISDIR(mode):
            return prefix
    return path


def _is_real_dir(path: bytes) -> bool:
    return os.path.isdir(path) and not os.path.islink(path)


def _at_or_below(path: bytes, roots: set[bytes]) -> bool:
    parts = path.rstrip(b"/").split(b"/")
    return any(b"/".join(parts[:depth]) in roots for depth in range(1, len(parts) + 1))


def _fold(path: bytes) -> str:
    """Folds more than a file system does: a wrong match only leaves a path unread."""
    name = unicodedata.normalize("NFD", os.fsdecode(path))
    return unicodedata.normalize("NFD", name.upper().casefold())


def _identity(path: bytes) -> tuple[int, int] | None:
    try:
        found = os.lstat(path)
    except OSError:
        return None
    return found.st_dev, found.st_ino


def _respelled(root: bytes, paths: list[bytes], occupied: set[bytes]) -> list[bytes]:
    """The other spellings, among these paths and their parents, of what occupies a flagged path.
    Identity covers a file system whose folding _fold does not know."""
    if not occupied:
        return []
    folded = {_fold(path) for path in occupied}
    identities = {_identity(os.path.join(root, path)) for path in occupied} - {None}
    prefixes = {}
    for path in paths:
        parts = path.rstrip(b"/").split(b"/")
        prefixes.update(dict.fromkeys(b"/".join(parts[:depth]) for depth in range(1, len(parts) + 1)))
    return [
        prefix
        for prefix in prefixes
        if prefix not in occupied
        and (_fold(prefix) in folded or _identity(os.path.join(root, prefix)) in identities)
        # lstat follows a linked parent, and git refuses a pathspec beyond a symbolic link
        and _occupant(root, prefix) == prefix
    ]


def _clear_hiding_bits(shadow: Shadow, flags: dict, occupied: dict) -> list[bytes]:
    """Clears the bits of the flagged files, so that changed ones can be found. Returns their paths."""
    assumed = [path for path, (bit, _) in flags.items() if bit]
    # An absent sparse file keeps its bit, else it would show as deleted.
    skipped = [path for path, (_, bit) in flags.items() if bit and path in occupied]
    if assumed:
        shadow.git("update-index", "--no-assume-unchanged", "-z", "--stdin", data=_nul(assumed))
    if skipped:
        shadow.git("update-index", "--no-skip-worktree", "-z", "--stdin", data=_nul(skipped))
    return list(flags)


def _hide_local_edits(shadow: Shadow, flagged: list[bytes]) -> list[bytes]:
    """git status hides these paths and people keep credentials there: add must not read them.
    Returns those that differ from the index; diff-files writes no object."""
    if not flagged:
        return []
    differing = set(split_z(shadow.out("diff-files", "--name-only", "--no-renames", "-z")))
    shadow.git("update-index", "--skip-worktree", "-z", "--stdin", data=_nul(flagged))
    return [path for path in flagged if path in differing]


def _take_gitlinks(shadow: Shadow) -> list[tuple[bytes, bytes]]:
    """git add would run git status inside a submodule, under the submodule's own config."""
    links = []
    for entry in split_z(shadow.out("ls-files", "-s", "-z")):
        meta, path = entry.split(b"\t", 1)
        mode, oid = meta.split()[:2]
        if mode == b"160000":
            links.append((oid, path))
    if links:
        shadow.git("update-index", "--force-remove", "-z", "--stdin", data=_nul([path for _, path in links]))
    return links


def _unread_submodules(shadow: Shadow, links: list[tuple[bytes, bytes]]) -> dict[bytes, str]:
    """Submodules whose checked out commit differs from the snapshot's: that content is not reviewed."""
    unread = {}
    for oid, path in links:
        dot_git = os.path.join(os.fsencode(shadow.work_tree), path, b".git")
        # not initialised: nothing is checked out
        if not os.path.lexists(dot_git):
            continue
        head = _submodule_head(shadow.work_tree, dot_git)
        if head is None:
            unread[path] = "submodule, its checked out commit cannot be resolved"
        elif head != oid:
            unread[path] = "submodule, its checked out commit is not in the reviewed tree"
    return unread


def _submodule_head(cwd: Path, dot_git: bytes) -> bytes | None:
    """rev-parse runs nothing from the submodule's config. The explicit GIT_DIR stops the upward
    search, which would answer with the parent's HEAD for a broken .git."""
    try:
        mode = os.stat(dot_git).st_mode
    except OSError:
        return None
    # git would block on a fifo
    if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
        return None
    env = dict(base_env(), GIT_DIR=os.fsdecode(dot_git))
    done = run_git(["rev-parse", "--verify", "--quiet", "HEAD"], env, cwd, check=False)
    return done.stdout.strip() if done.returncode == 0 else None


def snapshot(real: RealRepo, shadow: Shadow, head_sha: str) -> Snapshot:
    """The content of a flagged path, and of whatever sits there now, is never read into the tree:
    the reviewed tree keeps its index entry."""
    _seed_index(real, shadow, head_sha)
    flags = _flags(shadow)
    if shadow.out("ls-files", "-u", "-z"):
        raise Refused("the index has unmerged entries: finish or abort the merge first")

    links = _take_gitlinks(shadow)
    link_paths = {path for _, path in links}
    root = os.fsencode(real.top)
    present = [
        (oid, path)
        for oid, path in links
        if _occupant(root, path) == path and _is_real_dir(os.path.join(root, path))
    ]
    occupied = {path: found for path in flags if (found := _occupant(root, path)) is not None}
    file_flags = {path: bits for path, bits in flags.items() if path not in link_paths}
    flagged = _clear_hiding_bits(shadow, file_flags, occupied)
    # Exits non-zero whenever a file is dirty.
    shadow.git("update-index", "-q", "--really-refresh", check=False)
    local_edits = _hide_local_edits(shadow, flagged)
    for path, (assumed, _) in flags.items():
        found = occupied.get(path)
        if path in link_paths and (
            assumed if found is None else found != path or not _is_real_dir(os.path.join(root, path))
        ):
            local_edits.append(path)
    local_edits += [found for path, found in occupied.items() if found != path]
    local_edits = list(dict.fromkeys(local_edits))

    others = split_z(shadow.out("ls-files", "-o", "--exclude-standard", "-z"))
    ignorecase = real.settings.get("core.ignorecase") == "true"
    respelled = []
    if ignorecase:
        tracked = split_z(shadow.out("ls-files", "-z"))
        respelled = _respelled(root, others + tracked, set(occupied.values()))
    aliases = [path for path in respelled if path not in local_edits]

    excluded = list(dict.fromkeys([path for _, path in present] + list(occupied.values()) + respelled))
    excluded_set = set(excluded)
    others = [path for path in others if not _at_or_below(path, excluded_set)]
    embedded = [path.rstrip(b"/") for path in others if path.endswith(b"/")]
    untracked = [path for path in others if not path.endswith(b"/")]
    pathspecs = [b"."] + [b":(exclude,literal)" + path for path in excluded + embedded]
    added = shadow.git("add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul", data=_nul(pathspecs))
    warnings = [
        line
        for line in added.stderr.decode("utf-8", "replace").splitlines()
        if "could not open directory" in line
    ]
    kept = dict.fromkeys(present + [(oid, path) for oid, path in links if path in flags])
    if kept:
        info = b"".join(b"160000 " + oid + b"\t" + path + b"\0" for oid, path in kept)
        shadow.git("update-index", "--add", "-z", "--index-info", data=info)

    head_tree = shadow.out("write-tree").decode().strip()
    return Snapshot(
        head_tree=head_tree,
        untracked=untracked,
        submodules=[path for _, path in present],
        embedded=embedded,
        filtered=_filtered_paths(shadow),
        unread_submodules=_unread_submodules(shadow, present),
        warnings=warnings,
        unread_folders=[_folder_of(line) for line in warnings],
        local_edits=local_edits,
        aliases=aliases,
    )


def _folder_of(warning: str) -> str:
    named = re.search(r"could not open directory '(.*?)/?'", warning)
    return named[1] if named else warning


def _filtered_paths(shadow: Shadow) -> list[bytes]:
    paths = shadow.out("ls-files", "-z")
    if not paths:
        return []
    fields = shadow.out("check-attr", "-z", "--stdin", "filter", data=paths).split(b"\0")
    triples = zip(fields[0::3], fields[1::3], fields[2::3])
    return [path for path, _, value in triples if value not in (b"unspecified", b"unset", b"set")]


class Blobs:
    """One cat-file --batch process; each request is written and read in turn."""

    def __init__(self, shadow: Shadow) -> None:
        self.process = subprocess.Popen(
            ["git", *SAFE_OVERRIDES, "cat-file", "--batch"],
            cwd=shadow.work_tree,
            env=shadow.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )

    def __enter__(self) -> Blobs:
        return self

    def __exit__(self, *exc) -> None:
        self.process.stdin.close()
        self.process.stdout.close()
        self.process.wait(timeout=GIT_TIMEOUT_S)

    def read(self, oid: str, limit: int | None = None) -> bytes | None:
        """None when the blob is larger than limit."""
        self.process.stdin.write(oid.encode() + b"\n")
        self.process.stdin.flush()
        header = self.process.stdout.readline().split()
        if len(header) != 3:
            raise Refused(f"object {oid} is missing from the repository")
        remaining = int(header[2]) + 1
        if limit is not None and remaining - 1 > limit:
            while remaining:
                remaining -= len(self._take(oid, min(remaining, 1 << 20)))
            return None
        return self._take(oid, remaining)[:-1]

    def _take(self, oid: str, size: int) -> bytes:
        """git writes the size before it unpacks the object, so a damaged one ends early."""
        data = self.process.stdout.read(size)
        if len(data) != size:
            raise Refused(f"object {oid} cannot be read in full: the repository is damaged")
        return data


def list_tree(shadow: Shadow, tree: str) -> dict[bytes, tuple[str, str]]:
    """path -> (mode, oid) for every non-directory entry."""
    entries = {}
    for entry in split_z(shadow.out("ls-tree", "-r", "-z", "--full-tree", tree)):
        meta, path = entry.split(b"\t", 1)
        mode, _, oid = meta.decode().split()
        entries[path] = (mode, oid)
    return entries
