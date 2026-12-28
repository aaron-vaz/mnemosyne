"""Repo docs from the base commit, stored under neutral names so that no CLI auto-loads them."""

from __future__ import annotations

import json
import posixpath
import re
from pathlib import Path

from prreview import gitsnap

INSTRUCTION_NAMES = ("AGENTS.md", "CLAUDE.md")
ROOT_DOCS = ("REVIEW.md", "CONTRIBUTING.md")
REGULAR_MODES = ("100644", "100755")
LINK = re.compile(r"\]\(\s*<?([^()<>\s]+)>?(?:\s+\"[^\"]*\")?\s*\)|^\s*\[[^\]]+\]:\s*<?([^<>\s]+)>?", re.MULTILINE)


def resolve_link(doc: str, target: str) -> str | None:
    """The repo path a markdown link points at; None for URLs and escapes."""
    target = target.split("#", 1)[0].split("?", 1)[0]
    if not target or re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", target) or not target.lower().endswith(".md"):
        return None
    base = "" if target.startswith("/") else posixpath.dirname(doc)
    path = posixpath.normpath(posixpath.join(base, target.lstrip("/")))
    if path == ".." or path.startswith("../"):
        return None
    return path


def _candidates(changed_paths: list[str]) -> list[tuple[str, str]]:
    folders = {""}
    for path in changed_paths:
        parts = path.split("/")[:-1]
        folders.update("/".join(parts[: depth + 1]) for depth in range(len(parts)))
    found = []
    for folder in sorted(folders, key=lambda name: (name.count("/") if name else -1, name)):
        for name in INSTRUCTION_NAMES:
            found.append((posixpath.join(folder, name), f"instructions for {folder or 'the repository root'}"))
    found += [(name, "review guidance") for name in ROOT_DOCS]
    return found


def collect(
    shadow: gitsnap.Shadow, base_tree: str, changed_paths: list[str], out_dir: Path, limits: dict
) -> tuple[list[dict], list[str]]:
    """Writes NNN.txt and index.json; returns (index rows, warnings)."""
    tree = gitsnap.list_tree(shadow, base_tree)
    rows: list[dict] = []
    warnings: list[str] = []
    seen: set[str] = set()
    total = 0
    queue = [(path, reason, True) for path, reason in _candidates(changed_paths)]
    with gitsnap.Blobs(shadow) as blobs:
        while queue:
            path, reason, follow = queue.pop(0)
            entry = tree.get(path.encode("utf-8", "surrogateescape"))
            if path in seen or entry is None:
                continue
            seen.add(path)
            mode, oid = entry
            if mode not in REGULAR_MODES:
                warnings.append(f"base doc not read, not a regular file: {path}")
                continue
            if len(rows) >= limits["max_base_docs"]:
                warnings.append(f"base doc not read, over the count limit: {path}")
                continue
            data = blobs.read(oid, limits["max_base_doc_bytes"])
            if data is None or total + len(data) > limits["max_base_docs_total_bytes"]:
                warnings.append(f"base doc not read, over the size limit: {path}")
                continue
            total += len(data)
            name = f"{len(rows) + 1:03d}.txt"
            (out_dir / name).write_bytes(data)
            rows.append({"path": path, "file": name, "reason": reason})
            if not follow:
                continue
            for match in LINK.finditer(data.decode("utf-8", "replace")):
                linked = resolve_link(path, match.group(1) or match.group(2))
                if linked:
                    queue.append((linked, f"linked from {path}", False))
    (out_dir / "index.json").write_text(json.dumps(rows, indent=2) + "\n")
    return rows, warnings
