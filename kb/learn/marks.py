"""Reads and applies the review marks the health pane and report page write (review-marks.json).

A mark is a tag. The file is {version: 1, marks: [...], done_at?}: the optional done_at (YYYY-MM-DDTHH:MM:SSZ) is the
"Done reviewing" signal. Marks are applied only when done_at is set; without it apply_marks applies nothing, leaves
the file alone and reports waiting. After the marks are processed the file loses them and done_at (only when every mark
was processed and done_at is still the value read at the start: a newer Done is kept).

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
import review_queue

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
WRITER_WAIT_SECONDS = 0.5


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
    return load_file(path)[0]


def load_file(path):
    """(marks, done_at) of the file; ([], None) when it does not exist. MarksError when it is not trusted."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return [], None
    except OSError:
        raise MarksError("the marks file is unreadable")
    if not stat.S_ISREG(info.st_mode):
        raise MarksError("the marks file is not a regular file")
    if info.st_size > MAX_BYTES:
        raise MarksError("the marks file is too large")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise MarksError("the marks file is too large")
        if not raw.strip():
            return [], None
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=review._pairs, parse_constant=review._no_constant)
    except (OSError, ValueError):
        raise MarksError("the marks file is not valid JSON")
    if not isinstance(data, dict) or not {"version", "marks"} <= set(data) <= {"version", "marks", "done_at"}:
        raise MarksError("the marks file has the wrong keys")
    if type(data["version"]) is not int or data["version"] != 1:
        raise MarksError("the marks file version is not 1")
    if not isinstance(data["marks"], list) or len(data["marks"]) > MAX_MARKS:
        raise MarksError("the marks list is malformed or too long")
    marks = [_check_mark(item) for item in data["marks"]]
    if len(set(mark["id"] for mark in marks)) != len(marks):
        raise MarksError("a mark id appears twice")
    done_at = data.get("done_at")
    if "done_at" in data and not (_is_str(done_at) and decide.TIME_RE.fullmatch(done_at)):
        raise MarksError("the done time is malformed")
    return marks, done_at


class _Changed(Exception):
    """The file changed between the read and the replace."""


_ANY = object()


def _stat_key(path):
    """(mtime_ns, size, inode) of the file, None when it does not exist."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    return (info.st_mtime_ns, info.st_size, info.st_ino)


def _write_private(path, text, expect=_ANY):
    """Atomic write, mode 600, temp file in the same directory.

    With expect (a _stat_key value) the file is stat-ed again right before the replace: _Changed when it differs.
    """
    folder = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(prefix=".marks-", dir=folder)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        if expect is not _ANY:
            before_replace()
            if _stat_key(path) != expect:
                raise _Changed()
        os.replace(tmp, path)
    except BaseException:
        if os.path.lexists(tmp):
            os.remove(tmp)
        raise


def quarantine(path):
    """Move a marks file that cannot be trusted to <path>.bad-<UTC stamp>, mode 600, so the pane can write again.

    Returns the new path. None when the path is a symlink or not a regular file: it is left alone (never followed).
    """
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode):
            return None
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
            return None
        os.fchmod(fd, 0o600)
    except OSError:
        return None
    finally:
        os.close(fd)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    for number in range(100):
        dest = "%s.bad-%s%s" % (path, stamp, "" if number == 0 else "-%d" % number)
        if os.path.lexists(dest):
            continue
        try:
            os.rename(path, dest)
        except OSError:
            return None
        return dest
    return None


def _marks_text(marks, done_at=None):
    data = {"version": 1, "marks": marks}
    if done_at is not None:
        data["done_at"] = done_at
    return json.dumps(data)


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
    record = item.record
    shas = (review_queue.session_target_shas if source == "session" else review_queue.upkeep_target_shas)(kb_root, record)
    return review_queue.item_hash(_read_bytes(item.path), shas)


def before_rewrite():
    """Called after the marks were processed and before the file is read again: a test seam."""


def before_replace():
    """Called after the new file is written and before it is checked and moved in place: a test seam."""


def _sleep():
    time.sleep(LOCK_POLL_SECONDS)


def _wait_for_writer():
    time.sleep(WRITER_WAIT_SECONDS)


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


def _needs_terminal(source, record):
    """The queue's needs_terminal rule: an upkeep proposal with a public target, a session one for the public store."""
    if source == "upkeep":
        return decide.needs_terminal(record)
    store = record["existing_store"] if record["kind"] == "update" else record["suggested_store"]
    return store == "public"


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
    if record["leak_flag"] or _needs_terminal(source, record):
        return "refused"
    if source == "session":
        judgments, _problem = decide.read_judgments(state, True)
        judged = decide.judgment_of(judgments, item, decide.ambiguous_ids(decide.scan_staged(state)))
        if judged is not None and judged["leak"]:
            return "refused"
        if review_queue.session_truncated(kb_root, item, judged):
            return "refused"
    elif review_queue.upkeep_truncated(kb_root, item):
        return "refused"
    if dry_run:
        return "accepted"
    try:
        _retry_busy(lambda: decide.accept(state, kb_root, mark["id"], None, confirmed_by_mark=True,
                                          mark_hash=mark["hash"]), wait)
    except decide.StaleMark:
        return "stale"
    return "accepted"


def apply_marks(state, kb_root, path, dry_run=False, log=None, holds_lock=False, rewrite_file=True):
    """Apply every mark in the file once done_at is set.

    Returns {accepted, rejected, stale, refused, stale_ids, quarantined, waiting}. waiting is true when the file holds
    marks but no done_at: nothing is applied, dropped or rewritten. A done_at with no marks is just cleared.

    A failure of one mark counts it as refused and the others go on. A busy review lock is retried for a short
    time unless holds_lock, then review.ReviewBusy goes up after the marks done so far were removed from the file.
    The file is rewritten only when rewrite_file (the caller passes it true for the default learn state). In that case
    a file that is not trusted is moved aside (quarantine; its new path is result["quarantined"]) and nothing is applied.
    A symlink or other non-regular file is left alone and MarksError goes up.
    """
    result = {"accepted": 0, "rejected": 0, "stale": 0, "refused": 0, "stale_ids": [], "quarantined": None,
              "waiting": False}
    try:
        try:
            marks, done_at = load_file(path)
        except MarksError:
            if dry_run or not rewrite_file:
                raise
            _wait_for_writer()
            marks, done_at = load_file(path)
    except MarksError:
        moved = None if dry_run or not rewrite_file else quarantine(path)
        if moved is None:
            raise
        result["quarantined"] = moved
        if log is not None:
            log("marks-quarantined", file=os.path.basename(moved))
        return result
    if marks and done_at is None:
        result["waiting"] = True
        return result
    stale_ids = set(load_stale_ids(state))
    if not marks and not stale_ids and done_at is None:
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
            except (decide.UsageError, review.ReviewError, decide.EditError, OSError, ValueError):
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
            _finish(state, path, done, stale_ids, rewrite_file, log, done_at)
    if log is not None and not dry_run and done:
        log("marks-applied", accepted=result["accepted"], rejected=result["rejected"], stale=result["stale"],
            refused=result["refused"])
    if busy is not None:
        raise busy
    return result


def _finish(state, path, done, stale_ids, rewrite_file, log=None, read_done_at=None):
    """Remove the processed marks from the file and prune marks-stale.json to the ids that still exist.

    read_done_at is the done_at read at the start. The file's done_at is cleared only when, after the processed marks
    are removed, no mark is left in the file and done_at still equals read_done_at: a mark added during the run, or one
    not processed (busy lock, an exception), keeps done_at so the next run applies it, and a newer Done is kept.

    The file is stat-ed again right before the replace. If the pane wrote in between, the file is read and merged again
    once; if it changes a second time it is left as it is and marks-busy is logged (the done marks go next time).
    """
    try:
        live = _live_ids(state)
        kept = sorted(stale_ids & live)
        if kept or os.path.lexists(os.path.join(state, STALE_NAME)):
            _save_stale_ids(state, kept)
    except (OSError, review.ReviewError):
        pass
    if not rewrite_file or not (done or read_done_at is not None):
        return
    before_rewrite()
    removed = set((mark["id"], mark["hash"]) for mark in done)
    for _attempt in range(2):
        key = _stat_key(path)
        try:
            current, current_done = load_file(path)
        except (MarksError, OSError):
            return
        remaining = [mark for mark in current if (mark["id"], mark["hash"]) not in removed]
        clear = read_done_at is not None and current_done == read_done_at and not remaining
        kept_done = None if clear else current_done
        if len(remaining) == len(current) and kept_done == current_done:
            return
        try:
            _write_private(path, _marks_text(remaining, kept_done), expect=key)
            return
        except _Changed:
            continue
        except OSError:
            return
    if log is not None:
        log("marks-busy")
