"""Stages 2 and 3: snapshot the working tree, export it and precompute the review inputs."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from pathlib import Path

from prreview import basedocs, gitsnap, prescan
from prreview.gitsnap import Refused

__all__ = ["NothingToReview", "Refused", "line_lookup", "prepare"]

LIMITS = {
    "max_changed_files": 500,
    "max_file_bytes": 5_000_000,
    "max_diff_part_bytes": 60_000,
    "max_blame_ranges": 100,
    "log_commits": 30,
    "max_base_docs": 20,
    "max_base_doc_bytes": 60_000,
    "max_base_docs_total_bytes": 250_000,
}
NAMED_PATHS = 20
NAME_LENGTH = 100
HUNK = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
# a .gitmodules "ignore" setting in the reviewed tree must not hide a submodule change
DIFF_ARGS = ("diff-tree", "-r", "-M", "--no-ext-diff", "--no-textconv", "--no-color", "--ignore-submodules=none")


class NothingToReview(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def prepare(repo: Path, base_ref: str | None, run_dir: Path, pipeline: dict, prescan_rules: list) -> dict:
    limits = {**LIMITS, **pipeline.get("limits", {})}
    real = gitsnap.open_repo(Path(repo))
    run_dir = Path(run_dir)
    run_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    run_dir = run_dir.resolve()
    if run_dir == real.top or real.top in run_dir.parents:
        raise Refused("the run directory is inside the repository")

    head_sha = real.commit_of("HEAD")
    if not head_sha:
        raise Refused("the repository has no commit yet")
    base_ref, base_tip = _resolve_base(real, base_ref)

    shadow = gitsnap.make_shadow(real, run_dir / "git")
    merged = shadow.git("merge-base", base_tip, head_sha, check=False)
    if merged.returncode != 0:
        raise Refused(f"no merge base between {base_ref} and HEAD")
    base_sha = merged.stdout.decode().split()[0]
    snap = gitsnap.snapshot(real, shadow, head_sha)

    tree_dir, inputs_dir, docs_dir = run_dir / "tree", run_dir / "inputs", run_dir / "base-docs"
    for folder in (tree_dir, inputs_dir, inputs_dir / "diffs", inputs_dir / "blame", docs_dir):
        folder.mkdir(mode=0o700)

    not_read: list[dict] = []
    stripped = _export(shadow, snap, tree_dir, pipeline, limits, not_read)
    changed, dropped, added, unnamed = _changes(
        shadow, base_sha, snap.head_tree, inputs_dir, pipeline, limits, not_read
    )
    # unread content that "changed" cannot list still counts against coverage
    unnamed += [_printable(path) for path in [*snap.embedded, *snap.unread_submodules]] + snap.unread_folders
    unnamed = list(dict.fromkeys(unnamed))
    _require_reviewable(changed, unnamed, base_ref)

    hits, left_out = prescan.scan(added, prescan_rules)
    base_docs, doc_warnings = basedocs.collect(
        shadow, base_sha + "^{tree}", _changed_paths(changed), docs_dir, limits
    )

    warnings = snap.warnings + doc_warnings
    if snap.filtered:
        names = ", ".join(_printable(path) for path in snap.filtered[:20])
        warnings.append(f"no filter ran; {len(snap.filtered)} paths have a filter attribute: {names}")
    if left_out:
        warnings.append(f"pre-scan: {left_out} further hits left out")

    untracked = [path.decode() for path in snap.untracked if not path_problem(path)]

    (inputs_dir / "index.json").write_text(json.dumps(changed_index(changed), indent=1) + "\n")
    (inputs_dir / "prescan.json").write_text(json.dumps(hits, indent=1) + "\n")
    log = shadow.out(
        "log", "--no-show-signature", "--no-decorate", "--date=short",
        f"--max-count={limits['log_commits']}", "--format=commit %h %ad%n%s%n%b", head_sha,
    )
    (inputs_dir / "log.txt").write_bytes(log)

    prepared = {
        "repo": str(real.top),
        "base_ref": base_ref,
        "base_sha": base_sha,
        "head_sha": head_sha,
        "head_tree": snap.head_tree,
        "tree_dir": str(tree_dir),
        "inputs_dir": str(inputs_dir),
        "base_docs_dir": str(docs_dir),
        "changed": changed,
        "unnamed": unnamed,
        "untracked": untracked,
        "not_read": not_read,
        "dropped": dropped,
        "stripped": stripped,
        "base_docs": base_docs,
        "prescan": hits,
        "warnings": warnings,
    }
    (run_dir / "prepared.json").write_text(json.dumps(prepared, indent=1) + "\n")
    return prepared


def _require_reviewable(changed: list[dict], unnamed: list[str], base_ref: str) -> None:
    """Before the canary and the passes, which cost money."""
    if any(entry["reviewable"] for entry in changed):
        return
    unread = unnamed + [entry["path"] for entry in changed if not entry["dropped"]]
    if unread:
        names = ", ".join(_short_name(path) for path in unread[:NAMED_PATHS])
        more = f" and {len(unread) - NAMED_PATHS} more" if len(unread) > NAMED_PATHS else ""
        raise Refused(
            f"nothing could be reviewed against {base_ref}; {len(unread)} changed paths were not read: {names}{more}"
        )
    if changed:
        raise NothingToReview(f"all {len(changed)} changed files are dropped by the pipeline rules")
    raise NothingToReview(f"no changes against {base_ref}")


def _short_name(path: str) -> str:
    """One line and bounded: the branch picks file names."""
    line = "".join(char if char.isprintable() else "?" for char in path)
    return line if len(line) <= NAME_LENGTH else line[:NAME_LENGTH] + "..."


def _changed_paths(changed: list[dict]) -> list[str]:
    """Old names too: a moved file still answers to the docs of the folder it left."""
    return [path for entry in changed for path in (entry["path"], entry["old_path"]) if path]


def changed_index(changed: list[dict]) -> list[dict]:
    keys = ("path", "old_path", "status", "added", "deleted", "test", "dropped", "reviewable")
    return [
        {**{key: entry[key] for key in keys}, "diff_files": entry["diff_parts"], "blame_file": entry["blame_file"]}
        for entry in changed
    ]


def _resolve_base(real: gitsnap.RealRepo, base_ref: str | None) -> tuple[str, str]:
    if base_ref is not None:
        sha = real.commit_of(base_ref)
        if not sha:
            raise Refused(f"unknown base ref: {base_ref}")
        return base_ref, sha
    default = real.query("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD", check=False)
    candidates = [default] if default else []
    candidates += ["refs/remotes/origin/main", "refs/remotes/origin/master"]
    for candidate in candidates:
        sha = real.commit_of(candidate)
        if sha:
            return candidate.removeprefix("refs/remotes/"), sha
    raise Refused("no default branch of origin found: name the base with --base")


def _is_utf8(path: bytes) -> bool:
    try:
        path.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _printable(path: bytes) -> str:
    return path.decode("utf-8", "backslashreplace").replace("\n", "\\n")


def path_problem(path: bytes) -> str | None:
    """Why a tree path must not be written or named to the passes."""
    if not _is_utf8(path):
        return "file name is not UTF-8"
    if b"\n" in path or b"\0" in path:
        return "file name contains a newline or NUL"
    parts = path.split(b"/")
    if path.startswith(b"/") or any(part in (b"", b".", b"..") for part in parts):
        return "path escapes the export directory"
    if any(part.lower() == b".git" for part in parts):
        return "path has a .git component"
    return None


def _export(
    shadow: gitsnap.Shadow, snap: gitsnap.Snapshot, tree_dir: Path, pipeline: dict, limits: dict, not_read: list
) -> list[str]:
    strip = {name.casefold() for name in pipeline.get("strip_names", [])}
    stripped: list[str] = []
    for path in snap.embedded:
        not_read.append({"path": _printable(path), "reason": "embedded git repository"})
    for path in snap.local_edits:
        not_read.append({"path": _printable(path), "reason": "local edits not read (skip-worktree or assume-unchanged)"})
    for path in snap.aliases:
        reason = "not read: same file, or same name ignoring case, as a path flagged skip-worktree or assume-unchanged"
        not_read.append({"path": _printable(path), "reason": reason})
    with gitsnap.Blobs(shadow) as blobs:
        for raw, (mode, oid) in gitsnap.list_tree(shadow, snap.head_tree).items():
            problem = path_problem(raw)
            if problem:
                not_read.append({"path": _printable(raw), "reason": problem})
                continue
            path = raw.decode()
            if any(part.casefold() in strip for part in path.split("/")):
                stripped.append(path)
                continue
            if mode == "120000":
                not_read.append({"path": path, "reason": "symlink"})
                continue
            if mode == "160000":
                reason = snap.unread_submodules.get(raw, "submodule, its content is not read")
                not_read.append({"path": path, "reason": reason})
                continue
            data = blobs.read(oid, limits["max_file_bytes"])
            if data is None:
                not_read.append({"path": path, "reason": "file is over the size limit"})
                continue
            target = tree_dir / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    return stripped


def _raw_changes(shadow: gitsnap.Shadow, base: str, head: str) -> list[dict]:
    fields = shadow.out(*DIFF_ARGS, "-z", "--raw", "--no-abbrev", "--no-commit-id", base, head).split(b"\0")
    rows = []
    position = 0
    while position < len(fields) - 1:
        old_mode, new_mode, old_oid, new_oid, status = fields[position].decode().lstrip(":").split()
        paths = 2 if status[0] in "RC" else 1
        old = fields[position + 1]
        new = fields[position + paths]
        rows.append(
            {
                "status": status[0],
                "old": old,
                "new": new,
                "old_oid": old_oid if old_mode in basedocs.REGULAR_MODES else None,
                "new_oid": new_oid if new_mode in basedocs.REGULAR_MODES else None,
            }
        )
        position += paths + 1
    return rows


def _numstat(shadow: gitsnap.Shadow, base: str, head: str) -> dict[bytes, tuple[bytes, bytes]]:
    fields = shadow.out(*DIFF_ARGS, "-z", "--numstat", "--no-commit-id", base, head).split(b"\0")
    counts = {}
    position = 0
    while position < len(fields) - 1:
        added, deleted, path = fields[position].split(b"\t", 2)
        if path:
            position += 1
        else:
            path = fields[position + 2]
            position += 3
        counts[path] = (added, deleted)
    return counts


def _has_nul(blobs: gitsnap.Blobs, row: dict, limit: int) -> bool:
    for oid in (row["old_oid"], row["new_oid"]):
        if oid is None:
            continue
        data = blobs.read(oid, limit)
        if data is None or b"\0" in data[:8000]:
            return True
    return False


def _ranges(numbers: list[int]) -> list[list[int]]:
    ranges: list[list[int]] = []
    for number in numbers:
        if ranges and number == ranges[-1][1] + 1:
            ranges[-1][1] = number
        else:
            ranges.append([number, number])
    return ranges


def parse_patch(patch: bytes) -> tuple[list[int], list[tuple[int, bytes]]]:
    """(removed old line numbers, added (new line number, text))."""
    removed: list[int] = []
    added: list[tuple[int, bytes]] = []
    old = new = old_left = new_left = 0
    # Split on \n only: splitlines() would shift the numbers against git.
    for line in patch.split(b"\n"):
        if old_left <= 0 and new_left <= 0:
            header = HUNK.match(line)
            if header:
                old, new = int(header[1]), int(header[3])
                old_left = 1 if header[2] is None else int(header[2])
                new_left = 1 if header[4] is None else int(header[4])
            continue
        if line.startswith(b"-"):
            removed.append(old)
            old, old_left = old + 1, old_left - 1
        elif line.startswith(b"+"):
            added.append((new, line[1:].removesuffix(b"\r")))
            new, new_left = new + 1, new_left - 1
        elif not line.startswith(b"\\"):
            old, old_left = old + 1, old_left - 1
            new, new_left = new + 1, new_left - 1
    return removed, added


def split_diff(patch: bytes, limit: int) -> list[bytes]:
    parts: list[bytes] = []
    current = b""
    for line in patch.splitlines(keepends=True):
        if current and len(current) + len(line) > limit:
            parts.append(current)
            current = b""
        while len(line) > limit:
            parts.append(line[:limit])
            line = line[limit:]
        current += line
    if current:
        parts.append(current)
    return parts


def _drop_rule(row: dict, pipeline: dict) -> dict | None:
    """Both names of a rename must match, else a move into such a folder would hide a reviewed file."""
    found = None
    for name in (row["old"], row["new"]):
        path = name.decode("utf-8", "replace")
        found = next((rule for rule in pipeline.get("drop_rules", []) if prescan.glob_match(path, rule["glob"])), None)
        if not found:
            return None
    return found


def _file_pathspecs(row: dict, rows: list[dict]) -> list[bytes]:
    """A pathspec also matches a folder of that name, so changed files under it are excluded."""
    own = dict.fromkeys((row["old"], row["new"]))
    folders = tuple(path + b"/" for path in own)
    others = {path for other in rows for path in (other["old"], other["new"]) if path.startswith(folders)}
    return [b":(literal)" + path for path in own] + [
        b":(exclude,literal)" + path for path in sorted(others - own.keys())
    ]


def _changes(
    shadow: gitsnap.Shadow, base: str, head: str, inputs_dir: Path, pipeline: dict, limits: dict, not_read: list
) -> tuple[list[dict], list[dict], list[tuple[str, int, str]], list[str]]:
    """Also returns the changed files whose name cannot be listed as changed, for display."""
    rows = _raw_changes(shadow, base, head)
    kept = sum(1 for row in rows if not _drop_rule(row, pipeline))
    if kept > limits["max_changed_files"]:
        raise Refused(f"{kept} changed files is over the limit of {limits['max_changed_files']}")
    counts = _numstat(shadow, base, head)
    changed: list[dict] = []
    dropped: list[dict] = []
    added_lines: list[tuple[str, int, str]] = []
    listed = {row["path"] for row in not_read}
    unnamed: list[str] = []
    # blame maps authors through the .mailmap of its work tree: it gets an empty one
    no_files = inputs_dir.parent / "blame-tree"
    no_files.mkdir(mode=0o700)
    blamer = gitsnap.Shadow(shadow.git_dir, no_files, gitsnap.shadow_env(shadow.git_dir, no_files))
    with gitsnap.Blobs(shadow) as blobs:
        for number, row in enumerate(sorted(rows, key=lambda item: item["new"]), 1):
            problem = path_problem(row["new"]) or path_problem(row["old"])
            if problem:
                name = _printable(row["new"])
                unnamed.append(name)
                if name not in listed:
                    not_read.append({"path": name, "reason": problem})
                continue
            path, old_path = row["new"].decode(), row["old"].decode()
            added, deleted = counts.get(row["new"], (b"0", b"0"))
            binary = added == b"-"
            rule = _drop_rule(row, pipeline)
            entry = {
                "path": path,
                "old_path": old_path if row["status"] == "R" else None,
                "status": row["status"],
                "added": 0 if binary else int(added),
                "deleted": 0 if binary else int(deleted),
                "test": prescan.matches_any(path, pipeline.get("test_globs", [])),
                "dropped": rule["reason"] if rule else None,
                "reviewable": not rule and not binary,
                "hunks": {"old": [], "new": []},
                "diff_file": None,
                "diff_parts": [],
                "blame_file": None,
            }
            changed.append(entry)
            if rule:
                dropped.append({"path": path, "reason": rule["reason"]})
                continue
            if binary:
                text = not _has_nul(blobs, row, limits["max_file_bytes"])
                reason = "shown as binary by a diff attribute, not reviewed" if text else "binary file, not reviewed"
                not_read.append({"path": path, "reason": reason})
                continue
            pathspecs = _file_pathspecs(row, rows)
            patch = shadow.out(*DIFF_ARGS, "-p", "--no-commit-id", base, head, "--", *pathspecs)
            removed, added_here = parse_patch(patch)
            entry["hunks"] = {"old": _ranges(removed), "new": _ranges([line for line, _ in added_here])}
            added_lines += [(path, line, text.decode("utf-8", "replace")) for line, text in added_here]

            parts = split_diff(patch, limits["max_diff_part_bytes"])
            for index, part in enumerate(parts, 1):
                suffix = f"-part{index}" if len(parts) > 1 else ""
                name = f"diffs/{number:04d}{suffix}.diff"
                (inputs_dir / name).write_bytes(part)
                entry["diff_parts"].append(name)
            entry["diff_file"] = entry["diff_parts"][0] if parts else None

            spans = entry["hunks"]["old"][: limits["max_blame_ranges"]]
            if spans:
                options = [f"-L{start},{end}" for start, end in spans]
                blame = blamer.git("blame", "--no-textconv", "--date=short", *options, base, "--", old_path, check=False)
                if blame.returncode == 0:
                    entry["blame_file"] = f"blame/{number:04d}.txt"
                    (inputs_dir / entry["blame_file"]).write_bytes(blame.stdout)
    return changed, dropped, added_lines, unnamed


def line_lookup(prepared: dict) -> Callable[[str, str, int], str | None]:
    """Reads blobs from the throwaway repo: tree/ lacks stripped and dropped files."""
    git_dir = Path(prepared["tree_dir"]).parent / "git"
    shadow = gitsnap.Shadow(git_dir, git_dir.parent, gitsnap.shadow_env(git_dir, git_dir.parent))
    renamed = {entry["path"]: entry["old_path"] for entry in prepared["changed"] if entry["old_path"]}
    trees: dict[str, dict] = {}
    files: dict[str, list[bytes]] = {}

    def damaged(what: str, error: Refused) -> None:
        # the report copies this list, so a finding lost here has its cause in the report
        text = f"damaged object, line text not read from {what}: {error.reason}"
        if text not in prepared["warnings"]:
            prepared["warnings"].append(text)

    def lookup(side: str, path: str, line: int) -> str | None:
        if side not in ("new", "old") or type(line) is not int or line < 1 or not isinstance(path, str):
            return None
        if side not in trees:
            tree = prepared["head_tree"] if side == "new" else prepared["base_sha"] + "^{tree}"
            # the passes are paid for by now: a damaged object costs its findings, not the report
            try:
                trees[side] = gitsnap.list_tree(shadow, tree)
            except Refused as error:
                damaged(f"tree {tree}", error)
                trees[side] = {}
        if side == "old":
            path = renamed.get(path, path)
        try:
            entry = trees[side].get(os.fsencode(path))
        except UnicodeEncodeError:
            return None
        if entry is None:
            return None
        mode, oid = entry
        if oid not in files:
            # as the diff shows them: a symlink is its target text, a submodule is its commit
            if mode == "160000":
                lines = [b"Subproject commit " + oid.encode()]
            else:
                try:
                    with gitsnap.Blobs(shadow) as blobs:
                        lines = blobs.read(oid).split(b"\n")
                except Refused as error:
                    damaged(f"{path} ({oid})", error)
                    lines = []
            if lines and lines[-1] == b"":
                lines.pop()
            files[oid] = lines
        if line > len(files[oid]):
            return None
        return files[oid][line - 1].removesuffix(b"\r").decode("utf-8", "replace")

    return lookup
