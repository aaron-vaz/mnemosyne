"""The upkeep write engine: turns a staged monitor proposal into exact new file bytes and applies them.

Pure parts: render, probe, plan (reads files, writes nothing), unified_diff, preview. Writing part: apply.
Only decide.py imports this module. It never deletes a file, never renames a slug and never touches a file
that the proposal does not name.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import secrets
import stat
import sys
import tempfile
import time

KB_DIR = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

STORE_DIRS = {"public": "entries", "private": "private"}
ARCHIVE_DIR = "archive"
TAG_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
MAX_TAGS = 8
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
SHA_RE = re.compile(r"[0-9a-f]{64}")
DESCRIPTION_LINE_RE = re.compile(r"description:(?:[ \t]+(.*))?")
TAGS_LINE_RE = re.compile(r"tags:(?:[ \t]+(.*))?")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
PLAIN_UNSAFE_START = "\"'[{!&*|>%@`#?:,-"
JOURNAL_VERSION = 1
SALVAGE_HEAD = "\n## Addition (kb-learn upkeep, from %s, %s)\n\n"
ACTIONS = ("append", "edit", "archive")


class EditError(Exception):
    """The edit cannot be made safely. The message holds no file text."""


class StaleEntry(EditError):
    """A target file is not the bytes the proposal was staged against."""


def _kbentry():
    if KB_DIR not in sys.path:
        sys.path.append(KB_DIR)
    import kbentry
    return kbentry


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------- parsing

def _parse_text(text):
    """The entry parsed by the KB's own parser, from text. Raises EditError when it does not parse."""
    kbentry = _kbentry()
    try:
        with tempfile.TemporaryDirectory(prefix="kb-learn-edit-") as tmp:
            probe_path = os.path.join(tmp, "entry.md")
            with open(probe_path, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
            return kbentry.parse_entry(probe_path)
    except (kbentry.EntryError, OSError):
        raise EditError("the entry text does not parse as a KB entry")


def _decode(data):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise EditError("the entry is not UTF-8")
    if "\r" in text:
        raise EditError("the entry has CR line endings")
    return text


def _split_frontmatter(text):
    """Returns (lines, closing fence index). The opening fence must be the first non-blank line."""
    lines = text.split("\n")
    start = 0
    while start < len(lines) and not lines[start].strip():
        start += 1
    if start >= len(lines) or lines[start].lstrip("\ufeff").rstrip() != "---":
        raise EditError("the entry has no frontmatter")
    for index in range(start + 1, len(lines)):
        if lines[index].rstrip() == "---":
            return lines, start, index
    raise EditError("the frontmatter is not closed")


def _find_line(lines, start, end, pattern, label):
    for index in range(start + 1, end):
        if pattern.fullmatch(lines[index].rstrip()):
            return index
    raise EditError("the entry has no %s line" % label)


def _plain_ok(text):
    plain_ok = (text == text.strip() and text[0] not in PLAIN_UNSAFE_START and ": " not in text
                and " #" not in text and not text.endswith(":"))
    return plain_ok


def format_description(text, quoted):
    """One `description:` line value. Keeps the file's plain or double-quoted style when the text allows it."""
    if not isinstance(text, str) or not text.strip() or CONTROL_RE.search(text) or text != text.strip():
        raise EditError("the description is empty or has control characters")
    plain = _plain_ok(text)
    options = []
    if quoted:
        options.append(('"', '"'))
    if plain:
        options.append(("", ""))
    options.append(('"', '"'))
    options.append(("'", "'"))
    for opening, closing in options:
        if opening and opening in text:
            continue
        return opening + text + closing
    raise EditError("the description cannot be written as one line")


def _is_quoted(line):
    match = DESCRIPTION_LINE_RE.fullmatch(line.rstrip())
    value = (match.group(1) or "").strip() if match else ""
    return len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'"


def _format_tags(tags):
    for tag in tags:
        if not TAG_RE.fullmatch(tag):
            raise EditError("a tag cannot be written safely")
    return "[" + ", ".join(tags) + "]"


# ---------------------------------------------------------------- render

def _roles(record):
    """[(action, target)] in apply order: salvage appends, the edit, then the archive moves."""
    kind = record["kind"]
    targets = record["targets"]
    if kind in ("shorten", "retag", "rewrite"):
        return [("edit", targets[0])]
    if kind == "merge":
        return [("edit", targets[0]), ("archive", targets[1])]
    if kind == "prune":
        return [("append", item) for item in record["change"]["salvage"]] + [("archive", targets[0])]
    return []


def _role_of(record, target):
    key = (target["slug"], target["store"])
    seen = [(action, item) for action, item in _roles(record) if (item["slug"], item["store"]) == key]
    if len(seen) != 1:
        raise EditError("the target is not part of this proposal")
    return seen[0][0]


def _edit_description(text, description):
    lines, start, end = _split_frontmatter(text)
    index = _find_line(lines, start, end, DESCRIPTION_LINE_RE, "description")
    value = format_description(description, _is_quoted(lines[index]))
    lines[index] = "description: " + value
    return lines, start, end


def _retag(text, change):
    lines, start, end = _split_frontmatter(text)
    index = _find_line(lines, start, end, TAGS_LINE_RE, "tags")
    current = _parse_text(text).tags
    kept = [tag for tag in current if tag not in change["tags_remove"]]
    result = kept + [tag for tag in change["tags_add"] if tag not in kept]
    if len(result) > MAX_TAGS:
        raise EditError("the entry would have more than %d tags" % MAX_TAGS)
    lines[index] = "tags: " + _format_tags(result)
    return "\n".join(lines)


def _new_body(lines, end, body):
    if not isinstance(body, str) or not body.strip():
        raise EditError("the body is empty")
    return "\n".join(lines[:end + 1]) + "\n\n" + body.strip("\n") + "\n"


def salvage_text(record, target, date):
    if not isinstance(date, str) or not DATE_RE.fullmatch(date):
        raise EditError("a date is needed for an addition")
    pruned = record["targets"][0]["slug"]
    return SALVAGE_HEAD % (pruned, date) + target["addition"].strip("\n") + "\n"


def render(record, target, current_bytes, date=None):
    """The new bytes of one target, or None when the target is archived. `date` (YYYY-MM-DD) is needed for a salvage."""
    role = _role_of(record, target)
    if role == "archive":
        return None
    text = _decode(current_bytes)
    kind = record["kind"]
    change = record["change"]
    if role == "append":
        addition = salvage_text(record, target, date).encode("utf-8")
        separator = b"" if current_bytes.endswith(b"\n") or not current_bytes else b"\n"
        return current_bytes + separator + addition
    if kind == "shorten":
        lines, start, end = _edit_description(text, change["description"])
        new_text = "\n".join(lines)
    elif kind == "retag":
        new_text = _retag(text, change)
    else:
        lines, start, end = _edit_description(text, change["description"])
        new_text = _new_body(lines, end, change["body"])
    new_bytes = new_text.encode("utf-8")
    if new_bytes == current_bytes:
        raise EditError("the change leaves the entry as it is")
    return new_bytes


# ---------------------------------------------------------------- probe

def _expected_tags(record, role, old):
    if role == "edit" and record["kind"] == "retag":
        change = record["change"]
        kept = [tag for tag in old.tags if tag not in change["tags_remove"]]
        return kept + [tag for tag in change["tags_add"] if tag not in kept]
    return list(old.tags)


def probe(old_bytes, new_bytes, record, target):
    """Parse both versions with the KB parser: identity fields unchanged, description, tags and body as proposed."""
    role = _role_of(record, target)
    if role == "archive":
        if new_bytes is not None:
            raise EditError("an archived entry has no new bytes")
        return
    if new_bytes is None:
        raise EditError("no new bytes")
    old = _parse_text(_decode(old_bytes))
    new = _parse_text(_decode(new_bytes))
    for field in ("name", "type", "status", "critical", "project", "date"):
        if getattr(new, field) != getattr(old, field):
            raise EditError("the edit changes " + field)
    if old.slug != new.slug or set(new.meta) != set(old.meta):
        raise EditError("the edit changes the frontmatter keys")
    kind = record["kind"]
    description = record["change"]["description"] if role == "edit" and kind in ("shorten", "rewrite", "merge") else old.description
    if new.description != description:
        raise EditError("the description does not parse as proposed")
    if new.tags != _expected_tags(record, role, old):
        raise EditError("the tags do not parse as proposed")
    for key in set(old.meta):
        if key not in ("description", "tags") and new.meta[key] != old.meta[key]:
            raise EditError("the edit changes " + key)
    if role == "append":
        if not new_bytes.startswith(old_bytes) or not new.body.startswith(old.body):
            raise EditError("the addition would change existing text")
        return
    if kind in ("rewrite", "merge"):
        if new.body.strip() != record["change"]["body"].strip():
            raise EditError("the body does not parse as proposed")
    elif new.body != old.body:
        raise EditError("the edit changes the body")


# ---------------------------------------------------------------- paths

def store_root(kb_root, store):
    return os.path.join(kb_root, STORE_DIRS[store])


def check_store_roots(kb_root):
    public = os.path.realpath(store_root(kb_root, "public"))
    private = os.path.realpath(store_root(kb_root, "private"))
    if public == private or private.startswith(public + os.sep) or public.startswith(private + os.sep):
        raise EditError("the public and private store folders overlap")


def check_inside(root, path):
    """A plain descendant of the store: no symlink below the store, realpath inside it."""
    real_root = os.path.realpath(root)
    relative = os.path.relpath(path, root)
    if relative == os.curdir or relative.startswith(os.pardir):
        raise EditError("path is outside the store")
    current = root
    for part in relative.split(os.sep):
        current = os.path.join(current, part)
        if os.path.islink(current):
            raise EditError("a symlink on the path to the entry")
    if os.path.realpath(path) != os.path.join(real_root, relative):
        raise EditError("path does not resolve inside the store")


def _entry_path(root, target):
    rel = target["rel"]
    slug = target["slug"]
    if (not isinstance(rel, str) or not rel.endswith(".md") or rel.startswith("/") or "\\" in rel or CONTROL_RE.search(rel)):
        raise EditError("invalid rel")
    parts = rel.split("/")
    if any(part in ("", ".", "..") for part in parts) or parts[0] == ARCHIVE_DIR or parts[-1] != slug + ".md":
        raise EditError("invalid rel")
    path = os.path.join(root, *parts)
    check_inside(root, path)
    return path


def _read_regular(path):
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode):
            raise EditError("the entry is not a regular file")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as fh:
            return fh.read()
    except OSError:
        raise EditError("cannot read the entry")


def _step_targets(record):
    roles = _roles(record)
    keys = [(item["slug"], item["store"]) for _, item in roles]
    if len(set(keys)) != len(keys):
        raise EditError("the proposal names a target twice")
    return roles


# ---------------------------------------------------------------- plan

def _read_resume(journal_path):
    """The journal of an interrupted apply, or None when there is none."""
    try:
        with open(journal_path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise EditError("the journal is unreadable")
    if (not isinstance(data, dict) or data.get("version") != JOURNAL_VERSION or not isinstance(data.get("steps"), list)
            or not isinstance(data.get("date"), str) or not DATE_RE.fullmatch(data["date"])):
        raise EditError("the journal cannot be used to resume")
    return data


def _journal_row(saved, action, target):
    for row in saved["steps"]:
        if (isinstance(row, dict) and row.get("action") == action and row.get("slug") == target["slug"]
                and row.get("store") == target["store"] and row.get("rel") == target["rel"]):
            return row
    return None


def plan(kb_root, record, now_date, check=None, journal=None):
    """The steps in apply order. Reads files, writes nothing. Refuses a file that changed since staging.

    `check(root, path)` is the path guard; it defaults to this module's check_inside (same rules as decide's).
    `journal` is the path of a journal an interrupted apply left: a step the journal records as written is planned as
    done, and the rest are rendered with the journal's date, so the new bytes are the same as in the first run.
    """
    check = check or check_inside
    check_store_roots(kb_root)
    saved = _read_resume(journal) if journal else None
    if saved is not None:
        now_date = saved["date"]
    steps = []
    for action, target in _step_targets(record):
        store = target["store"]
        root = store_root(kb_root, store)
        if not os.path.isdir(root):
            raise EditError("the %s store folder is missing" % store)
        path = _entry_path(root, target)
        check(root, path)
        step = {"action": action, "slug": target["slug"], "store": store, "rel": target["rel"], "root": root,
                "path": path, "before_sha": target["sha256"], "after_sha": target["sha256"], "new_bytes": None,
                "archive_path": None}
        if action == "archive":
            archive_path = os.path.join(root, ARCHIVE_DIR, *target["rel"].split("/"))
            check(root, archive_path)
            step["archive_path"] = archive_path
            if saved is not None and not os.path.lexists(path) and os.path.lexists(archive_path):
                if sha256_bytes(_read_regular(archive_path)) != target["sha256"]:
                    raise StaleEntry("the entry changed since the proposal was staged: " + target["slug"])
                steps.append(step)
                continue
        data = _read_regular(path)
        before = sha256_bytes(data)
        if before != target["sha256"]:
            row = _journal_row(saved, action, target) if saved is not None and action != "archive" else None
            if row is None or row.get("before_sha") != target["sha256"] or row.get("after_sha") != before:
                raise StaleEntry("the entry changed since the proposal was staged: " + target["slug"])
            step["after_sha"] = before
            steps.append(step)
            continue
        if action == "archive":
            if os.path.lexists(archive_path):
                raise EditError("the archive already holds this entry: " + target["slug"])
        else:
            new = render(record, target, data, now_date)
            probe(data, new, record, target)
            step["new_bytes"] = new
            step["after_sha"] = sha256_bytes(new)
        steps.append(step)
    return steps


# ---------------------------------------------------------------- apply

def _journal_rows(steps):
    return [{"action": s["action"], "slug": s["slug"], "store": s["store"], "rel": s["rel"],
             "before_sha": s["before_sha"], "after_sha": s["after_sha"]} for s in steps]


def _write_private(path, data, mode=0o600):
    folder = os.path.dirname(path)
    tmp = os.path.join(folder, ".kb-learn-upkeep-%s.tmp" % secrets.token_hex(6))
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            os.fchmod(fh.fileno(), mode)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.lexists(tmp):
            os.remove(tmp)


def _write_journal(journal_path, rows, done, date=None):
    data = {"version": JOURNAL_VERSION, "steps": rows, "done": done}
    if date:
        data["date"] = date
    text = json.dumps(data, indent=2) + "\n"
    _write_private(journal_path, text.encode("utf-8"))


def _load_journal(journal_path, rows):
    try:
        with open(journal_path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise EditError("the journal is unreadable")
    if not isinstance(data, dict) or data.get("version") != JOURNAL_VERSION or data.get("steps") != rows:
        raise EditError("the journal belongs to a different change")
    return data


def _state(step):
    """'before' or 'after' for the step's file, None when it is neither."""
    try:
        if step["action"] == "archive":
            if os.path.lexists(step["path"]):
                if os.path.lexists(step["archive_path"]):
                    return None
                return "before" if sha256_bytes(_read_regular(step["path"])) == step["before_sha"] else None
            if sha256_bytes(_read_regular(step["archive_path"])) == step["before_sha"]:
                return "after"
            return None
        sha = sha256_bytes(_read_regular(step["path"]))
    except EditError:
        return None
    if sha == step["before_sha"]:
        return "before"
    return "after" if sha == step["after_sha"] else None


def _make_private_dir(path):
    if os.path.lexists(path):
        if os.path.islink(path) or not os.path.isdir(path):
            raise EditError("the backup folder is not a plain folder")
    else:
        os.makedirs(path, 0o700)
    os.chmod(path, 0o700)


def _write_edit(step):
    path = step["path"]
    try:
        info = os.lstat(path)
        original = _read_regular(path)
        folder = os.path.dirname(path)
        tmp = os.path.join(folder, ".kb-learn-upkeep-%s.tmp" % secrets.token_hex(6))
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(step["new_bytes"])
                os.fchmod(fh.fileno(), stat.S_IMODE(info.st_mode))
                fh.flush()
                os.fsync(fh.fileno())
            if _read_regular(path) != original or sha256_bytes(original) != step["before_sha"]:
                raise EditError("the entry changed while it was being updated: nothing written")
            os.replace(tmp, path)
        finally:
            if os.path.lexists(tmp):
                os.remove(tmp)
    except OSError as exc:
        raise EditError("cannot write the entry: " + (exc.strerror or "error"))


def _write_archive(step):
    root, source, dest = step["root"], step["path"], step["archive_path"]
    try:
        if os.path.lexists(dest):
            raise EditError("the archive already holds this entry")
        rel_parts = step["rel"].split("/")
        current_dest = os.path.join(root, ARCHIVE_DIR)
        current_src = root
        for part in [ARCHIVE_DIR] + rel_parts[:-1]:
            if part != ARCHIVE_DIR:
                current_dest = os.path.join(current_dest, part)
                current_src = os.path.join(current_src, part)
            if os.path.lexists(current_dest):
                if os.path.islink(current_dest) or not os.path.isdir(current_dest):
                    raise EditError("the archive path is not a plain folder")
                continue
            os.mkdir(current_dest, 0o700)
            os.chmod(current_dest, stat.S_IMODE(os.stat(current_src).st_mode))
        os.rename(source, dest)
    except OSError as exc:
        raise EditError("cannot move the entry: " + (exc.strerror or "error"))


def apply(steps, backup_dir, journal_path, expected_before=None, date=None):
    """Apply the steps in order. Safe to call again with the same steps after an interruption.

    `expected_before` maps (slug, store) to the sha256 the proposal staged: each step must start from it.
    Every file is checked before the first write, so a mismatch writes nothing. `date` goes into the journal, so a
    resume (`plan(..., journal=)`) renders salvage additions with the same date.
    """
    if not steps:
        return
    states = []
    for step in steps:
        if step["action"] not in ACTIONS:
            raise EditError("unknown step action")
        check_inside(step["root"], step["path"])
        if expected_before is not None:
            key = (step["slug"], step["store"])
            if key not in expected_before or expected_before[key] != step["before_sha"]:
                raise EditError("a step does not start from the staged sha: " + step["slug"])
        state = _state(step)
        if state is None:
            raise EditError("the entry changed since it was planned: " + step["slug"])
        states.append(state)
    rows = _journal_rows(steps)
    journal = _load_journal(journal_path, rows)
    _make_private_dir(backup_dir)
    for number, (step, state) in enumerate(zip(steps, states), 1):
        if state != "before":
            continue
        name = os.path.join(backup_dir, "%02d-%s-%s.bak" % (number, step["store"], step["slug"]))
        if not os.path.lexists(name):
            _write_private(name, _read_regular(step["path"]))
    done = list(journal["done"]) if journal else []
    if journal and journal.get("date"):
        date = journal["date"]
    if journal is None:
        _write_journal(journal_path, rows, done, date)
    for number, step in enumerate(steps):
        state = _state(step)
        if state == "after":
            continue
        if state != "before":
            raise EditError("the entry changed since it was planned: " + step["slug"])
        if step["action"] == "archive":
            _write_archive(step)
        else:
            _write_edit(step)
            if sha256_bytes(_read_regular(step["path"])) != step["after_sha"]:
                raise EditError("the written entry differs from the plan: " + step["slug"])
        done.append(number)
        _write_journal(journal_path, rows, sorted(set(done)), date)


# ---------------------------------------------------------------- preview

def unified_diff(before, after, label):
    return list(difflib.unified_diff(before.splitlines(), after.splitlines(), "a/" + label, "b/" + label, lineterm=""))


def preview(kb_root, record, date=None):
    """One dict per step in apply order: slug, store, rel, action, before, after, diff, changed."""
    date = date or time.strftime("%Y-%m-%d", time.gmtime())
    check_store_roots(kb_root)
    rows = []
    for action, target in _step_targets(record):
        root = store_root(kb_root, target["store"])
        path = _entry_path(root, target)
        data = _read_regular(path)
        before = data.decode("utf-8", "replace")
        changed = sha256_bytes(data) != target["sha256"]
        if action == "archive":
            after = ""
            diff = ["rename %s -> %s/%s" % (target["rel"], ARCHIVE_DIR, target["rel"])]
        else:
            after = render(record, target, data, date).decode("utf-8", "replace")
            diff = unified_diff(before, after, target["rel"])
        rows.append({"slug": target["slug"], "store": target["store"], "rel": target["rel"], "action": action,
                     "before": before, "after": after, "diff": diff, "changed": changed})
    return rows
