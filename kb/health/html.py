"""kb/mnemosyne: the self-contained HTML report. Python 3.9 stdlib only.

No script, no external URL, no event handler. The refresh meta has no url, so an open tab only re-reads the same file. Every value is escaped; a level becomes a CSS class only from a fixed list.
The escape is hand-rolled so a script run from kb/health cannot pick up the stdlib html module by accident.
"""
import re

from health import health

CLASSES = ("neutral", "ok", "warn", "bad")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
PROTOCOL = re.compile(r"http", re.IGNORECASE)
REFRESH_SECONDS = 300

STYLE = """
:root { color-scheme: light dark; --bg: #fff; --fg: #1a1a1a; --line: #d0d0d0; --neutral: #6b6b6b; --ok: #1a7f37; --warn: #9a6700; --bad: #cf222e; --unknown: #6b6b6b; }
@media (prefers-color-scheme: dark) { :root { --bg: #161616; --fg: #e6e6e6; --line: #3a3a3a; --neutral: #9a9a9a; --ok: #3fb950; --warn: #d29922; --bad: #f85149; --unknown: #9a9a9a; } }
body { font: 15px/1.5 system-ui, sans-serif; background: var(--bg); color: var(--fg); max-width: 52rem; margin: 2rem auto; padding: 0 1rem; }
h1, h2, h3 { margin: 1.2rem 0 0.4rem; }
section { border: 1px solid var(--line); border-radius: 6px; padding: 0.2rem 1rem 0.8rem; margin: 1rem 0; }
table { border-collapse: collapse; margin: 0.4rem 0; }
th, td { border: 1px solid var(--line); padding: 0.2rem 0.7rem; text-align: left; }
.badge { display: inline-block; padding: 0 0.6rem; border-radius: 1rem; border: 1px solid currentColor; font-size: 0.85em; text-transform: uppercase; }
.neutral { color: var(--neutral); } .ok { color: var(--ok); } .warn { color: var(--warn); } .bad { color: var(--bad); } .unknown { color: var(--unknown); }
.muted { color: var(--neutral); }
.bars { display: flex; align-items: flex-end; gap: 2px; height: 4rem; border-bottom: 1px solid var(--line); }
.bar { flex: 1; min-height: 1px; background: var(--ok); }
.hbar { display: inline-block; height: 0.8rem; background: var(--ok); }
""".strip()


def esc(value):
    """Escape any value for HTML text or attributes. The text 'http' is written as an entity so no URL can form."""
    text = CONTROL.sub(" ", str(value))
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#x27;")
    return PROTOCOL.sub(lambda match: "&#%d;%s" % (ord(match.group(0)[0]), match.group(0)[1:]), text)


def _dict(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, (list, tuple)) else []


def _level_class(level):
    return level if isinstance(level, str) and level in CLASSES else "unknown"


def _badge(level):
    label = level if isinstance(level, str) and level else "unknown"
    return '<span class="badge %s">%s</span>' % (_level_class(level), esc(label))


def _table(rows, headers=None):
    head = "<tr>%s</tr>" % "".join("<th>%s</th>" % esc(h) for h in headers) if headers else ""
    body = "".join("<tr><th>%s</th><td>%s</td></tr>" % (esc(k), esc(v)) for k, v in rows)
    return "<table>%s%s</table>" % (head, body) if body else '<p class="muted">none</p>'


UNAVAILABLE = '<p class="muted">not available yet</p>'
MAX_BARS = 60
MAX_LIST = 500


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if value == value and abs(value) != float("inf") else None


def _str(value):
    return value if isinstance(value, str) else None


def _fmt(value, suffix=""):
    number = _num(value)
    if number is None:
        return "n/a"
    return "%s%s" % (int(number) if number == int(number) else round(number, 2), suffix)


def _percent(value):
    number = _num(value)
    return "n/a" if number is None else "%d%%" % round(number * 100)


def _card(raw, reason_text):
    card = _dict(raw)
    reasons = [r for r in _list(card.get("reasons")) if not isinstance(r, (dict, list))]
    items = []
    for reason in reasons:
        if not isinstance(reason, str):
            items.append(reason)
            continue
        sentence = reason_text.get(reason)
        items.append(sentence if isinstance(sentence, str) and sentence else health.REASON_TEXT.get(reason, reason))
    texts = "".join("<li>%s</li>" % esc(i) for i in items)
    figures = _dict(card.get("figures"))
    return '<h3>%s %s</h3>%s%s' % (
        esc(card.get("title", card.get("id", "Unknown"))), _badge(card.get("level")),
        "<ul>%s</ul>" % texts if texts else "",
        _table(figures.items()) if figures else "")


def _scalars(section, skip=()):
    return [(k, v) for k, v in _dict(section).items() if k not in skip and not isinstance(v, (dict, list))]


def _usage(raw):
    usage = _dict(raw)
    rows = _scalars(usage, ("days",))
    rows += [("searches: %s" % k, v) for k, v in _dict(usage.get("searches_by_kind")).items() if not isinstance(v, (dict, list))]
    return "<h3>Usage (%s d)</h3>%s" % (esc(usage.get("days", "?")), _table(rows))


def _pushes(raw):
    pushes = _dict(raw)
    days = esc(pushes.get("days", "?"))
    sessions = _scalars(pushes, ("days", "repush"))
    return ("<h3>Pushes (%s d)</h3>%s<h3>Reinjections after compaction (%s d)</h3>%s") % (
        days, _table(sessions), days, _table([("reinjections", pushes.get("repush", 0))]))


def _bars(raw, label):
    """One column per value, height relative to the largest. Returns None when the value is not a list of numbers."""
    if not isinstance(raw, (list, tuple)):
        return None
    values = [_num(v) for v in raw][-MAX_BARS:]
    values = [v if v is not None and v > 0 else 0 for v in values]
    top = max(values) if values else 0
    cols = "".join('<span class="bar" style="height:%d%%" title="%s"></span>' % (
        round(100 * v / top) if top else 0, esc(_fmt(v))) for v in values)
    return "<p>%s (oldest first, peak %s)</p><div class=\"bars\">%s</div>" % (esc(label), esc(_fmt(top)), cols)


def _hbars(rows):
    """Table rows of (name, count) with a width bar."""
    top = max([n for _, n in rows] or [0])
    body = "".join('<tr><th>%s</th><td>%s</td><td><span class="hbar" style="width:%dpx"></span></td></tr>' % (
        esc(name), esc(_fmt(n)), round(160 * n / top) if top else 0) for name, n in rows)
    return "<table>%s</table>" % body if body else '<p class="muted">none</p>'


def _usage30(raw):
    usage = raw if isinstance(raw, dict) else None
    if usage is None:
        return UNAVAILABLE
    parts = []
    for key, label in (("pushes_per_day", "Pushes per day"), ("searches_per_day", "Searches per day")):
        parts.append(_bars(usage.get(key), label) or "<p class=\"muted\">%s: not available yet</p>" % esc(label))
    latency = _dict(usage.get("push_latency_ms"))
    useful = _dict(usage.get("push_usefulness"))
    compliance = _dict(usage.get("search_compliance"))
    rows = [
        ("Push latency median", _fmt(latency.get("median"), " ms")),
        ("Push latency p95", _fmt(latency.get("p95"), " ms")),
        ("Push latency budget", _fmt(latency.get("budget"), " ms")),
        ("Push latency samples", _fmt(latency.get("n"))),
        ("Push usefulness", _percent(useful.get("ratio"))),
        ("Pushed entries opened within 30 min", "%s of %s" % (_fmt(useful.get("opened_30min")), _fmt(useful.get("pushed")))),
        ("Search compliance", _percent(compliance.get("ratio"))),
        ("Sessions that searched within 30 min", "%s of %s" % (_fmt(compliance.get("searched_30min")), _fmt(compliance.get("sessions_pushed")))),
        ("Searches per session", _fmt(usage.get("searches_per_session"))),
    ]
    return "".join(parts) + _table(rows)


def _top_list(raw, field, heading, private_mark):
    if not isinstance(raw, (list, tuple)):
        return "<h3>%s</h3>%s" % (esc(heading), UNAVAILABLE)
    rows = []
    for item in raw[:20]:
        entry = _dict(item)
        name = _str(entry.get(field))
        if name is None:
            continue
        mark = " (private)" if private_mark and entry.get("private") is True else ""
        rows.append((name + mark, entry.get("n")))
    return "<h3>%s</h3>%s" % (esc(heading), _table(rows) if rows else '<p class="muted">none</p>')


def _usage_section(snap, insights):
    return ('<section id="usage"><h2>Usage (30 d)</h2>%s%s%s%s%s</section>') % (
        _usage30(snap.get("usage30")),
        _top_list(insights.get("top_queries") if insights else None, "query", "Top queries", False),
        _top_list(insights.get("top_reads") if insights else None, "slug", "Top reads", True),
        _usage(snap.get("usage")), _pushes(snap.get("pushes")))


def _audit(cards):
    figures = {}
    for raw in _list(cards):
        card = _dict(raw)
        if card.get("id") == "kb-store":
            figures = _dict(card.get("figures"))
    rows = [(label, figures[key]) for label, key in health._AUDIT_LABELS if key in figures and not isinstance(figures[key], (dict, list))]
    return "<h3>Audit details</h3>%s" % (_table(rows) if rows else '<p class="muted">none</p>')


def _kb_section(snap, insights):
    kb = snap.get("kb")
    if not isinstance(kb, dict) or kb.get("available") is not True:
        body = UNAVAILABLE
    else:
        by_type = [(str(k), n) for k, v in _dict(kb.get("by_type")).items() for n in [_num(v)] if n is not None]
        weeks = _bars(kb.get("added_per_week"), "Entries added per week, last 12 weeks")
        body = _table([("Total entries", kb.get("total", "n/a")), ("Active entries", kb.get("active", "n/a"))])
        body += "<h3>By type</h3>" + _hbars(sorted(by_type))
        body += "<h3>Added per week</h3>" + (weeks or UNAVAILABLE)
        body += _table([("Added with unknown date", kb.get("added_unknown_date", "n/a")),
                        ("Never surfaced in 30 d", kb.get("never_surfaced_30d", "n/a")),
                        ("Never surfaced in 90 d", kb.get("never_surfaced_90d", "n/a"))])
    stale = insights.get("never_surfaced_90d") if insights else None
    body += "<h3>Never surfaced in 90 d</h3>"
    if not isinstance(stale, (list, tuple)):
        body += UNAVAILABLE
    else:
        names = []
        for item in stale[:MAX_LIST]:
            entry = _dict(item)
            slug = _str(entry.get("slug"))
            if slug is not None:
                names.append(slug + (" (private)" if entry.get("private") is True else ""))
        body += "<ul>%s</ul>" % "".join("<li>%s</li>" % esc(n) for n in names) if names else '<p class="muted">none</p>'
    return '<section id="kb"><h2>Knowledge base</h2>%s%s</section>' % (body, _audit(snap.get("cards")))


def _reviewer_section(snap):
    runs = snap.get("reviewer_runs")
    if not isinstance(runs, (list, tuple)):
        return '<section id="reviewer"><h2>Reviewer</h2>%s</section>' % UNAVAILABLE
    rows = []
    for item in runs[:20]:
        run = _dict(item)
        rows.append("<tr>%s</tr>" % "".join("<td>%s</td>" % esc(v) for v in (
            run.get("started", "n/a") if isinstance(run.get("started"), str) else "n/a",
            _fmt(run.get("duration_s"), " s"), _fmt(run.get("sessions")), _fmt(run.get("proposals")),
            _fmt(run.get("failed")), run.get("status", "unknown") if isinstance(run.get("status"), str) else "unknown")))
    headers = "".join("<th>%s</th>" % h for h in ("Started", "Duration", "Sessions", "Proposals", "Failed", "Result"))
    table = "<table><tr>%s</tr>%s</table>" % (headers, "".join(rows)) if rows else '<p class="muted">no runs yet</p>'
    repeats = snap.get("reviewer_repeat_failures")
    line = "<p>Sessions that failed more than once: %s</p>" % esc(_fmt(repeats)) if _num(repeats) is not None else ""
    return '<section id="reviewer"><h2>Reviewer</h2>%s%s</section>' % (table, line)


def render(snapshot, insights=None):
    """Render the snapshot as one HTML5 document. Missing keys, wrong types and extra keys never raise."""
    snap = _dict(snapshot)
    extra = insights if isinstance(insights, dict) and insights.get("version") == 1 else None
    reason_text = _dict(snap.get("reason_text"))
    cards = "".join(_card(c, reason_text) for c in _list(snap.get("cards")))
    return ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta http-equiv="refresh" content="%d">'
            '<title>Mnemosyne health</title><style>%s</style></head><body>'
            '<h1>Mnemosyne %s</h1><p class="muted">Generated %s. Terminal view: <code>kb/mnemosyne status</code></p>'
            '<section id="health"><h2>Health</h2>%s</section>%s%s%s</body></html>\n') % (
        REFRESH_SECONDS, STYLE, _badge(snap.get("level")), esc(snap.get("generated", "unknown")),
        cards, _usage_section(snap, extra), _kb_section(snap, extra), _reviewer_section(snap))
