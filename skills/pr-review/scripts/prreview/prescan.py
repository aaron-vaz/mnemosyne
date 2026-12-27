"""Mechanical regex rules over added lines. The hits are data for the passes."""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Iterable

MAX_HITS = 200
MAX_LINE = 2000
MAX_TEXT = 200


def glob_match(path: str, glob: str) -> bool:
    """A glob without a slash matches the file name; "**/" also matches at the root."""
    if "/" not in glob:
        return fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], glob)
    if fnmatch.fnmatchcase(path, glob):
        return True
    return glob.startswith("**/") and fnmatch.fnmatchcase(path, glob[3:])


def matches_any(path: str, globs: str | list[str]) -> bool:
    return any(glob_match(path, glob) for glob in ([globs] if isinstance(globs, str) else globs))


def scan(added: Iterable[tuple[str, int, str]], rules: list[dict]) -> tuple[list[dict], int]:
    """Returns (hits, hits left out because of the cap)."""
    compiled = [(rule, re.compile(rule["regex"])) for rule in rules]
    hits: list[dict] = []
    left_out = 0
    for path, line, text in added:
        for rule, pattern in compiled:
            if not matches_any(path, rule.get("glob", "*")) or not pattern.search(text[:MAX_LINE]):
                continue
            if len(hits) >= MAX_HITS:
                left_out += 1
                continue
            hits.append(
                {"path": path, "line": line, "rule": rule["rule"], "message": rule["message"], "text": text[:MAX_TEXT]}
            )
    return hits, left_out
