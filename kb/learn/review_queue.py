"""The review queue export: review-queue.json in the monitor dir, read by the health report and the health mod.

It lists the waiting session proposals and upkeep proposals with their full text, so a person can decide in the
pane. The file holds entry text and transcript quotes, never a command. Written best effort: a failure here never
changes what a command does. Only the default learn state dir is exported.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time

_HERE = os.path.dirname(os.path.realpath(__file__))
_KB = os.path.dirname(_HERE)
for _path in (_HERE, _KB):
    if _path not in sys.path:
        sys.path.append(_path)

import curate  # noqa: E402
import decide  # noqa: E402
import kb_events  # noqa: E402
import review  # noqa: E402
import schedule  # noqa: E402
import signals  # noqa: E402
from health import health  # noqa: E402

QUEUE_NAME = "review-queue.json"
STALE_NAME = "marks-stale.json"
VERSION = 1
MAX_BYTES = 512 * 1024
MAX_ITEM_BYTES = 8 * 1024
MAX_ITEMS = 100
MAX_DIFF_LINES = 200
MAX_DIFF_LINE = 160
MAX_QUOTES = 5
MAX_QUOTE = 200
MAX_TITLE = 120
MAX_NOTE = 200
MAX_REASON_TEXT = 300
MAX_FIELD_TEXT = 2000
FIELD_PROBE = MAX_FIELD_TEXT + 1
MAX_FIELDS = 20
MAX_NUMBERS = 16
MAX_STALE_IDS = 1000
MISSING_SHA = "0" * 64
ID_LIMIT = 40

JUDGE_REASON_TEXT = {
    "ok": "The judge found the proposal sound.",
    "duplicate_of": "The judge found an existing entry that already says this.",
    "one_off": "The judge found a one-time fix, not a lasting rule.",
    "snapshot": "The judge found a snapshot of current state, not a rule.",
    "unsupported_by_evidence": "The judge found that the quotes do not support the proposal.",
    "too_broad": "The judge found the proposal too broad to act on.",
    "conflicts_with": "The judge found a conflict with an existing entry.",
}


def item_hash(record_bytes, target_shas):
    """sha256 hex over the staged record bytes, then the target file hashes joined by newlines."""
    return hashlib.sha256(record_bytes + b"\n".join(sha.encode("ascii") for sha in target_shas)).hexdigest()


def _line(value, cap):
    return decide.tidy(value)[:cap]


def _text(value, cap=MAX_FIELD_TEXT):
    """Multi-line text: each line cleaned on its own (newlines carry meaning in entry text)."""
    lines = [decide.tidy(part) for part in str(value).splitlines()]
    return "\n".join(lines)[:cap]


def _read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read(decide.MAX_STAGED_BYTES + 1)


def _sha_of(path):
    try:
        return curate.file_sha256(path)
    except OSError:
        return MISSING_SHA


def upkeep_target_shas(kb_root, record):
    """The current sha256 of each target file (a prune's salvage targets too) in record order; a missing or unreadable file is 64 zeros."""
    shas = []
    for target in decide.all_targets(record):
        try:
            shas.append(_sha_of(decide.target_path(kb_root, target)))
        except Exception:
            shas.append(MISSING_SHA)
    return shas


def session_target_shas(kb_root, record):
    """[] for a new proposal; the sha256 of the existing entry file for an update (missing: [])."""
    if record["kind"] != "update":
        return []
    try:
        path, _store = decide.find_existing(kb_root, record["existing_slug"])
        return [curate.file_sha256(path)]
    except Exception:
        return []


def _stale_ids(state):
    try:
        with open(os.path.join(state, STALE_NAME), "rb") as fh:
            data = json.loads(fh.read(64 * 1024).decode("utf-8"))
    except (OSError, ValueError):
        return frozenset()
    if not isinstance(data, list) or len(data) > MAX_STALE_IDS or not all(isinstance(i, str) for i in data):
        return frozenset()
    return frozenset(data)


def _session_items(state, kb_root, stale):
    staged = decide.scan_staged(state)
    judgments, _problem = decide.read_judgments(state, True)
    ambiguous = decide.ambiguous_ids(staged)
    items, filtered, invalid = [], 0, 0
    for entry in staged:
        if entry.problem is not None:
            invalid += 1
            continue
        rec = decide.judgment_of(judgments, entry, ambiguous)
        verdict = decide.verdict_of(rec)
        if verdict == "drop":
            filtered += 1
            continue
        items.append(_session_item(kb_root, entry, rec, verdict, stale))
    return items, filtered, invalid


def _session_item(kb_root, entry, rec, verdict, stale):
    record = entry.record
    update = record["kind"] == "update"
    slug = record["existing_slug"] if update else record["slug"]
    store = record["existing_store"] if update else record["suggested_store"]
    fields = []
    if not update:
        fields.append(_field("title", "", record["title"]))
        fields.append(_field("description", "", record["description"]))
    fields.append(_field("why", "", record["why"]))
    fields.append(_field("how_to_apply", "", record["how_to_apply"]))
    flags = []
    if record["leak_flag"]:
        flags.append("leak")
    if rec is not None and rec["leak"]:
        flags.append("judge_leak")
    if record["dup_suspect"]:
        flags.append("dup_suspect")
    if store == "public":
        flags.append("needs_terminal")
    if entry.id in stale:
        flags.append("mark_stale")
    reason = rec["reason"] if rec is not None else ""
    evidence = []
    for quote in record["evidence"][:MAX_QUOTES]:
        turn = quote["turn"]
        if isinstance(turn, bool) or not isinstance(turn, int):
            continue
        evidence.append({"turn": turn, "quote": _line(quote["quote"], MAX_QUOTE)})
    try:
        record_bytes = _read_bytes(entry.path)
    except OSError:
        record_bytes = b""
    return {
        "id": entry.id, "source": "session", "kind": record["kind"], "store": store,
        "targets": [{"slug": _line(slug, 80), "private": store == "private"}],
        "title": _line(record["title"], MAX_TITLE),
        "reason": _line(reason, ID_LIMIT), "reason_text": JUDGE_REASON_TEXT.get(reason, ""),
        "numbers": {"evidence": len(record["evidence"])},
        "verdict": verdict, "flags": flags,
        "note": _line(rec["note"], MAX_NOTE) if rec is not None else "",
        "change": {"fields": fields, "diff": [], "diff_truncated": False},
        "evidence": evidence,
        "hash": item_hash(record_bytes, session_target_shas(kb_root, record)),
    }


def _field(name, before, after, cap=MAX_FIELD_TEXT):
    return {"name": name, "before": _text(before, cap), "after": _text(after, cap)}


class _Vocabulary(object):
    """Live entries of the KB, loaded on first use: tags per store and the current description or tags of a target."""

    def __init__(self, kb_root):
        self.kb_root = kb_root
        self._entries = None

    def entries(self):
        if self._entries is None:
            try:
                self._entries = curate.load_entries(self.kb_root)
            except Exception:
                self._entries = []
        return self._entries

    def entry(self, slug, store):
        for item in self.entries():
            if item["slug"] == slug and item["store"] == store:
                return item
        return None

    def tags(self, store):
        found = set()
        for item in self.entries():
            if item["store"] == store:
                found.update(item["tags"])
        return found


def _upkeep_items(state, kb_root, stale):
    vocabulary = _Vocabulary(kb_root)
    items, invalid = [], 0
    for curated in curate.scan_curation(state):
        if curated.record is None:
            invalid += 1
            continue
        items.append(_upkeep_item(kb_root, curated, vocabulary, stale))
    return items, invalid


def _upkeep_fields(record, vocabulary):
    """(fields, new_tag) for the kinds that show before and after values."""
    kind, change = record["kind"], record["change"]
    target = record["targets"][0] if record["targets"] else None
    current = vocabulary.entry(target["slug"], target["store"]) if target else None
    if kind in ("shorten", "rewrite", "merge"):
        return [_field("description", current["description"] if current else "", change["description"], FIELD_PROBE)], False
    if kind == "retag":
        before = list(current["tags"]) if current else []
        after = [tag for tag in before if tag not in change["tags_remove"]]
        after += [tag for tag in change["tags_add"] if tag not in after]
        vocab = vocabulary.tags(target["store"])
        return [_field("tags", ", ".join(before), ", ".join(after), FIELD_PROBE)], any(t not in vocab for t in change["tags_add"])
    if kind == "gap":
        return [_field("query", "", change["query"], FIELD_PROBE)], False
    return [], False


def _upkeep_diff(kb_root, record):
    """(diff lines, changed). A preview that cannot be built gives no diff and counts as changed."""
    if record["kind"] in ("shorten", "retag", "gap"):
        try:
            return [], bool(decide.changed_targets(kb_root, record))
        except Exception:
            return [], True
    try:
        steps = decide.upkeep_preview(kb_root, record)
    except Exception:
        return [], True
    lines = []
    for step in steps:
        lines.extend(step["diff"])
    return lines, any(step["changed"] for step in steps)


def _upkeep_item(kb_root, curated, vocabulary, stale):
    record = curated.record
    fields, new_tag = _upkeep_fields(record, vocabulary)
    diff, changed = _upkeep_diff(kb_root, record)
    truncated = len(diff) > MAX_DIFF_LINES or any(len(line) > MAX_DIFF_LINE for line in diff)
    truncated = truncated or len(fields) > MAX_FIELDS or any(
        len(field[side]) > MAX_FIELD_TEXT for field in fields for side in ("before", "after"))
    for field in fields:
        field["before"], field["after"] = field["before"][:MAX_FIELD_TEXT], field["after"][:MAX_FIELD_TEXT]
    diff = [_line(line, MAX_DIFF_LINE) for line in diff[:MAX_DIFF_LINES]]
    flags = []
    if record["leak_flag"]:
        flags.append("leak")
    if decide.needs_terminal(record):
        flags.append("needs_terminal")
    if changed:
        flags.append("entry_changed")
    if new_tag:
        flags.append("new_tag")
    if curated.id in stale:
        flags.append("mark_stale")
    stores = set(item["store"] for item in decide.all_targets(record))
    title = ", ".join(t["slug"] for t in record["targets"]) or record["change"].get("query", "")
    try:
        record_bytes = _read_bytes(curated.path)
    except OSError:
        record_bytes = b""
    numbers = {}
    for key, value in record["signals"].items():
        if isinstance(value, (int, float)) and not isinstance(value, bool) and len(numbers) < MAX_NUMBERS:
            numbers[key] = value
    return {
        "id": curated.id, "source": "monitor", "kind": record["kind"],
        "store": "public" if "public" in stores else "private",
        "targets": [{"slug": _line(t["slug"], 80), "private": t["store"] == "private"} for t in record["targets"][:4]],
        "title": _line(title, MAX_TITLE),
        "reason": record["reason"], "reason_text": decide.REASON_TEXT.get(record["reason"], ""),
        "numbers": numbers, "verdict": None, "flags": flags, "note": _line(record["note"], MAX_NOTE),
        "change": {"fields": fields[:MAX_FIELDS], "diff": diff, "diff_truncated": truncated},
        "evidence": [],
        "hash": item_hash(record_bytes, upkeep_target_shas(kb_root, record)),
    }


def _flag_truncated(item):
    """A cut diff or field text hides part of the change: the person must read it in full at a terminal."""
    if item["change"]["diff_truncated"] and "needs_terminal" not in item["flags"]:
        item["flags"].append("needs_terminal")


def upkeep_truncated(kb_root, curated):
    """True when the queue item of this staged upkeep proposal shows only part of the change (it then carries
    needs_terminal). The mark applier recomputes it from the staged record."""
    item = _upkeep_item(kb_root, curated, _Vocabulary(kb_root), frozenset())
    _shrink_item(item)
    _flag_truncated(item)
    return item["change"]["diff_truncated"]


def session_truncated(kb_root, entry, rec):
    """True when the queue item of this staged session record shows only part of the change, or does not fit at all
    (it then carries needs_terminal or is not listed). The mark applier recomputes it from the staged record."""
    item = _session_item(kb_root, entry, rec, decide.verdict_of(rec), frozenset())
    fitted = _shrink_item(item)
    _flag_truncated(item)
    return not fitted or item["change"]["diff_truncated"]


def _coverage(now, environ):
    """(coverage_days or None, date coverage reaches the usage gate or None) from the events log."""
    try:
        rows, _skipped = kb_events.read_events(environ=environ)
        timed = kb_events.timed_rows(rows, now)
    except Exception:
        return None, None
    if not timed:
        return None, None
    earliest = kb_events.day_of(min(epoch for epoch, _row in timed))
    ready = time.strftime("%Y-%m-%d", time.gmtime((earliest + signals.USAGE_MIN_COVERAGE_DAYS) * 86400))
    return kb_events.coverage_days(rows, now), ready


def _dump(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))


def _size(value):
    return len(_dump(value).encode("ascii"))


def _fit_diff(item):
    """Keeps the most leading diff lines that fit MAX_ITEM_BYTES. False when even no diff lines fit."""
    change = item["change"]
    diff = change["diff"]
    low, high = 0, len(diff)
    while low < high:
        mid = (low + high + 1) // 2
        change["diff"] = diff[:mid]
        if _size(item) <= MAX_ITEM_BYTES:
            low = mid
        else:
            high = mid - 1
    change["diff"] = diff[:low]
    if low < len(diff):
        change["diff_truncated"] = True
    return _size(item) <= MAX_ITEM_BYTES


def _shrink_item(item):
    """Fits one item under MAX_ITEM_BYTES: keep leading diff lines, then drop the quotes, then cut the field text.
    False = too big."""
    if _size(item) <= MAX_ITEM_BYTES:
        return True
    if _fit_diff(item):
        return True
    item["evidence"] = []
    if _fit_diff(item):
        return True
    for field in item["change"]["fields"]:
        field["before"], field["after"] = field["before"][:500], field["after"][:500]
    item["change"]["diff_truncated"] = True
    return _fit_diff(item)


def _fit(queue):
    """Applies the caps in order: per-item size, item count, then the file size (diffs, quotes, items)."""
    items = queue["items"]
    kept = []
    for item in items:
        fitted = _shrink_item(item)
        _flag_truncated(item)
        if fitted:
            kept.append(item)
        else:
            queue["truncated"] = True
    if len(kept) > MAX_ITEMS:
        kept = kept[:MAX_ITEMS]
        queue["truncated"] = True
    queue["items"] = kept
    for key in ("diff", "evidence"):
        for item in reversed(kept):
            if _size(queue) <= MAX_BYTES:
                return queue
            if key == "diff" and item["change"]["diff"]:
                item["change"]["diff"] = []
                item["change"]["diff_truncated"] = True
                _flag_truncated(item)
                queue["truncated"] = True
            elif key == "evidence" and item["evidence"]:
                item["evidence"] = []
                queue["truncated"] = True
    while kept and _size(queue) > MAX_BYTES:
        kept.pop()
        queue["truncated"] = True
    return queue


def build(state, kb_root, now=None, environ=None):
    """The queue dict, shape v1 plus coverage_days, upkeep_ready_on and marks_watcher. Raises on an unreadable store."""
    now = int(time.time()) if now is None else int(now)
    stale = _stale_ids(state)
    sessions, filtered, invalid_sessions = _session_items(state, kb_root, stale)
    upkeep, invalid_upkeep = _upkeep_items(state, kb_root, stale)
    coverage, ready = _coverage(now, environ)
    try:
        watcher = bool(schedule.marks_watcher_installed(environ))
    except Exception:
        watcher = False
    items = sessions + upkeep
    queue = {
        "version": VERSION, "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
        "waiting": len(items), "filtered": filtered, "invalid": invalid_sessions + invalid_upkeep,
        "truncated": False, "coverage_days": coverage, "upkeep_ready_on": ready, "marks_watcher": watcher,
        "items": items,
    }
    return _fit(queue)


def export(state, kb_root, environ=None):
    """Writes the queue file. True when written. Never raises: a failure only means no fresh file."""
    try:
        text = _dump(build(state, kb_root, environ=environ)) + "\n"
        return health.write_private_file(QUEUE_NAME, text, environ) is not None
    except Exception:
        return False


def export_if_default(state, default_state, kb_root=None, environ=None):
    """export, but only when state is the default learn state dir (a test or a one-off state dir exports nothing)."""
    try:
        if os.path.realpath(state) != os.path.realpath(default_state):
            return False
        return export(state, kb_root or review.kb_root(), environ)
    except Exception:
        return False
