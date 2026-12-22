"""Upkeep signals: which KB entries the usage log says need care. Pure: rows and entries in, candidates out.

Every usage signal reads only agent/cli rows (kb_events.usage_only) and sits behind a coverage gate: a young log
proposes nothing of them (gate(); candidates() applies it per kind). Shorten reads only entry text and has no gate;
curate.curate_pass runs a young log's pass for shorten alone. Query matching and merge overlap use a local embedding similarity when
the caller passes one, else word overlap (review._content_words, review._similar).
"""
from __future__ import annotations

import calendar
import datetime
import os
import re
import sys

_HERE = os.path.dirname(os.path.realpath(__file__))
_KB = os.path.dirname(_HERE)
for _path in (_HERE, _KB):
    if _path not in sys.path:
        sys.path.append(_path)

import kb_events  # noqa: E402
import review  # noqa: E402

# Equals MAX_DESC_CHARS in kb/audit-kb.sh through review.MAX_DESCRIPTION (a test pins the three together), so shorten
# proposes what the audit warns about.
SHORT_DESCRIPTION_MAX = review.MAX_DESCRIPTION
# The length the model is asked for and the longest shortened description the answer check accepts.
SHORTEN_TARGET_CHARS = 200
RETAG_MATCH_OVERLAP = 0.3
RETAG_MATCH_COSINE = 0.6
CO_OPEN_MIN_SESSIONS = 3
CO_OPEN_MIN_SHARE = 0.6
MERGE_MIN_OVERLAP = 0.35
MERGE_MIN_COSINE = 0.85
NEVER_SURFACED_DAYS = 90
PRUNE_MIN_AGE_DAYS = 90
PRUNE_TYPES = ("feedback", "project", "knowledge", "reference")
GAP_MIN_SEARCHES = 3
GAP_MIN_SESSIONS = 2
MISSED_OPEN_MIN = 2
MIN_USAGE_SESSIONS = 20
MIN_USAGE_DAYS = 10
MIN_PRUNE_DAYS = 30
USAGE_MIN_COVERAGE_DAYS = 30
PUSH_WINDOW_DAYS = 30
PUSHED_MIN = 10
PUSH_SESSIONS_MIN = 5
OPEN_RATIO_MAX = 0.05
CO_OPEN_WINDOW_DAYS = 90
ZERO_RESULT_WINDOW_DAYS = 30
MAX_CANDIDATES_PER_KIND = 5
KIND_CAPS = {"prune": 10, "gap": 10}
REWRITE_MIN_BODY_CHARS = 1500
JOIN_WINDOW_S = 30 * 60
MAX_QUERY = 120
MAX_QUERY_EVIDENCE = 5
MAX_QUERIES = 50

KINDS = ("shorten", "retag", "rewrite", "merge", "prune", "gap")
REASONS = ("long_description", "pushed_not_opened", "zero_result_query", "missed_open",
           "co_opened_similar", "never_surfaced")
SIGNAL_KEYS = ("window_days", "coverage_days", "pushes", "push_sessions", "opens", "co_open_sessions",
               "searches_empty", "query_sessions", "description_chars", "overlap", "similarity_method")

PUSH_KINDS = ("rule", "action", "session")
_DATE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")
_SPACES = re.compile(r"\s+")


def _slug(token):
    return token[:-2] if token.endswith(":p") else token


def _store(token):
    return "private" if token.endswith(":p") else "public"


def _key(token):
    return (_slug(token), _store(token))


def normalise_query(text):
    return _SPACES.sub(" ", text.strip().lower())[:MAX_QUERY].strip()


def _usage_items(rows, now):
    return kb_events.timed_rows(kb_events.usage_only(rows), now)


def gate(rows, now):
    """Which signal families have enough data. Rows dated after now are ignored. A usage signal needs the coverage
    span, MIN_USAGE_SESSIONS sessions and MIN_USAGE_DAYS distinct days with rows in the push window; prune needs
    the NEVER_SURFACED_DAYS span, the same sessions and MIN_PRUNE_DAYS distinct days in that span (one old row is
    a span, not evidence)."""
    coverage = kb_events.coverage_days(rows, now)
    usage = _usage_items(rows, now)
    items = kb_events.in_window(usage, now, PUSH_WINDOW_DAYS)
    sessions = set(row["session"] for _epoch, row in items if row["session"] != "-")
    days = set(kb_events.day_of(epoch) for epoch, _row in items)
    span = kb_events.in_window(usage, now, NEVER_SURFACED_DAYS)
    span_sessions = set(row["session"] for _epoch, row in span if row["session"] != "-")
    span_days = set(kb_events.day_of(epoch) for epoch, _row in span)
    return {
        "coverage_days": coverage,
        "usage_sessions": len(sessions),
        "usage_days": len(days),
        "prune_sessions": len(span_sessions),
        "prune_days": len(span_days),
        "usage_ready": (coverage >= USAGE_MIN_COVERAGE_DAYS and len(sessions) >= MIN_USAGE_SESSIONS
                        and len(days) >= MIN_USAGE_DAYS),
        "prune_ready": (coverage >= NEVER_SURFACED_DAYS and len(span_sessions) >= MIN_USAGE_SESSIONS
                        and len(span_days) >= MIN_PRUNE_DAYS),
    }


def _signals(window_days, coverage, method="none", **given):
    out = dict((name, 0) for name in SIGNAL_KEYS)
    out["window_days"] = window_days
    out["coverage_days"] = coverage
    out["overlap"] = 0.0
    out["similarity_method"] = method
    for name, value in given.items():
        if name not in out:
            raise KeyError(name)
        out[name] = round(float(value), 3) if name == "overlap" else value
    return out


def _candidate(kind, reason, targets, signals, strength, query="", queries=()):
    return {
        "kind": kind, "reason": reason,
        "targets": [{"slug": slug, "store": store} for slug, store in targets],
        "signals": signals, "query": query, "queries": [dict(item) for item in queries],
        "_strength": strength,
    }


def _entry_key(entry):
    return (entry["slug"], entry["store"])


def _added_day(entry):
    for text in (entry.get("date", ""), entry["name"][:10]):
        found = _DATE.fullmatch(text)
        if not found:
            continue
        try:
            datetime.date(int(found.group(1)), int(found.group(2)), int(found.group(3)))
            return kb_events.day_of(calendar.timegm(
                (int(found.group(1)), int(found.group(2)), int(found.group(3)), 0, 0, 0)))
        except (ValueError, OverflowError):
            continue
    return None


# ---------------------------------------------------------------- usage tallies

def _push_stats(rows, now, keys):
    """{key: {"pushes", "sessions", "opens"}} over PUSH_WINDOW_DAYS; an open joins a push of the same session."""
    usage = _usage_items(rows, now)
    opens = {}
    for epoch, row in usage:
        if row["event"] != "open" or row["status"] != "ok" or row["session"] == "-":
            continue
        for token in row["slugs"]:
            opens.setdefault((row["session"], _key(token)), []).append(epoch)
    stats = {}
    for epoch, row in kb_events.in_window(usage, now, PUSH_WINDOW_DAYS):
        if row["event"] != "push" or row["kind"] not in PUSH_KINDS or row["session"] == "-":
            continue
        for token in row["slugs"]:
            key = _key(token)
            if key not in keys:
                continue
            item = stats.setdefault(key, {"pushes": 0, "sessions": set(), "opens": 0})
            item["pushes"] += 1
            item["sessions"].add(row["session"])
            if any(epoch <= seen <= epoch + JOIN_WINDOW_S for seen in opens.get((row["session"], key), ())):
                item["opens"] += 1
    return stats


def _pushed_not_opened(item):
    return (item["pushes"] >= PUSHED_MIN and len(item["sessions"]) >= PUSH_SESSIONS_MIN
            and item["opens"] / float(item["pushes"]) <= OPEN_RATIO_MAX)


def _query_tallies(rows, now):
    """{"zero_result_query"|"missed_open": {text: {"count", "sessions"}}} over ZERO_RESULT_WINDOW_DAYS."""
    out = {"zero_result_query": {}, "missed_open": {}}
    for _epoch, row in kb_events.in_window(_usage_items(rows, now), now, ZERO_RESULT_WINDOW_DAYS):
        if row["status"] != "empty":
            continue
        if row["event"] == "search" and row["kind"] in ("fts", "exact"):
            reason = "zero_result_query"
        elif row["event"] == "open":
            reason = "missed_open"
        else:
            continue
        text = normalise_query(row["detail"])
        if not text:
            continue
        item = out[reason].setdefault(text, {"count": 0, "sessions": set()})
        item["count"] += 1
        if row["session"] != "-":
            item["sessions"].add(row["session"])
    return out


def _repeated(reason, item):
    if reason == "missed_open":
        return item["count"] >= MISSED_OPEN_MIN
    return item["count"] >= GAP_MIN_SEARCHES and len(item["sessions"]) >= GAP_MIN_SESSIONS


def repeated_queries(rows, now):
    """Normalised query texts that meet a retag or gap threshold: what to send to the similarity backend."""
    tallies = _query_tallies(rows, now)
    found = set()
    for reason, items in tallies.items():
        found.update(text for text, item in items.items() if _repeated(reason, item))
    return sorted(found)[:MAX_QUERIES]


def _match(text, entry, similarity):
    """Match score of a query against an entry, or None when below the threshold."""
    if similarity is not None:
        for slug, store, cosine in similarity.get("queries", {}).get(text, ()):
            if (slug, store) == _entry_key(entry) and cosine >= RETAG_MATCH_COSINE:
                return cosine
        return None
    words = review._content_words(text)
    shared = len(words & entry["words"])
    if not words or shared < min(2, len(words)):
        return None
    share = shared / float(len(words))
    return share if share >= RETAG_MATCH_OVERLAP else None


# ---------------------------------------------------------------- kinds

def _shorten(entries, coverage):
    for entry in entries:
        length = len(entry["description"])
        if length > SHORT_DESCRIPTION_MAX:
            yield _candidate("shorten", "long_description", [_entry_key(entry)],
                             _signals(0, coverage, description_chars=length), length)


def _pushed_kinds(entries, stats, coverage, queries_by_key):
    for entry in entries:
        item = stats.get(_entry_key(entry))
        if item is None or entry["critical"] or not _pushed_not_opened(item):
            continue
        numbers = dict(window_days=PUSH_WINDOW_DAYS, pushes=item["pushes"],
                       push_sessions=len(item["sessions"]), opens=item["opens"])
        if entry["store"] == "private":
            found = queries_by_key.get(_entry_key(entry))
            method = found["method"] if found else "none"
            yield _candidate("retag", "pushed_not_opened", [_entry_key(entry)],
                             _signals(PUSH_WINDOW_DAYS, coverage, method, description_chars=len(entry["description"]),
                                      overlap=found["best"] if found else 0.0, **_without(numbers, "window_days")),
                             item["pushes"], queries=found["queries"] if found else ())
        if entry["body_chars"] >= REWRITE_MIN_BODY_CHARS:
            yield _candidate("rewrite", "pushed_not_opened", [_entry_key(entry)],
                             _signals(PUSH_WINDOW_DAYS, coverage, description_chars=len(entry["description"]),
                                      **_without(numbers, "window_days")),
                             item["pushes"])


def _without(numbers, name):
    return dict((key, value) for key, value in numbers.items() if key != name)


def _query_matches(entries, rows, now, similarity):
    """{(slug, store): {"reason", "queries", "best", "method", "count", "sessions"}} for private entries."""
    method = "words" if similarity is None else "embedding"
    tallies = _query_tallies(rows, now)
    found = {}
    for entry in entries:
        if entry["store"] != "private":
            continue
        hits = []
        for reason in ("zero_result_query", "missed_open"):
            for text, item in sorted(tallies[reason].items()):
                if not _repeated(reason, item):
                    continue
                score = _match(text, entry, similarity)
                if score is not None:
                    hits.append((reason, text, item, score))
        if not hits:
            continue
        hits.sort(key=lambda hit: (hit[0] != "zero_result_query", -hit[2]["count"], hit[1]))
        found[_entry_key(entry)] = {
            "reason": hits[0][0], "method": method, "best": max(hit[3] for hit in hits),
            "queries": [{"text": hit[1], "count": hit[2]["count"]} for hit in hits[:MAX_QUERY_EVIDENCE]],
            "count": sum(hit[2]["count"] for hit in hits),
            "sessions": len(set().union(*[hit[2]["sessions"] for hit in hits])),
        }
    return found


def _query_retags(entries, matches, pushed, coverage):
    for entry in entries:
        key = _entry_key(entry)
        found = matches.get(key)
        if found is None or key in pushed:
            continue
        yield _candidate("retag", found["reason"], [key],
                         _signals(ZERO_RESULT_WINDOW_DAYS, coverage, found["method"],
                                  searches_empty=found["count"], query_sessions=found["sessions"],
                                  description_chars=len(entry["description"]), overlap=found["best"]),
                         found["count"], queries=found["queries"])


def _merges(entries, rows, now, coverage, similarity):
    active = dict((_entry_key(entry), entry) for entry in entries)
    window = kb_events.in_window(_usage_items(rows, now), now, CO_OPEN_WINDOW_DAYS)
    by_session = {}
    for _epoch, row in window:
        if row["event"] != "open" or row["status"] != "ok" or row["session"] == "-":
            continue
        for token in row["slugs"]:
            if _key(token) in active:
                by_session.setdefault(row["session"], set()).add(_key(token))
    sessions = {}
    together = {}
    for session in sorted(by_session):
        opened = sorted(by_session[session])
        for key in opened:
            sessions[key] = sessions.get(key, 0) + 1
        for number, first in enumerate(opened):
            for second in opened[number + 1:]:
                if first[1] == second[1]:
                    together[(first, second)] = together.get((first, second), 0) + 1
    method = "words" if similarity is None else "embedding"
    out = []
    for (first, second), count in together.items():
        low = min(sessions[first], sessions[second])
        if count < CO_OPEN_MIN_SESSIONS or count < CO_OPEN_MIN_SHARE * low:
            continue
        if similarity is None:
            overlap = review._similar(active[first]["words"], active[second]["words"])
            threshold = MERGE_MIN_OVERLAP
        else:
            overlap = similarity.get("pairs", {}).get(_pair_key(first, second), 0.0)
            threshold = MERGE_MIN_COSINE
        if overlap < threshold:
            continue
        keep, retire = _keep_retire(active[first], active[second], sessions)
        if retire["critical"]:
            continue
        out.append(_candidate(
            "merge", "co_opened_similar", [_entry_key(keep), _entry_key(retire)],
            _signals(CO_OPEN_WINDOW_DAYS, coverage, method, opens=sessions[_entry_key(keep)] + sessions[_entry_key(retire)],
                     co_open_sessions=count, overlap=overlap), count))
    out.sort(key=_order)
    used = set()
    kept = []
    for item in out:
        slugs = [(target["slug"], target["store"]) for target in item["targets"]]
        if used.intersection(slugs):
            continue
        used.update(slugs)
        kept.append(item)
    return kept


def _pair_key(first, second):
    low, high = sorted((first, second))
    return (low[0], low[1], high[0], high[1])


def _keep_retire(first, second, sessions):
    def rank(entry):
        return (-sessions.get(_entry_key(entry), 0), _added_day(entry) if _added_day(entry) is not None else 10 ** 9,
                entry["slug"], entry["store"])
    keep, retire = sorted((first, second), key=rank)
    return keep, retire


def _prunes(entries, rows, now, coverage):
    seen = kb_events.surfaced_slugs(kb_events.timed_rows(rows, now), now, NEVER_SURFACED_DAYS)
    today = kb_events.day_of(now)
    for entry in entries:
        if entry["type"] not in PRUNE_TYPES or entry["critical"]:
            continue
        added = _added_day(entry)
        if added is None or today - added < PRUNE_MIN_AGE_DAYS:
            continue
        if (entry["slug"], entry["store"] == "private") in seen:
            continue
        yield _candidate("prune", "never_surfaced", [_entry_key(entry)],
                         _signals(NEVER_SURFACED_DAYS, coverage, description_chars=len(entry["description"])),
                         today - added)


def _gaps(entries, rows, now, coverage, similarity):
    method = "words" if similarity is None else "embedding"
    tallies = _query_tallies(rows, now)
    seen = set()
    for reason in ("zero_result_query", "missed_open"):
        for text, item in sorted(tallies[reason].items()):
            if not _repeated(reason, item) or text in seen:
                continue
            if similarity is not None and text not in similarity.get("queries", {}):
                continue
            if any(_match(text, entry, similarity) is not None for entry in entries):
                continue
            seen.add(text)
            yield _candidate("gap", reason, [], _signals(
                ZERO_RESULT_WINDOW_DAYS, coverage, method, searches_empty=item["count"],
                query_sessions=len(item["sessions"])), item["count"], query=text)


def _order(item):
    first = item["targets"][0] if item["targets"] else {"slug": "", "store": ""}
    return (-item["_strength"], first["slug"], first["store"], item["query"])


def candidates(rows, entries, now, kinds=None, similarity=None):
    wanted = KINDS if kinds is None else tuple(kind for kind in KINDS if kind in kinds)
    ready = gate(rows, now)
    coverage = ready["coverage_days"]
    active = sorted((entry for entry in entries if entry["status"] == "active"), key=_entry_key)
    found = dict((kind, []) for kind in KINDS)

    if "shorten" in wanted:
        found["shorten"] = list(_shorten(active, coverage))
    if ready["usage_ready"]:
        keys = set(_entry_key(entry) for entry in active)
        matches = _query_matches(active, rows, now, similarity) if {"retag"} & set(wanted) else {}
        stats = _push_stats(rows, now, keys) if {"retag", "rewrite"} & set(wanted) else {}
        pushed = set(key for key, item in stats.items() if _pushed_not_opened(item))
        for item in _pushed_kinds(active, stats, coverage, matches):
            if item["kind"] in wanted:
                found[item["kind"]].append(item)
        if "retag" in wanted:
            found["retag"].extend(_query_retags(active, matches, pushed, coverage))
        if "merge" in wanted:
            found["merge"] = _merges(active, rows, now, coverage, similarity)
        if "gap" in wanted:
            found["gap"] = list(_gaps(active, rows, now, coverage, similarity))
    if "prune" in wanted and ready["prune_ready"]:
        found["prune"] = list(_prunes(active, rows, now, coverage))

    out = []
    for kind in KINDS:
        items = sorted(found[kind], key=_order)[:KIND_CAPS.get(kind, MAX_CANDIDATES_PER_KIND)]
        for item in items:
            item.pop("_strength")
        out.extend(items)
    return out
