"""Mnemosyne health measures: counts over the events log, the index and kb-learn's run log. Python 3.9, stdlib only.

collect_measures output holds counts and timestamps only (never slugs, queries, paths or session ids).
collect_insights is the one place that holds slugs and query text; it goes to insights.json.
health.py imports this module, so health is imported lazily here.
"""
from __future__ import annotations

import calendar
import os
import re
import sys
import time
from datetime import datetime, timezone

_KB = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if _KB not in sys.path:
    sys.path.insert(0, _KB)
import kb_events  # noqa: E402
import paths  # noqa: E402

DAYS = 30
WEEKS = 12
RUNS_MAX = 20
TOP_MAX = 20
NEVER_MAX = 500
QUERY_MAX = 120
JOIN_WINDOW_S = 30 * 60
LOG_NAMES = ("run.log.1", "run.log")
STOP_EVENTS = {"run-failed": "failed", "auth-failed": "auth-failed", "run-interrupted": "interrupted"}
LEARN_DROP = ("KB_LEARN_STATE", "XDG_STATE_HOME", "AGENT_EVALS_CONFIG_DIR")
DEFAULT_PUSH_BUDGET_MS = 3000
DEFAULT_RESULTS = ("ok", "running", "time-cap", "spend-cap", "failed", "auth-failed", "busy", "interrupted")

_TIME = "%Y-%m-%dT%H:%M:%SZ"
_DATE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_KV = re.compile(r"^([a-z_]+)=(.*)$")


# ---------------------------------------------------------------- basics

def _env(environ):
    return os.environ if environ is None else environ


def _now(now):
    return time.time() if now is None else now


def _health():
    try:
        from health import health
        return health
    except Exception:
        return None


def _budget():
    module = _health()
    return getattr(module, "SESSION_PUSH_BUDGET_MS", DEFAULT_PUSH_BUDGET_MS)


def _results():
    module = _health()
    return getattr(module, "_REVIEWER_RESULTS", DEFAULT_RESULTS)


def _root(environ):
    return _env(environ).get("KB_HEALTH_ROOT") or os.path.dirname(_KB)


def _epoch(text):
    try:
        return calendar.timegm(time.strptime(text, _TIME))
    except (ValueError, TypeError):
        return None


def _day(epoch):
    return int(epoch // 86400)


def _slug(token):
    return token[:-2] if token.endswith(":p") else token


def _is_private(token):
    return token.endswith(":p")


def _timed(rows, now):
    """(epoch, row) for rows with a readable time not after now."""
    out = []
    for row in rows:
        epoch = _epoch(row.get("ts"))
        if epoch is not None and epoch <= now:
            out.append((epoch, row))
    return out


def _in_window(items, now, days):
    first = _day(now) - days + 1
    return [(epoch, row) for epoch, row in items if _day(epoch) >= first]


def _per_day(items, now):
    today = _day(now)
    counts = [0] * DAYS
    for epoch, _row in items:
        age = today - _day(epoch)
        if 0 <= age < DAYS:
            counts[DAYS - 1 - age] += 1
    return counts


def _ratio(part, whole, places=3):
    return round(part / float(whole), places) if whole else None


# ---------------------------------------------------------------- usage

def _usage30(rows, now):
    items = _in_window(_timed(rows, now), now, DAYS)
    pushes = [(e, r) for e, r in items if r["event"] == "push"]
    usage = _in_window(_timed(kb_events.usage_only(rows), now), now, DAYS)
    searches = [(e, r) for e, r in usage if r["event"] == "search"]

    session_pushes = [(e, r) for e, r in pushes if r["kind"] == "session"]
    times = sorted(r["ms"] for _e, r in session_pushes)
    latency = {"median": None, "p95": None, "n": len(times), "budget": _budget()}
    if times:
        middle = len(times) // 2
        latency["median"] = times[middle] if len(times) % 2 else (times[middle - 1] + times[middle]) // 2
        latency["p95"] = times[-(-95 * len(times) // 100) - 1]

    all_usage = _timed(kb_events.usage_only(rows), now)
    opens = {}
    searched = {}
    for epoch, row in all_usage:
        if row["session"] == "-":
            continue
        if row["event"] == "open":
            for token in row["slugs"]:
                opens.setdefault((row["session"], _slug(token)), []).append(epoch)
        elif row["event"] == "search":
            searched.setdefault(row["session"], []).append(epoch)

    pushed = opened = 0
    first_push = {}
    for epoch, row in session_pushes:
        if row["session"] == "-":
            continue
        first_push[row["session"]] = min(epoch, first_push.get(row["session"], epoch))
        for token in row["slugs"]:
            pushed += 1
            if any(epoch <= seen <= epoch + JOIN_WINDOW_S for seen in opens.get((row["session"], _slug(token)), ())):
                opened += 1

    complied = sum(
        1 for session, start in first_push.items()
        if any(start <= seen <= start + JOIN_WINDOW_S for seen in searched.get(session, ())))

    counted = {}
    for _epoch_, row in searches:
        if row["session"] != "-":
            counted[row["session"]] = counted.get(row["session"], 0) + 1
    per_session = _ratio(sum(counted.values()), len(counted), 2)

    return {
        "days": DAYS,
        "pushes_per_day": _per_day(pushes, now),
        "searches_per_day": _per_day(searches, now),
        "push_latency_ms": latency,
        "push_usefulness": {"pushed": pushed, "opened_30min": opened, "ratio": _ratio(opened, pushed)},
        "search_compliance": {"sessions_pushed": len(first_push), "searched_30min": complied,
                              "ratio": _ratio(complied, len(first_push))},
        "searches_per_session": per_session,
    }


def _empty_usage():
    return {
        "days": DAYS, "pushes_per_day": [0] * DAYS, "searches_per_day": [0] * DAYS,
        "push_latency_ms": {"median": None, "p95": None, "n": 0, "budget": DEFAULT_PUSH_BUDGET_MS},
        "push_usefulness": {"pushed": 0, "opened_30min": 0, "ratio": None},
        "search_compliance": {"sessions_pushed": 0, "searched_30min": 0, "ratio": None},
        "searches_per_session": None,
    }


# ---------------------------------------------------------------- index

def _read_index(kb_dir):
    """Index rows as dicts, or None when the file is missing or unreadable."""
    try:
        with open(os.path.join(kb_dir, "index.tsv"), "r", encoding="utf-8", errors="replace") as handle:
            lines = handle.read().split("\n")
    except OSError:
        return None
    entries = []
    for number, line in enumerate(lines):
        cols = line.split("\t")
        if number == 0 and cols[0] == "date":
            continue
        if len(cols) < 8 or not cols[7]:
            continue
        name = os.path.basename(cols[7])
        entries.append({
            "date": cols[0], "status": cols[1], "type": cols[5], "path": cols[7], "name": name,
            "slug": name[:-3] if name.endswith(".md") else name,
            "private": len(cols) > 8 and cols[8] == "private",
        })
    return entries


def _added_day(entry):
    for text in (entry["date"], entry["name"][:10]):
        found = _DATE.fullmatch(text)
        if not found:
            continue
        try:
            return _day(calendar.timegm((int(found.group(1)), int(found.group(2)), int(found.group(3)), 0, 0, 0)))
        except (ValueError, OverflowError):
            continue
    return None


def _surfaced(items, now, days):
    seen = set()
    for _epoch_, row in _in_window(items, now, days):
        if row["event"] in ("push", "search", "open"):
            seen.update((_slug(token), _is_private(token)) for token in row["slugs"])
    return seen


KNOWN_TYPES = ("feedback", "user", "reference", "preference", "project", "knowledge", "plan")


def _kb(entries, rows, now):
    today = _day(now)
    items = _timed(rows, now)
    weeks = [0] * WEEKS
    unknown = 0
    by_type = {}
    for entry in entries:
        kind = entry["type"] if entry["type"] in KNOWN_TYPES else "other"
        by_type[kind] = by_type.get(kind, 0) + 1
        added = _added_day(entry)
        if added is None:
            unknown += 1
            continue
        age = today - added
        if 0 <= age < WEEKS * 7:
            weeks[WEEKS - 1 - age // 7] += 1
    active = [entry for entry in entries if entry["status"] == "active"]
    figures = {}
    for days in (30, 90):
        seen = _surfaced(items, now, days)
        figures[days] = sum(1 for entry in active if (entry["slug"], entry["private"]) not in seen)
    return {
        "available": True, "total": len(entries), "active": len(active), "by_type": by_type,
        "added_per_week": weeks, "added_unknown_date": unknown,
        "never_surfaced_30d": figures[30], "never_surfaced_90d": figures[90],
    }


# ---------------------------------------------------------------- reviewer runs

def _learn_dir(environ):
    env = {k: v for k, v in _env(environ).items() if k not in LEARN_DROP}
    return os.path.join(paths.state_dir(env), "learn")


def _log_lines(directory):
    lines = []
    for name in LOG_NAMES:
        try:
            with open(os.path.join(directory, name), "r", encoding="utf-8", errors="replace") as handle:
                lines.extend(handle.read().split("\n"))
        except OSError:
            continue
    return lines


def _int(text):
    return int(text) if isinstance(text, str) and re.fullmatch(r"[0-9]{1,9}", text) else 0


def _runs(directory):
    """Runs oldest first: dicts with the start time, the end line fields and the session-failed lines."""
    runs = []
    for line in _log_lines(directory):
        parts = line.split(" ")
        if len(parts) < 3:
            continue
        stamp, event, session = parts[0], parts[1], parts[2]
        fields = {}
        for token in parts[3:]:
            found = _KV.match(token)
            if found:
                fields[found.group(1)] = found.group(2)
        epoch = _epoch(stamp)
        if epoch is None:
            continue
        if event == "run-start":
            runs.append({"started": stamp, "start": epoch, "end": None, "fields": {}, "stopped": None, "failures": []})
        elif not runs:
            continue
        elif event == "run-end" and runs[-1]["end"] is None:
            runs[-1]["end"] = epoch
            runs[-1]["fields"] = fields
        elif event in STOP_EVENTS and runs[-1]["end"] is None:
            runs[-1]["end"] = epoch
            runs[-1]["stopped"] = STOP_EVENTS[event]
        elif event == "session-failed":
            runs[-1]["failures"].append((session, _int(fields.get("count"))))
    return runs


def _reviewer(environ):
    runs = _runs(_learn_dir(environ))[-RUNS_MAX:]
    results = _results()
    out = []
    for number, run in enumerate(runs):
        if run["end"] is None:
            status = "running" if number == len(runs) - 1 else "unknown"
            out.append({"started": run["started"], "duration_s": None, "sessions": 0, "proposals": 0,
                        "failed": len(run["failures"]), "status": status})
            continue
        if run["stopped"]:
            out.append({"started": run["started"], "duration_s": max(0, int(run["end"] - run["start"])),
                        "sessions": 0, "proposals": 0, "failed": len(run["failures"]), "status": run["stopped"]})
            continue
        fields = run["fields"]
        status = fields.get("status")
        out.append({"started": run["started"], "duration_s": max(0, int(run["end"] - run["start"])),
                    "sessions": _int(fields.get("sessions")), "proposals": _int(fields.get("proposals")),
                    "failed": _int(fields.get("failed")), "status": status if status in results else "unknown"})
    repeated = {session for run in runs for session, count in run["failures"] if count >= 2 and session != "-"}
    return list(reversed(out)), len(repeated)


# ---------------------------------------------------------------- public

def _soft(function, neutral):
    try:
        return function()
    except Exception:
        return neutral


def collect_measures(ctx):
    now = ctx.now
    usage = _soft(lambda: _usage30(ctx.rows, now), _empty_usage())

    def kb():
        entries = _read_index(ctx.kb)
        return {"available": False} if entries is None else _kb(entries, ctx.rows, now)

    reviewer = _soft(lambda: _reviewer(ctx.environ), ([], 0))
    return {
        "usage30": usage,
        "kb": _soft(kb, {"available": False}),
        "reviewer_runs": reviewer[0],
        "reviewer_repeat_failures": reviewer[1],
    }


def _clean_query(text):
    return _CONTROL.sub("", text).strip()[:QUERY_MAX]


def _tally(counts):
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:TOP_MAX]


def collect_insights(environ=None, now=None):
    env = dict(_env(environ))
    now = _now(now)
    out = {"version": 1, "generated": time.strftime(_TIME, time.gmtime(now)), "days": DAYS,
           "top_queries": [], "top_reads": [], "never_surfaced_90d": []}

    def build():
        rows, _skipped = kb_events.read_events(days=None, environ=env)
        usage = _in_window(_timed(kb_events.usage_only(rows), now), now, DAYS)
        entries = _read_index(os.path.join(_root(env), "kb")) or []
        queries = {}
        reads = {}
        for _epoch_, row in usage:
            if row["event"] == "search":
                query = _clean_query(row["detail"]) if row["detail"] != "-" else ""
                if query:
                    queries[query] = queries.get(query, 0) + 1
            elif row["event"] == "open":
                for token in row["slugs"]:
                    slug = _CONTROL.sub("", _slug(token))
                    if not slug:
                        continue
                    key = (slug, _is_private(token))
                    reads[key] = reads.get(key, 0) + 1
        out["top_queries"] = [{"query": query, "n": n} for query, n in _tally(queries)]
        out["top_reads"] = [{"slug": slug, "private": hidden, "n": n} for (slug, hidden), n in _tally(reads)]
        seen = _surfaced(_timed(rows, now), now, 90)
        silent = sorted({(entry["slug"], entry["private"]) for entry in entries
                         if entry["status"] == "active" and (entry["slug"], entry["private"]) not in seen})
        out["never_surfaced_90d"] = [{"slug": slug, "private": hidden} for slug, hidden in silent[:NEVER_MAX]]

    _soft(build, None)
    return out
