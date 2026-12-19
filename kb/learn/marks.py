"""Reads and applies the review marks the health pane writes (review-marks.json).

The marks file is untrusted input: a size cap, strict keys, fixed enums, no symlink. A mark stands in for the private
[y/N] answer only (decide.accept confirmed_by_mark): public targets, leak flags and needs_terminal items are refused,
and a mark whose hash no longer matches the proposal and its targets is stale and never applied.

decide.accept and decide.reject take review.review_lock themselves and the flock is not reentrant: the caller must
not hold the lock around apply_marks. holds_lock=True only means "do not wait for a busy lock".
"""
from __future__ import annotations

import json
import os
import re
import stat
import tempfile
import time

import curate
import decide
import review

MARKS_NAME = "review-marks.json"
STALE_NAME = "marks-stale.json"
MAX_BYTES = 64 * 1024
MAX_MARKS = 100
LOCK_WAIT_SECONDS = 5.0
LOCK_POLL_SECONDS = 0.1
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,7}-[1-9][0-9]{0,5}")
HASH_RE = re.compile(r"[0-9a-f]{64}")
DECISIONS = ("accept", "reject")
MARK_KEYS = frozenset(("id", "decision", "hash", "marked_at"))
REJECT_REASON = "marked in the pane"


class MarksError(Exception):
    """The marks file is not trusted: nothing is applied."""


def marks_path(environ=None):
    import schedule
    return schedule.marks_path(environ)


def _is_str(value):
    return isinstance(value, str)


def _check_mark(raw):
    if not isinstance(raw, dict) or set(raw) != MARK_KEYS:
        raise MarksError("a mark has the wrong keys")
    if not all(_is_str(raw[key]) for key in MARK_KEYS):
        raise MarksError("a mark field is not a string")
    if not ID_RE.fullmatch(raw["id"]):
        raise MarksError("a mark id is malformed")
    if raw["decision"] not in DECISIONS:
        raise MarksError("a mark decision is not accept or reject")
    if not HASH_RE.fullmatch(raw["hash"]):
        raise MarksError("a mark hash is malformed")
    if not decide.TIME_RE.fullmatch(raw["marked_at"]):
        raise MarksError("a mark time is malformed")
    return {key: raw[key] for key in ("id", "decision", "hash", "marked_at")}


def load_marks(path):
    """The marks of the file; [] when it does not exist. MarksError when it is not trusted."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return []
    except OSError:
        raise MarksError("the marks file is unreadable")
    if not stat.S_ISREG(info.st_mode):
        raise MarksError("the marks file is not a regular file")
    if info.st_size > MAX_BYTES:
        raise MarksError("the marks file is too large")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=review._pairs, parse_constant=review._no_constant)
    except (OSError, ValueError):
        raise MarksError("the marks file is not valid JSON")
    if len(raw) > MAX_BYTES:
        raise MarksError("the marks file is too large")
    if not isinstance(data, dict) or set(data) != {"version", "marks"}:
        raise MarksError("the marks file has the wrong keys")
    if type(data["version"]) is not int or data["version"] != 1:
        raise MarksError("the marks file version is not 1")
    if not isinstance(data["marks"], list) or len(data["marks"]) > MAX_MARKS:
        raise MarksError("the marks list is malformed or too long")
    marks = [_check_mark(item) for item in data["marks"]]
    if len(set(mark["id"] for mark in marks)) != len(marks):
        raise MarksError("a mark id appears twice")
    return marks


def _write_private(path, text):
    """Atomic write, mode 600, temp file in the same directory."""
    folder = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(prefix=".marks-", dir=folder)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.lexists(tmp):
            os.remove(tmp)
        raise


def _marks_text(marks):
    return json.dumps({"version": 1, "marks": marks})


def load_stale_ids(state):
    """The ids whose mark went stale, for the queue export. [] when the file is missing or not a clean list."""
    path = os.path.join(state, STALE_NAME)
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            return []
        with open(path, "rb") as fh:
            data = json.loads(fh.read().decode("utf-8"), object_pairs_hook=review._pairs,
                              parse_constant=review._no_constant)
    except (OSError, ValueError):
        return []
    if not isinstance(data, list) or len(data) > MAX_MARKS:
        return []
    if not all(_is_str(item) and ID_RE.fullmatch(item) for item in data) or len(set(data)) != len(data):
        return []
    return list(data)


def _save_stale_ids(state, ids):
    _write_private(os.path.join(state, STALE_NAME), json.dumps(sorted(ids)))


def _live_ids(state):
    ids = set(item.id for item in decide.scan_staged(state) if item.id is not None)
    ids.update(item.id for item in curate.scan_curation(state) if item.id is not None)
    return ids


def _read_bytes(path):
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size > decide.MAX_STAGED_BYTES:
        raise ValueError("not a plain small file")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as fh:
        return fh.read()


def current_hash(kb_root, source, item):
    import review_queue
    record = item.record
    shas = (review_queue.session_target_shas if source == "session" else review_queue.upkeep_target_shas)(kb_root, record)
    return review_queue.item_hash(_read_bytes(item.path), shas)


def before_rewrite():
    """Called after the marks were processed and before the file is read again: a test seam."""


def _sleep():
    time.sleep(LOCK_POLL_SECONDS)


def _retry_busy(call, wait):
    """Run call; a busy review lock is retried for up to LOCK_WAIT_SECONDS when wait, then ReviewBusy goes up."""
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    while True:
        try:
            return call()
        except review.ReviewBusy:
            if not wait or time.monotonic() >= deadline:
                raise
            _sleep()


def _apply_one(state, kb_root, mark, dry_run, wait):
    """'accepted', 'rejected', 'stale', 'refused' or 'gone' for one mark; stale is a hash mismatch."""
    try:
        source, item = decide.find_any(state, mark["id"])
    except decide.UsageError:
        return "gone"
    except (review.ReviewError, OSError):
        return "refused"
    if item.problem or item.record is None:
        return "refused"
    record = item.record
    try:
        if current_hash(kb_root, source, item) != mark["hash"]:
            return "stale"
    except (review.ReviewError, OSError, ValueError, KeyError):
        return "refused"
    if mark["decision"] == "reject":
        if dry_run:
            return "rejected"
        _retry_busy(lambda: decide.reject(state, mark["id"], REJECT_REASON), wait)
        return "rejected"
    if record["leak_flag"] or (source == "upkeep" and decide.needs_terminal(record)):
        return "refused"
    if dry_run:
        return "accepted"
    _retry_busy(lambda: decide.accept(state, kb_root, mark["id"], None, confirmed_by_mark=True), wait)
    return "accepted"


def apply_marks(state, kb_root, path, dry_run=False, log=None, holds_lock=False, rewrite_file=True):
    """Apply every mark in the file. Returns {accepted, rejected, stale, refused, stale_ids}.

    A failure of one mark counts it as refused and the others go on. A busy review lock is retried for a short
    time unless holds_lock, then review.ReviewBusy goes up after the marks done so far were removed from the file.
    The file is rewritten only when rewrite_file (the caller passes it true for the default learn state).
    """
    marks = load_marks(path)
    result = {"accepted": 0, "rejected": 0, "stale": 0, "refused": 0, "stale_ids": []}
    stale_ids = set(load_stale_ids(state))
    if not marks and not stale_ids:
        return result
    done = []
    busy = None
    try:
        for mark in marks:
            try:
                outcome = _apply_one(state, kb_root, mark, dry_run, not holds_lock)
            except review.ReviewBusy as exc:
                busy = exc
                break
            except (decide.UsageError, review.ReviewError, OSError, ValueError):
                outcome = "refused"
            done.append(mark)
            if outcome == "stale":
                result["stale"] += 1
                result["stale_ids"].append(mark["id"])
                stale_ids.add(mark["id"])
                continue
            stale_ids.discard(mark["id"])
            if outcome == "gone":
                result["stale"] += 1
            else:
                result[outcome] += 1
    finally:
        if not dry_run:
            _finish(state, path, done, stale_ids, rewrite_file)
    if log is not None and not dry_run and done:
        log("marks-applied", accepted=result["accepted"], rejected=result["rejected"], stale=result["stale"],
            refused=result["refused"])
    if busy is not None:
        raise busy
    return result


def _finish(state, path, done, stale_ids, rewrite_file):
    """Remove the processed marks from the file and prune marks-stale.json to the ids that still exist."""
    try:
        live = _live_ids(state)
        kept = sorted(stale_ids & live)
        if kept or os.path.lexists(os.path.join(state, STALE_NAME)):
            _save_stale_ids(state, kept)
    except (OSError, review.ReviewError):
        pass
    if not rewrite_file or not done:
        return
    before_rewrite()
    try:
        current = load_marks(path)
    except MarksError:
        return
    removed = set((mark["id"], mark["hash"]) for mark in done)
    remaining = [mark for mark in current if (mark["id"], mark["hash"]) not in removed]
    if len(remaining) == len(current):
        return
    try:
        _write_private(path, _marks_text(remaining))
    except OSError:
        pass
