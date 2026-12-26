"""kb/mnemosyne: the self-contained HTML report. Python 3.9 stdlib only.

One inline script (kb/health/report_marks.js, inlined verbatim), pinned by a sha256 in the CSP meta (default-src 'none', no network, no eval, no inline handler). It only tags proposals in review-marks.json; kb-learn applies the marks.
The script reads only the one application/json block (ids and hashes checked by regex here and again in the script). No external URL, no form, no event handler attribute; the only href is the favicon data: URI. The refresh meta has no url, so an open tab only re-reads the same file; it is left out when the queue has any proposal (a reload would drop the picked file, the selection, the drawer and the filter). Every value is escaped; a level becomes a CSS class only from a fixed list.
Without the script the page is the same readable HTML: the mark controls stay hidden and the kb-learn commands are shown as text.
The one URL-like text is the SVG namespace inside the icon (the inline copy and its data URI), read from docs/assets/mnemosyne.svg and checked before use.
The escape is hand-rolled so a script run from kb/health cannot pick up the stdlib html module by accident.
"""
import base64
import hashlib
import json
import os
import re
from urllib.parse import quote

from health import health

CLASSES = ("neutral", "ok", "warn", "bad")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
CONTROL_KEEP_NEWLINE = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029]")
INVISIBLE = re.compile("[\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\U000e0000-\U000e007f]")
PROTOCOL = re.compile(r"http", re.IGNORECASE)
REFRESH_SECONDS = 300
ICON_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "docs", "assets", "mnemosyne.svg")
SVG_NAMESPACE = "http://www.w3.org/2000/svg"
SCRIPT_PATH = os.path.join(os.path.dirname(os.path.realpath(__file__)), "report_marks.js")
SCRIPT_MAX_BYTES = 36864
FULL_TITLE_MIN = 48
HASH_RE = re.compile(r"[0-9a-f]{64}")
NO_MARK_FLAGS = ("leak", "judge_leak", "needs_terminal")
ICON_MAX_BYTES = 8192
REACH_WINDOWS = (("30 d", 30, "never_surfaced_30d"), ("90 d", 90, "never_surfaced_90d"))
MAX_SEGMENTS = 16
MAX_CHIPS = 8
TYPE_COLORS = 6
RUN_CLASS = {"ok": "ok", "running": "neutral", "busy": "neutral", "interrupted": "neutral",
             "time-cap": "warn", "spend-cap": "warn", "failed": "bad", "auth-failed": "bad"}
DEFAULT_FIX = "kb/mnemosyne status"
ICON_FORBIDDEN = ("href", "url(", "javascript:")
ICON_TAGS = ("svg", "rect", "polyline", "circle")
ICON_TAG = re.compile(r"<\s*/?\s*([^\s/>]*)")
ICON_HANDLER = re.compile(r"\bon[a-z]+\s*=", re.IGNORECASE)
FIX = {
    "card-error": "kb/mnemosyne status",
    "no-events": "kb/mnemosyne status",
    "hooks-json-invalid": "./install.sh",
    "hook-script-missing": "./install.sh",
    "stable-link-missing": "./install.sh",
    "selftest-failed": "kb/mnemosyne selftest",
    "selftest-slow": "kb/mnemosyne selftest",
    "push-failures": "kb/mnemosyne status",
    "push-late": "kb/mnemosyne status",
    "log-absent": "kb/mnemosyne status",
    "log-dir-unwritable": "kb/mnemosyne status",
    "log-mode-open": "kb/mnemosyne status",
    "log-stale": "kb/mnemosyne status",
    "audit-failed": "kb/audit-kb.sh",
    "audit-unavailable": "kb/audit-kb.sh",
    "audit-warnings": "kb/audit-kb.sh",
    "index-absent": "kb/search-kb.sh --rebuild-index",
    "index-unreadable": "kb/search-kb.sh --rebuild-index",
    "semantic-not-installed": "kb/setup-semantic.sh",
    "semantic-not-built": "kb/search-kb.sh --refresh-semantic",
    "semantic-status-failed": "kb/setup-semantic.sh",
    "private-absent": "kb/mnemosyne status",
    "reviewer-status-unreadable": "kb/kb-learn status",
    "no-token": "kb/kb-learn status",
    "reviewer-never-run": "kb/kb-learn status",
    "reviewer-failed": "kb/kb-learn status",
    "reviewer-auth-failed": "kb/kb-learn status",
    "reviewer-time-cap": "kb/kb-learn status",
    "reviewer-spend-cap": "kb/kb-learn status",
    "reviewer-busy": "kb/kb-learn status",
    "reviewer-interrupted": "kb/kb-learn status",
    "reviewer-result-unknown": "kb/kb-learn status",
    "reviewer-failures": "kb/kb-learn status",
    "reviewer-failures-repeated": "kb/kb-learn status",
    "reviewer-failed-permanently": "kb/kb-learn status",
    "reviewer-overdue": "kb/kb-learn status",
    "reviewer-stale": "kb/kb-learn status",
    "token-unknown": "kb/kb-learn token status",
    "token-expiring": "kb/kb-learn token status",
    "token-no-meta": "kb/kb-learn token status",
    "token-expired": "kb/kb-learn token status",
    "token-meta-unreadable": "kb/kb-learn token status",
    "no-scheduler": "kb/kb-learn schedule status",
    "schedule-unknown": "kb/kb-learn schedule status",
    "schedule-not-loaded": "kb/kb-learn schedule status",
    "state-dir-mismatch": "kb/kb-learn schedule status",
    "backup-not-tracked": "kb/mnemosyne status",
    "backup-uncommitted": "git status",
    "backup-unpushed": "git status",
    "sync-install-needed": "up",
    "sync-diverged": "kb/mnemosyne sync --dry-run",
    "sync-failing": "kb/mnemosyne sync --force --json",
    "sync-never": "kb/mnemosyne sync --force",
    "sync-stuck": "kb/mnemosyne sync --dry-run",
    "in-progress": "kb/mnemosyne sync --dry-run",
}

STYLE = """
:root { color-scheme: light dark; --bg: #f3f1ec; --card: #fffefb; --fg: #22211e; --line: #e4dfd5; --soft: #eeebe5; --neutral: #8f8a80; --ok: #2e8a4b; --warn: #b7791f; --bad: #cf222e; --unknown: #8f8a80; --accent: #3b6fb6; }
@media (prefers-color-scheme: dark) { :root { --bg: #161616; --card: #1f1f1f; --fg: #e6e6e6; --line: #333; --soft: #2a2a2a; --neutral: #9a9a9a; --ok: #3fb950; --warn: #d29922; --bad: #f85149; --unknown: #9a9a9a; --accent: #6ea0e8; } }
body { font: 16.5px/1.5 system-ui, sans-serif; background: var(--bg); color: var(--fg); max-width: 1600px; margin: 1.5rem auto; padding: 0 1.5rem; }
header { display: flex; align-items: center; gap: 0.7rem; }
header .icon svg { display: block; width: 28px; height: 28px; }
header .title { flex: 1; }
h1 { margin: 0; font-size: 1.4rem; line-height: 1.2; }
h2 { margin: 1.6rem 0 0.5rem; font-size: 0.75rem; letter-spacing: 0.08em; text-transform: uppercase; color: var(--neutral); }
h3 { margin: 0.9rem 0 0.4rem; font-size: 0.95rem; }
section { margin: 0; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 1rem 1.25rem; margin: 0.8rem 0; }
.card h3:first-child { margin-top: 0; }
.edge { border-left: 4px solid var(--neutral); }
.edge.warn { border-left-color: var(--warn); } .edge.bad { border-left-color: var(--bad); }
.strip { display: flex; gap: 3px; margin: 0.8rem 0; }
.seg { flex: 1; height: 6px; border-radius: 3px; background: currentColor; }
table { border-collapse: collapse; width: 100%; margin: 0.3rem 0; }
th, td { padding: 0.25rem 0.6rem; text-align: left; border-bottom: 1px solid var(--line); }
tr:nth-child(even) td, tr:nth-child(even) th { background: var(--soft); }
.badge { display: inline-block; padding: 0 0.6rem; border-radius: 1rem; border: 1px solid currentColor; font-size: 0.75em; font-weight: 600; text-transform: uppercase; white-space: nowrap; }
.neutral { color: var(--neutral); } .ok { color: var(--ok); } .warn { color: var(--warn); } .bad { color: var(--bad); } .unknown { color: var(--unknown); }
.muted { color: var(--neutral); }
.tag { display: inline-block; padding: 0 0.4rem; border-radius: 4px; background: var(--soft); color: var(--neutral); font-size: 0.75em; }
.chips { display: flex; flex-wrap: wrap; gap: 0.3rem; margin: 0.4rem 0; }
.chip { padding: 0 0.5rem; border-radius: 1rem; background: var(--soft); font-size: 0.8em; }
.row { display: flex; align-items: center; gap: 0.5rem; }
.row .grow { flex: 1; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(18rem, 1fr)); gap: 0.8rem; }
.grid .tile { margin: 0; }
.healthy { display: grid; grid-template-columns: repeat(auto-fill, minmax(22rem, 1fr)); gap: 0.4rem 1.5rem; }
.healthy span.dot { display: inline-block; width: 0.55rem; height: 0.55rem; border-radius: 50%; background: currentColor; margin-right: 0.4rem; }
.k { font-size: 0.75em; letter-spacing: 0.05em; text-transform: uppercase; color: var(--neutral); }
.v { font-size: 1.5rem; font-weight: 600; line-height: 1.2; }
.gauge { height: 6px; border-radius: 3px; background: var(--soft); margin: 0.4rem 0; overflow: hidden; }
.gauge span { display: block; height: 100%; background: currentColor; }
.bars { display: flex; align-items: flex-end; gap: 2px; height: 4rem; border-bottom: 1px solid var(--line); }
.bar { flex: 1; min-height: 1px; background: var(--ok); }
.axis { display: flex; justify-content: space-between; font-size: 0.75em; color: var(--neutral); }
.stack { display: flex; height: 0.8rem; border-radius: 4px; overflow: hidden; background: var(--soft); }
.stack span { display: block; height: 100%; background: currentColor; }
.t0 { color: #3b6fb6; } .t1 { color: #2e8a4b; } .t2 { color: #b7791f; } .t3 { color: #8e5bb5; } .t4 { color: #c2527a; } .t5 { color: #8f8a80; }
.legend { display: flex; flex-wrap: wrap; gap: 0.2rem 1rem; font-size: 0.8em; margin: 0.3rem 0; }
.legend span::before { content: ""; display: inline-block; width: 0.6rem; height: 0.6rem; border-radius: 2px; background: currentColor; margin-right: 0.3rem; }
.legend b { color: var(--fg); font-weight: normal; }
.hbar { display: block; height: 0.5rem; border-radius: 3px; background: var(--accent); }
.timeline { display: flex; gap: 3px; margin: 0.4rem 0; }
.blk { flex: 1; height: 1.2rem; border-radius: 3px; background: currentColor; }
.diff { font: 0.85em/1.35 ui-monospace, monospace; white-space: pre-wrap; margin: 0.3rem 0; padding: 0.3rem 0.5rem; border: 1px solid var(--line); border-radius: 6px; }
.diff .add { color: var(--ok); } .diff .del { color: var(--bad); } .diff .hdr { font-weight: bold; }
code { font: 0.9em ui-monospace, monospace; }
[hidden] { display: none !important; }
.tabs { position: relative; }
.master-detail { margin: 0.4rem 0; }
.master-detail > * { min-width: 0; }
.proposal-list { list-style: none; margin: 0; padding: 0; }
.proposal-list li label.pick { display: block; padding: 0.4rem 0.6rem; cursor: pointer; overflow-wrap: anywhere; }
.proposal-filter { display: flex; flex-wrap: wrap; gap: 0.3rem 1rem; margin: 0.6rem 0; }
.proposal-filter label { padding: 0.3rem 0.6rem; cursor: pointer; }
.proposal-details { overflow-wrap: anywhere; }
.js .master-detail { display: grid; grid-template-columns: minmax(0, 1fr); gap: 1rem; align-items: stretch; position: relative; height: var(--md-h, calc(100vh - 18rem)); }
.js .proposal-list { overscroll-behavior: contain; height: 100%; min-height: 0; overflow: auto; border: 1px solid var(--line); border-radius: 8px; background: var(--card); }
.js .master-detail:not(.drawer-open) .proposal-list { display: none; }
@media (min-width: 60rem) { .js .master-detail.drawer-open { grid-template-columns: minmax(280px, 360px) minmax(0, 1fr); } }
@media (max-width: 59.99rem) { .js .master-detail.drawer-open .proposal-list { position: absolute; z-index: 5; left: 0; top: 0; bottom: 0; width: min(360px, 92%); box-shadow: 0 6px 28px rgba(0, 0, 0, 0.4); } }
.js .proposal-details { overscroll-behavior: contain; height: 100%; min-height: 0; overflow-x: hidden; overflow-y: auto; }
.js .proposal-head { position: sticky; top: 0; z-index: 1; }
.proposal-head { display: flex; flex-wrap: wrap; align-items: center; gap: 0.4rem 1.5rem; margin: -1.5rem -2rem 1.2rem; padding: 1.1rem 2rem 0.9rem; background: var(--card); border-bottom: 1px solid var(--line); border-radius: 12px 12px 0 0; }
.proposal-head h3 { flex: 1 1 22rem; margin: 0; font-size: 1.45rem; line-height: 1.3; }
.js .proposal-head h3 { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; }
.full-title { display: none; margin: 0 0 0.8rem; font-weight: 600; overflow-wrap: anywhere; }
.js .full-title { display: block; }
.proposal-head .mark-row { flex: 0 0 auto; margin: 0; }
.proposal-head .not-markable { flex: 1 1 100%; margin: 0; }
.proposals-bar { font-size: 0.85em; margin: 0.2rem 0; }
.focus-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 0.3rem 1rem; margin: 0.3rem 0; }
.focus-nav { display: flex; flex-wrap: wrap; align-items: center; gap: 0.4rem 0.5rem; }
.focus-nav button { font: inherit; padding: 0.3rem 0.9rem; border-radius: 8px; border: 1px solid var(--line); background: var(--soft); color: inherit; cursor: pointer; }
.focus-nav button.primary { background: var(--accent); color: #fff; border-color: var(--accent); }
.focus-nav button[aria-expanded=true] { border-color: var(--accent); box-shadow: inset 0 0 0 1px var(--accent); }
.focus-nav progress { width: 5rem; height: 0.7rem; accent-color: var(--accent); }
.focus-nav button kbd { color: inherit; opacity: 0.75; }
.proposals-bar .proposal-filter, .focus-bar .proposal-filter { margin: 0; gap: 0.2rem 0.5rem; }
.focus-bar .proposal-filter label { padding: 0.3rem 0.4rem; }
.js #proposals h2 { display: none; }
#proposals h2 { margin: 0.3rem 0; }
kbd { font: 0.75em ui-monospace, monospace; padding: 0 0.35rem; margin-left: 0.4rem; border: 1px solid var(--line); border-radius: 4px; background: var(--soft); color: var(--neutral); }
.proposal { padding: 1.5rem 2rem; font-size: 1.15rem; line-height: 1.6; overflow-wrap: anywhere; }
.proposal p { margin: 0.7rem 0; }
.proposal .diff { font-size: 1.05rem; line-height: 1.5; margin: 0.4rem 0; padding: 0.6rem 0.8rem; overflow-wrap: anywhere; }
.proposal li { margin: 0.6rem 0; }
.proposal table { width: auto; min-width: 18rem; }
.proposal-list li { display: flex; flex-wrap: nowrap; align-items: center; gap: 0 0.4rem; border-bottom: 1px solid var(--line); border-left: 3px solid transparent; font-size: 0.9em; }
.proposal-list li > label.pick { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; flex: 1 1 0; min-width: 0; padding: 0.2rem 0.4rem; border-bottom: 0; line-height: 1.25; }
.proposal-list li .list-marks, .proposal-list li .mark-state, .proposal-list li .list-marker { flex: 0 0 auto; font-size: 0.75em; }
.proposal-list li .list-marks { flex-direction: column; gap: 0; }
.proposal-list li.selected, .proposal-list li:has(input[type=radio]:checked) { background: var(--soft); border-left-color: var(--accent); }
.proposal-list li[data-mark=accept] { border-left-color: var(--ok); background: color-mix(in srgb, var(--ok) 14%, var(--card)); }
.proposal-list li[data-mark=reject] { border-left-color: var(--bad); background: color-mix(in srgb, var(--bad) 14%, var(--card)); }
.list-marks { display: inline-flex; gap: 0.5rem; font-size: 0.85em; }
.list-marks label { cursor: pointer; white-space: nowrap; }
.list-marker { color: var(--neutral); font-size: 0.8em; padding-right: 0.5rem; }
.proposal-empty { color: var(--neutral); padding: 1rem; }
:root { --footer-h: 0rem; }
body.has-marks { --footer-h: 4.5rem; }
.js .master-detail { margin-bottom: 0; }
.js body { margin-bottom: 0; }
.proposal-list .mark-state { display: none; }
.js .marks-bar { margin-top: 0; }
.not-markable { color: var(--neutral); font-size: 0.9em; margin: 0.6rem 0; }
.page-msg { margin: 0.6rem 0; padding: 0.5rem 0.8rem; border: 1px solid var(--line); border-radius: 6px; background: var(--soft); color: var(--warn, var(--neutral)); }
.js #page-msg { display: none; }
.js #page-msg.error { display: block; color: var(--bad, var(--warn, inherit)); }
.js .proposal { display: none; }
.js .proposal.selected { display: block; margin: 0; min-height: 100%; box-sizing: border-box; }
pre { overflow: auto; white-space: pre; max-width: 100%; }
.diff-split { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 1rem; }
@media (max-width: 40rem) { .diff-split { grid-template-columns: minmax(0, 1fr); } }
.diff-split .diff { margin: 0.3rem 0; min-width: 0; }
.diff-before::before, .diff-after::before { display: block; font: 0.75rem system-ui, sans-serif; color: var(--neutral); text-transform: uppercase; letter-spacing: 0.05em; }
.diff-before::before { content: "before"; }
.diff-after::before { content: "after"; }
.mark-row { display: flex; flex-wrap: wrap; align-items: center; gap: 0.6rem; margin: 0.6rem 0; }
.mark-row label { display: inline-block; padding: 0.55rem 1.3rem; border: 1px solid var(--line); border-radius: 8px; background: var(--soft); cursor: pointer; font-weight: 600; font-size: 1.1rem; }
.mark-row label input { width: 1.2rem; height: 1.2rem; vertical-align: -0.2rem; }
.mark-row input, .proposal-list input, .proposal-filter input { margin-right: 0.4rem; }
.mark-state { color: var(--neutral); font-size: 0.85em; }
.marks-bar { display: none; position: sticky; bottom: 0; z-index: 10; flex-wrap: wrap; align-items: center; gap: 0.5rem 0.8rem; background: var(--card); border-top: 2px solid var(--line); padding: 0.3rem 1rem; margin-top: 0.5rem; }
#tab-proposals:checked ~ .marks-bar { display: flex; }
@media (max-width: 39.99rem) { .marks-bar { position: static; } }
.marks-bar button { font: inherit; padding: 0.15rem 0.8rem; border-radius: 6px; border: 1px solid var(--line); background: var(--soft); color: inherit; cursor: pointer; }
.marks-bar button.primary { background: var(--accent); color: #fff; border-color: var(--accent); }
.marks-bar p, .marks-bar #marks-fallback { flex-basis: 100%; margin: 0; font-size: 0.75em; color: var(--neutral); }
.tab-input { position: absolute; opacity: 0; width: 1px; height: 1px; margin: 0; pointer-events: none; }
.tab-bar { display: flex; flex-wrap: wrap; gap: 0.3rem; border-bottom: 2px solid var(--line); margin: 0.8rem 0 1rem; }
.tab { padding: 0.55rem 1.1rem; cursor: pointer; user-select: none; border: 1px solid transparent; border-bottom: none; border-radius: 8px 8px 0 0; color: var(--neutral); font-weight: 600; }
.tab:hover { background: var(--soft); color: var(--fg); }
.tab kbd { margin: 0 0.3rem 0 0; }
.tab .count { font-weight: 400; }
.panel { display: none; }
#tab-health:checked ~ main #health, #tab-usage:checked ~ main #usage, #tab-kb:checked ~ main #kb, #tab-reviewer:checked ~ main #reviewer, #tab-proposals:checked ~ main #proposals { display: block; }
#tab-health:checked ~ .tab-bar label[for=tab-health], #tab-usage:checked ~ .tab-bar label[for=tab-usage], #tab-kb:checked ~ .tab-bar label[for=tab-kb], #tab-reviewer:checked ~ .tab-bar label[for=tab-reviewer], #tab-proposals:checked ~ .tab-bar label[for=tab-proposals] { background: var(--card); color: var(--fg); border-color: var(--line); box-shadow: 0 2px 0 var(--card), 0 3px 0 var(--accent); }
#tab-health:focus-visible ~ .tab-bar label[for=tab-health], #tab-usage:focus-visible ~ .tab-bar label[for=tab-usage], #tab-kb:focus-visible ~ .tab-bar label[for=tab-kb], #tab-reviewer:focus-visible ~ .tab-bar label[for=tab-reviewer], #tab-proposals:focus-visible ~ .tab-bar label[for=tab-proposals] { outline: 3px solid var(--accent); outline-offset: 2px; }
@media (max-width: 34rem) { .grid, .healthy { grid-template-columns: 1fr; } }
""".strip()


def esc(value, keep_newlines=False):
    """Escape any value for HTML text or attributes. Control characters become spaces (newlines stay when asked), bidi and zero-width characters are dropped. The text 'http' is written as an entity so no URL can form."""
    text = INVISIBLE.sub("", (CONTROL_KEEP_NEWLINE if keep_newlines else CONTROL).sub(" ", str(value)))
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
    return "n/a" if number is None else "%d%%" % _share(number, 1)


_icon_cache = []


def _icon():
    """The icon SVG markup, or '' when the asset is unreadable or not a plain SVG. Never raises."""
    if _icon_cache:
        return _icon_cache[0]
    svg = ""
    try:
        with open(ICON_PATH, "r", encoding="utf-8") as handle:
            text = handle.read(ICON_MAX_BYTES + 1).strip()
        plain = len(text) <= ICON_MAX_BYTES and text.startswith("<svg") and text.endswith("</svg>")
        lowered = text.lower()
        tags_ok = all(name.lower() in ICON_TAGS for name in ICON_TAG.findall(text))
        clean = tags_ok and not any(bad in lowered for bad in ICON_FORBIDDEN) and not ICON_HANDLER.search(text)
        namespace_only = text.lower().count("http") == 1 and SVG_NAMESPACE in text
        svg = text if plain and clean and namespace_only and not CONTROL.search(text) else ""
    except (OSError, UnicodeError):
        svg = ""
    _icon_cache.append(svg)
    return svg


def icon_link():
    """The favicon link tag with the URL-encoded SVG, or ''."""
    svg = _icon()
    return '<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%s">' % quote(svg, safe="") if svg else ""


def icon_inline():
    """The icon SVG in a 28 px wrapper, or ''."""
    svg = _icon()
    return '<span class="icon">%s</span>' % svg if svg else ""


def _share(number, top):
    """The whole percent of number in top, clamped to 0..100. A huge, infinite or negative figure never raises."""
    if not top or top < 0 or number <= 0:
        return 0
    try:
        ratio = number / top
    except OverflowError:
        return 100 if number >= top else 0
    if ratio != ratio:
        return 0
    return round(100 * min(ratio, 1))


def _total(values):
    """The sum of the values; infinity when a huge int and a float cannot be added."""
    try:
        return sum(values)
    except OverflowError:
        return float("inf")


def _pct(value, whole=1.0):
    number, top = _num(value), _num(whole)
    if number is None or not top:
        return 0
    return _share(number, top)


def _gauge(value, whole=1.0, level="ok"):
    return '<div class="gauge %s"><span style="width:%d%%"></span></div>' % (_level_class(level), _pct(value, whole))


def _tile(label, value, sub="", gauge=""):
    return '<div class="card tile"><div class="k">%s</div><div class="v">%s</div>%s%s</div>' % (
        esc(label), esc(value), gauge, '<div class="muted">%s</div>' % esc(sub) if sub else "")


def _chips(figures):
    chips = ["%s: %s" % (k, v) for k, v in list(_dict(figures).items())[:MAX_CHIPS] if not isinstance(v, (dict, list))]
    return '<div class="chips">%s</div>' % "".join('<span class="chip">%s</span>' % esc(c) for c in chips) if chips else ""


def _reason_sentences(card, reason_text):
    sentences = []
    for reason in _list(card.get("reasons")):
        if isinstance(reason, (dict, list)):
            continue
        if not isinstance(reason, str):
            sentences.append(reason)
            continue
        sentence = reason_text.get(reason)
        sentences.append(sentence if isinstance(sentence, str) and sentence else health.REASON_TEXT.get(reason, reason))
    return sentences


def _fix_line(card):
    fix = DEFAULT_FIX
    for reason in _list(card.get("reasons")):
        if isinstance(reason, str) and reason in FIX:
            fix = FIX[reason]
            break
    return '<p>Fix: <code>%s</code></p>' % esc(fix)


def _attention_card(card, reason_text):
    sentences = _reason_sentences(card, reason_text)
    texts = "".join("<li>%s</li>" % esc(i) for i in sentences)
    return '<div class="card edge %s"><div class="row"><h3 class="grow">%s</h3>%s</div>%s%s%s</div>' % (
        _level_class(card.get("level")), esc(card.get("title", card.get("id", "Unknown"))), _badge(card.get("level")),
        "<ul>%s</ul>" % texts if texts else "", _chips(card.get("figures")), _fix_line(card))


def _healthy_cell(card, reason_text):
    figures = [v for v in _dict(card.get("figures")).values() if not isinstance(v, (dict, list))]
    sentences = _reason_sentences(card, reason_text)
    note = "; ".join(str(x) for x in sentences) if sentences else (figures[0] if figures else "")
    return '<div><span class="dot %s"></span>%s <span class="muted">%s</span></div>' % (
        _level_class(card.get("level")), esc(card.get("title", card.get("id", "Unknown"))), esc(note))


def _health_section(snap, reason_text):
    cards = [_dict(c) for c in _list(snap.get("cards"))]
    needs = [c for c in cards if c.get("level") in ("warn", "bad")]
    rest = [c for c in cards if c.get("level") not in ("warn", "bad")]
    counts = []
    for level, label in (("bad", "bad"), ("warn", "warn"), ("ok", "ok"), ("neutral", "off")):
        total = sum(1 for c in cards if c.get("level") == level)
        if total:
            counts.append('<span class="badge %s">%d %s</span>' % (level, total, label))
    summary = '<div class="card"><div class="row"><strong class="grow">%s</strong>%s</div></div>' % (
        esc("%d of %d cards need attention" % (len(needs), len(cards))), "".join(counts))
    body = summary
    if needs:
        body += "<h3>Needs attention</h3>" + "".join(_attention_card(c, reason_text) for c in needs)
    if rest:
        body += '<h3>Healthy</h3><div class="card healthy">%s</div>' % "".join(_healthy_cell(c, reason_text) for c in rest)
    return '<section id="health" class="panel"><h2>Health</h2>%s</section>' % body


def _scalars(section, skip=()):
    return [(k, v) for k, v in _dict(section).items() if k not in skip and not isinstance(v, (dict, list))]


def _activity(usage):
    parts = [("search with results", "ok", _num(usage.get("search_hits"))), ("empty search", "warn", _num(usage.get("search_empty"))),
             ("opens", "neutral", _num(usage.get("opens")))]
    parts = [(label, level, n if n is not None and n > 0 else 0) for label, level, n in parts]
    total = _total(n for _, _, n in parts)
    segments = "".join('<span class="%s" style="width:%d%%"></span>' % (level, _share(n, total)) for _, level, n in parts if total and n)
    legend = "".join('<span class="%s"><b>%s %s</b></span>' % (level, esc(label), esc(_fmt(n))) for label, level, n in parts)
    return '<div class="stack">%s</div><div class="legend">%s</div>' % (segments, legend)


def _usage(raw):
    usage = _dict(raw)
    rows = _scalars(usage, ("days",))
    rows += [("searches: %s" % k, v) for k, v in _dict(usage.get("searches_by_kind")).items() if not isinstance(v, (dict, list))]
    return '<div class="card"><h3>Usage (%s d)</h3>%s%s</div>' % (esc(usage.get("days", "?")), _activity(usage), _table(rows))


def _pushes(raw):
    pushes = _dict(raw)
    days = esc(pushes.get("days", "?"))
    sessions = _scalars(pushes, ("days", "repush"))
    return ('<div class="card"><h3>Pushes (%s d)</h3>%s<h3>Reinjections after compaction (%s d)</h3>%s</div>') % (
        days, _table(sessions), days, _table([("reinjections", pushes.get("repush", 0))]))


def _bars(raw, label, span=("oldest", "newest")):
    """One column per value, height relative to the largest. Returns None when the value is not a list of numbers."""
    if not isinstance(raw, (list, tuple)):
        return None
    values = [_num(v) for v in raw][-MAX_BARS:]
    values = [v if v is not None and v > 0 else 0 for v in values]
    top = max(values) if values else 0
    cols = "".join('<span class="bar" style="height:%d%%" title="%s"></span>' % (
        _share(v, top), esc(_fmt(v))) for v in values)
    return '<div class="card"><p>%s (oldest first, peak %s)</p><div class="bars">%s</div><div class="axis"><span>%s</span><span>%s</span></div></div>' % (
        esc(label), esc(_fmt(top)), cols, esc(span[0]), esc(span[1]))


def _hbars(rows):
    """Rows of (name, count) with a width bar."""
    rows = [(name, max(n, 0)) for name, n in rows]
    top = max([n for _, n in rows] or [0])
    body = "".join('<tr><th>%s</th><td>%s</td><td><span class="hbar" style="width:%d%%"></span></td></tr>' % (
        esc(name), esc(_fmt(n)), _share(n, top)) for name, n in rows)
    return "<table>%s</table>" % body if body else '<p class="muted">none</p>'


def _usage30(raw):
    usage = raw if isinstance(raw, dict) else None
    if usage is None:
        return UNAVAILABLE
    latency = _dict(usage.get("push_latency_ms"))
    useful = _dict(usage.get("push_usefulness"))
    compliance = _dict(usage.get("search_compliance"))
    median, budget = _num(latency.get("median")), _num(latency.get("budget"))
    ratio = median / budget if median is not None and budget else None
    latency_level = "neutral" if ratio is None else "ok" if ratio <= 0.7 else "warn" if ratio <= 1 else "bad"
    tiles = "".join((
        _tile("Push latency median", _fmt(latency.get("median"), " ms"),
              "p95 %s, budget %s, %s samples" % (_fmt(latency.get("p95"), " ms"), _fmt(latency.get("budget"), " ms"), _fmt(latency.get("n"))),
              _gauge(median, budget, latency_level)),
        _tile("Push usefulness", _percent(useful.get("ratio")),
              "%s of %s pushed entries opened within 30 min" % (_fmt(useful.get("opened_30min")), _fmt(useful.get("pushed"))),
              _gauge(useful.get("ratio"))),
        _tile("Search compliance", _percent(compliance.get("ratio")),
              "%s of %s sessions searched within 30 min" % (_fmt(compliance.get("searched_30min")), _fmt(compliance.get("sessions_pushed"))),
              _gauge(compliance.get("ratio"))),
        _tile("Searches per session", _fmt(usage.get("searches_per_session")), "", _gauge(usage.get("searches_per_session"), 5))))
    parts = ['<div class="grid">%s</div>' % tiles]
    for key, label in (("pushes_per_day", "Pushes per day"), ("searches_per_day", "Searches per day")):
        parts.append(_bars(usage.get(key), label, ("30 d ago", "today")) or "<p class=\"muted\">%s: not available yet</p>" % esc(label))
    return "".join(parts)


def _top_list(raw, field, heading, private_mark):
    if not isinstance(raw, (list, tuple)):
        return "<h3>%s</h3>%s" % (esc(heading), UNAVAILABLE)
    rows = []
    for item in raw[:20]:
        entry = _dict(item)
        name = _str(entry.get(field))
        if name is None:
            continue
        count = _num(entry.get("n"))
        rows.append((name, entry.get("private") is True and private_mark, count if count is not None and count > 0 else 0, _fmt(entry.get("n"))))
    top = max([r[2] for r in rows] or [0])
    body = "".join('<tr><td>%s%s</td><td>%s</td><td><span class="hbar" style="width:%d%%"></span></td></tr>' % (
        esc(name), ' <span class="tag">private</span>' if private else "", esc(shown), _share(n, top))
        for name, private, n, shown in rows)
    return '<h3>%s</h3><div class="card">%s</div>' % (esc(heading), "<table>%s</table>" % body if body else '<p class="muted">none</p>')


def _usage_section(snap, insights):
    return ('<section id="usage" class="panel"><h2>Usage (30 d)</h2>%s%s%s%s%s</section>') % (
        _usage30(snap.get("usage30")),
        _top_list(insights.get("top_queries") if insights else None, "query", "Top queries", False),
        _top_list(insights.get("top_reads") if insights else None, "slug", "Top reads", True),
        _usage(snap.get("usage")), _pushes(snap.get("pushes")))


def _quality(cards):
    figures = {}
    for raw in _list(cards):
        card = _dict(raw)
        if card.get("id") == "kb-store":
            figures = _dict(card.get("figures"))
    rows = []
    for label, key in health._AUDIT_LABELS:
        value = figures.get(key)
        if key not in figures or isinstance(value, (dict, list)):
            continue
        rows.append('<tr><td><span class="%s">%s</span> %s</td><td>%s</td></tr>' % (
            "ok" if value == 0 else "warn", "&#10003;" if value == 0 else "&#9679;", esc(label), esc(value)))
    return '<h3>Quality</h3><div class="card">%s</div>' % ("<table>%s</table>" % "".join(rows) if rows else '<p class="muted">none</p>')


def _reach(kb, insights):
    coverage = _num(kb.get("log_coverage_days"))
    rows = []
    for label, window, key in REACH_WINDOWS:
        covered = coverage is not None and coverage >= window
        rows.append(("Never surfaced in %s" % label, kb.get(key, "n/a") if covered else "n/a"))
    body = _table(rows)
    if coverage is None:
        body += '<p class="muted">The events log coverage is unknown, so reach shows n/a.</p>'
    elif coverage < REACH_WINDOWS[-1][1]:
        body += '<p class="muted">The events log covers %s days, so reach shows n/a until it covers the whole window (%s days).</p>' % (
            esc(_fmt(coverage)), esc(_fmt(REACH_WINDOWS[-1][1])))
    stale = insights.get("never_surfaced_90d") if insights else None
    if coverage is None or coverage < REACH_WINDOWS[-1][1]:
        return '<h3>Reach</h3><div class="card">%s</div>' % body
    body += "<h3>Never surfaced in 90 d</h3>"
    if not isinstance(stale, (list, tuple)):
        body += UNAVAILABLE
    else:
        names = []
        for item in stale[:MAX_LIST]:
            entry = _dict(item)
            slug = _str(entry.get("slug"))
            if slug is not None:
                names.append(esc(slug) + (' <span class="tag">private</span>' if entry.get("private") is True else ""))
        body += "<ul>%s</ul>" % "".join("<li>%s</li>" % n for n in names) if names else '<p class="muted">none</p>'
    return '<h3>Reach</h3><div class="card">%s</div>' % body


def _kb_section(snap, insights):
    kb = snap.get("kb")
    if not isinstance(kb, dict) or kb.get("available") is not True:
        body = UNAVAILABLE
    else:
        by_type = [(str(k), n) for k, v in _dict(kb.get("by_type")).items() for n in [_num(v)] if n is not None]
        total = _total(n for _, n in by_type if n > 0)
        by_type = sorted(by_type)
        weeks = _bars(kb.get("added_per_week"), "Entries added per week, last 12 weeks", ("12 weeks ago", "this week"))
        body = '<div class="grid">%s%s</div>' % (
            _tile("Total entries", _fmt(kb.get("total")), "%s without a date" % _fmt(kb.get("added_unknown_date"))),
            _tile("Active entries", _fmt(kb.get("active")), "", _gauge(kb.get("active"), kb.get("total"))))
        stack = "".join('<span class="t%d" style="width:%d%%"></span>' % (i % TYPE_COLORS, _share(n, total))
                        for i, (_, n) in enumerate(by_type) if total and n > 0)
        legend = "".join('<span class="t%d"><b>%s %s</b></span>' % (i % TYPE_COLORS, esc(k), esc(_fmt(n))) for i, (k, n) in enumerate(by_type))
        body += '<h3>By type</h3><div class="card"><div class="stack">%s</div><div class="legend">%s</div>%s</div>' % (stack, legend, _hbars(by_type))
        body += "<h3>Added per week</h3>" + (weeks or UNAVAILABLE)
        body += _reach(kb, insights)
    return '<section id="kb" class="panel"><h2>Knowledge base</h2>%s%s</section>' % (body, _quality(snap.get("cards")))


def _token_days(cards):
    for raw in _list(cards):
        card = _dict(raw)
        if card.get("id") == "reviewer-token":
            return _num(_dict(card.get("figures")).get("days_left"))
    return None


def _reviewer_section(snap, queue=None):
    runs = snap.get("reviewer_runs")
    if not isinstance(runs, (list, tuple)):
        return '<section id="reviewer" class="panel"><h2>Reviewer</h2>%s</section>' % UNAVAILABLE
    items = [_dict(r) for r in runs[:20]]
    rows, blocks = [], []
    for run in items:
        status = run.get("status") if isinstance(run.get("status"), str) else "unknown"
        started = run.get("started") if isinstance(run.get("started"), str) else "n/a"
        level = RUN_CLASS.get(status, "unknown")
        blocks.append('<span class="blk %s" title="%s"></span>' % (level, esc("%s %s" % (started, status))))
        rows.append("<tr>%s<td>%s</td></tr>" % ("".join("<td>%s</td>" % esc(v) for v in (
            started, _fmt(run.get("duration_s"), " s"), _fmt(run.get("sessions")), _fmt(run.get("proposals")), _fmt(run.get("failed")))),
            '<span class="badge %s">%s</span>' % (level, esc(status))))
    last = items[0] if items else {}
    days = _token_days(snap.get("cards"))
    waiting = _num(_dict(queue).get("waiting"))
    tiles = '<div class="grid">%s%s%s</div>' % (
        _tile("Last run", last.get("started") if isinstance(last.get("started"), str) else "none", last.get("status") if isinstance(last.get("status"), str) else ""),
        _tile("Token days left", _fmt(days), "", _gauge(days, 30, "ok" if days is not None and days > 7 else "warn")),
        _tile("Proposals waiting", _fmt(waiting)))
    headers = "".join("<th>%s</th>" % h for h in ("Started", "Duration", "Sessions", "Proposals", "Failed", "Result"))
    table = "<table><tr>%s</tr>%s</table>" % (headers, "".join(rows)) if rows else '<p class="muted">no runs yet</p>'
    timeline = '<div class="timeline">%s</div>' % "".join(blocks) if blocks else ""
    repeats = snap.get("reviewer_repeat_failures")
    line = "<p>Sessions that failed more than once: %s</p>" % esc(_fmt(repeats)) if _num(repeats) is not None else ""
    return '<section id="reviewer" class="panel"><h2>Reviewer</h2>%s<div class="card"><h3>Last 20 runs (newest first)</h3>%s%s%s</div></section>' % (tiles, timeline, table, line)


ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,7}-[1-9][0-9]{0,5}$")
MAX_ITEMS = 100
MAX_DIFF_LINES = 200
MAX_LINE = 160
MAX_QUOTES = 5
MAX_FIELDS = 20
KINDS = ("new", "update", "shorten", "retag", "rewrite", "merge", "prune", "gap")
FLAG_WORDS = (("needs_terminal", "needs terminal"), ("leak", "leak?"), ("judge_leak", "judge leak?"),
              ("dup_suspect", "possible duplicate"), ("entry_changed", "entry changed since proposal"),
              ("new_tag", "new tag"), ("mark_stale", "marked, but changed since"))


def _text(value, limit=2000):
    return value[:limit] if isinstance(value, str) else ""


HUNK_RE = re.compile(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")


def _header_flags(lines):
    """One flag per line: True for a file header (`---`, `+++`, `rename `, `@@`) found outside a hunk.

    The hunk counts say how many lines are content, so a removed `----` or an added `+++ x` inside a hunk stays content.
    An upkeep diff joins several file diffs, so headers can appear again after a hunk.
    A malformed `@@` line gives no length: every following `-`, `+`, space or backslash line is content, and any other line ends it.
    """
    flags = []
    old = new = 0
    blind = False
    for line in lines:
        text = line if isinstance(line, str) else ""
        in_hunk = blind or old > 0 or new > 0
        if in_hunk and text[:1] in ("-", "+", " ", "\\", ""):
            if text[:1] == "-":
                old -= 1
            elif text[:1] == "+":
                new -= 1
            elif text[:1] != "\\":
                old -= 1
                new -= 1
            flags.append(False)
            continue
        old = new = 0
        blind = False
        if text.startswith("@@"):
            match = HUNK_RE.match(text)
            if match is None:
                blind = True
            else:
                old = int(match.group(1) if match.group(1) is not None else 1)
                new = int(match.group(2) if match.group(2) is not None else 1)
            flags.append(True)
            continue
        flags.append(text.startswith(("---", "+++", "rename ")))
    return flags


def _diff_line(line, header):
    text = _text(line, MAX_LINE)
    if header:
        kind = "hdr"
    elif text.startswith("+"):
        kind = "add"
    elif text.startswith("-"):
        kind = "del"
    else:
        kind = ""
    return '<span class="%s">%s</span>' % (kind, esc(text)) if kind else esc(text)


def _markable(item):
    """Same rule as the pane's canMark, plus a well-formed id and hash: private, and no leak, judge_leak or needs_terminal flag."""
    pid, digest = item.get("id"), item.get("hash")
    if not isinstance(pid, str) or not isinstance(digest, str) or not ID_RE.fullmatch(pid) or not HASH_RE.fullmatch(digest):
        return False
    flags = set(f for f in _list(item.get("flags")) if isinstance(f, str))
    return item.get("store") == "private" and not flags.intersection(NO_MARK_FLAGS)


def _unmarkable_reasons(item):
    """Why a row cannot be marked on this page: every reason that applies, in a fixed order."""
    reasons = []
    pid, digest = item.get("id"), item.get("hash")
    if not isinstance(pid, str) or not isinstance(digest, str) or not ID_RE.fullmatch(pid) or not HASH_RE.fullmatch(digest):
        reasons.append("no valid id or hash")
    if item.get("store") == "public":
        reasons.append("public entry")
    elif item.get("store") != "private":
        reasons.append("store not private")
    flags = set(f for f in _list(item.get("flags")) if isinstance(f, str))
    for key, word in (("leak", "possible leak"), ("judge_leak", "judge flagged a leak"), ("needs_terminal", "needs the terminal")):
        if key in flags:
            reasons.append(word)
    return reasons


DEFAULT_MARKS_PATH = "~/.local/state/mnemosyne/monitor/review-marks.json"


def _source(item):
    """The source as a data-source value: session, monitor or other."""
    return item.get("source") if item.get("source") in ("session", "monitor") else "other"


def _split_diff(diff):
    """Unified diff lines to (before, after) column text: header and context lines in both, '-' lines left only, '+' lines right only."""
    before, after = [], []
    for line, header in zip(diff, _header_flags(diff)):
        cell = _diff_line(line, header)
        text = _text(line, MAX_LINE)
        if not header and text.startswith("-"):
            before.append(cell)
        elif not header and text.startswith("+"):
            after.append(cell)
        else:
            before.append(cell)
            after.append(cell)
    return "\n".join(before), "\n".join(after)


def _proposal_label(item):
    pid = _text(item.get("id"), 40)
    kind = item.get("kind") if item.get("kind") in KINDS else "unknown"
    return "%s &middot; %s" % (esc(kind), esc(_text(item.get("title"), 300) or pid or "untitled"))


def _mark_row(pid):
    return '<div class="mark-row" data-mark-row="%s" hidden>%s<span class="mark-state" data-mark-state="%s"></span></div>' % (
        esc(pid), "".join('<label><input type="checkbox" data-mark-id="%s" data-mark-decision="%s"> %s<kbd>%s</kbd></label>' % (esc(pid), decision, label, key)
                          for decision, label, key in (("accept", "Approve", "A"), ("reject", "Reject", "R"))), esc(pid))


def _list_row(item, index, markable):
    """One list row: the pick radio, then the compact ticks (eligible) or the muted marker (not)."""
    pid = _text(item.get("id"), 40)
    attrs = ' data-mark-id="%s"' % esc(pid) if markable else ""
    row = '<li data-proposal-index="%d" data-source="%s"%s><label class="pick"><input type="radio" name="proposal-pick" value="%d"> %s</label>' % (
        index, _source(item), attrs, index, _proposal_label(item))
    if markable:
        row += '<span class="list-marks" data-mark-row="%s" hidden>%s</span><span class="mark-state" data-mark-state="%s"></span>' % (
            esc(pid), "".join('<label title="%s"><input type="checkbox" data-mark-id="%s" data-mark-decision="%s"><span>%s</span></label>' % (label, esc(pid), decision, label)
                              for decision, label in (("accept", "Approve"), ("reject", "Reject"))), esc(pid))
    else:
        reasons = _unmarkable_reasons(item) or ["duplicate id on this page"]
        row += '<span class="list-marker" title="Not markable here: %s">not markable</span>' % esc(", ".join(reasons))
    return row + "</li>"


def _proposal(raw, markable=False, index=0):
    item = _dict(raw)
    kind = item.get("kind") if item.get("kind") in KINDS else "unknown"
    pid = _text(item.get("id"), 40)
    store = item.get("store") if item.get("store") in ("public", "private") else "unknown"
    flag_set = set(f for f in _list(item.get("flags")) if isinstance(f, str))
    flags = [word for key, word in FLAG_WORDS if key in flag_set]
    numbers = [(k, v) for k, v in list(_dict(item.get("numbers")).items())[:MAX_FIELDS] if isinstance(k, str) and _num(v) is not None]
    raw_title = _text(item.get("title"), 300) or pid or "untitled"
    title = esc(raw_title)
    parts = ['<article class="card proposal" data-proposal-index="%d" data-source="%s"><header class="proposal-head"><h3 title="%s"><span class="badge neutral">%s</span> %s</h3>' % (
        index, _source(item), title, esc(kind), title)]
    if markable:
        parts.append(_mark_row(pid))
    else:
        parts.append('<p class="not-markable">Not markable here: %s</p>' % esc(", ".join(_unmarkable_reasons(item) or ["duplicate id on this page"])))
    parts.append("</header>")
    if len(raw_title) > FULL_TITLE_MIN:
        parts.append('<p class="full-title">%s</p>' % title)
    change = _dict(item.get("change"))
    for raw_field in _list(change.get("fields"))[:MAX_FIELDS]:
        field = _dict(raw_field)
        parts.append('<p><strong>%s</strong></p><div class="diff-split"><pre class="diff diff-before">%s</pre><pre class="diff diff-after">%s</pre></div>' % (
            esc(_text(field.get("name"), 80)), esc(_text(field.get("before")), True), esc(_text(field.get("after")), True)))
    diff = [l for l in _list(change.get("diff")) if isinstance(l, str)][:MAX_DIFF_LINES]
    if diff:
        before, after = _split_diff(diff)
        parts.append('<div class="diff-split"><pre class="diff diff-before">%s</pre><pre class="diff diff-after">%s</pre></div>' % (before, after))
    reason = _text(item.get("reason_text"), 500)
    if reason:
        parts.append("<p>%s</p>" % esc(reason))
    if numbers:
        parts.append(_table([(k, _fmt(v)) for k, v in numbers]))
    parts.append('<p class="muted">id %s - store %s - %s</p>' % (esc(pid), esc(store), esc(item.get("source") if item.get("source") in ("session", "monitor") else "unknown")))
    if flags:
        parts.append('<p class="warn">%s</p>' % esc(", ".join(flags)))
    note = _text(item.get("note"), 500)
    if note:
        parts.append("<p>Note: %s</p>" % esc(note))
    quotes = [_dict(q) for q in _list(item.get("evidence"))[:MAX_QUOTES]]
    quotes = [q for q in quotes if isinstance(q.get("quote"), str)]
    if quotes:
        parts.append("<ul>%s</ul>" % "".join("<li>turn %s: %s</li>" % (esc(_fmt(q.get("turn"))), esc(_text(q.get("quote"), 200))) for q in quotes))
    if ID_RE.match(pid):
        parts.append("<p>Accept: <code>kb-learn review accept -- %s</code><br>Reject: <code>kb-learn review reject -- %s</code></p>" % (esc(pid), esc(pid)))
    parts.append("</article>")
    return "".join(parts)


def _marks_bar(marks_path=None):
    path = esc(marks_path if isinstance(marks_path, str) and marks_path else DEFAULT_MARKS_PATH)
    return ('<footer class="marks-bar" id="marks-bar" hidden>'
            '<span id="marks-msg" role="status"></span>'
            '<button type="button" id="marks-pick" class="primary">Pick review-marks.json</button>'
            '<button type="button" id="marks-done">Done reviewing</button>'
            '<p id="marks-help">1 Pick review-marks.json (type the path with Ctrl+L on Linux, %s) &middot; 2 tick Approve or Reject &middot; 3 Done reviewing</p>'
            '<div id="marks-fallback" hidden><span id="marks-diagnosis"></span>'
            '<label>Load review-marks.json <input type="file" id="marks-load" accept=".json,application/json"></label>'
            '<button type="button" id="marks-download">Download review-marks.json</button>'
            '<p>Save the download over %s. Load the file first: without Load, the download drops marks already in the file.</p></div>'
            '</footer>') % (path, path)


FOCUS_NAV = ('<div class="focus-nav" id="focus-nav" hidden>'
             '<button type="button" id="focus-prev">Previous<kbd>K</kbd></button>'
             '<button type="button" id="focus-next" class="primary">Next<kbd>J</kbd></button>'
             '<progress id="focus-progress" max="1" value="0"></progress><span id="focus-text" role="status"></span>'
             '<button type="button" id="focus-unmarked">Next unmarked<kbd>N</kbd></button>'
             '<button type="button" id="focus-list" aria-expanded="false" aria-controls="proposal-list">List<kbd>L</kbd></button></div>')


def _proposals_section(queue, marks_path=None):
    """The Proposals section. An untrusted or missing queue gives 'not available yet'; bad items are skipped. The marks footer is built apart (_marks_bar) and sits last in the tab set."""
    head = '<section id="proposals" class="panel"><h2>Proposals</h2>%s</section>'
    if not isinstance(queue, dict) or type(queue.get("version")) is not int or queue["version"] != 1 or not isinstance(queue.get("items"), list):
        return head % '<p class="muted">Proposals: not available yet</p>', []
    items = [i for i in queue["items"][:MAX_ITEMS] if isinstance(i, dict)]
    upkeep = sum(1 for i in items if i.get("source") == "monitor")
    sessions = sum(1 for i in items if i.get("source") == "session")
    waiting = _num(queue.get("waiting"))
    dropped = _num(queue.get("filtered"))
    counts = ["%s waiting &middot; %s from sessions &middot; %s upkeep &middot; %s dropped by the judge" % (
        esc(_fmt(waiting if waiting is not None else len(items))), sessions, upkeep, esc(_fmt(dropped if dropped is not None else 0)))]
    days = _num(queue.get("coverage_days"))
    ready = _str(queue.get("upkeep_ready_on"))
    if days is not None and days < 30:
        counts.append("Usage upkeep (retag, rewrite, merge, gap) starts when the events log covers 30 days (about %s)" % esc(ready or "unknown"))
    seen = set()
    markable = {}
    for index, item in enumerate(items):
        if _markable(item) and item["id"] not in seen:
            seen.add(item["id"])
            markable[index] = True
    rows = [{"id": items[n]["id"], "hash": items[n]["hash"], "eligible": True} for n in sorted(markable)]
    counts_html = '<span class="proposals-counts">%s</span>' % " &middot; ".join(counts)
    if not items:
        return head % ('<div class="proposals-bar">%s</div><p class="muted">none</p>' % counts_html), rows
    filters = "".join('<label><input type="radio" name="proposal-filter" value="%s"%s> %s (%d)</label>' % (value, " checked" if value == "all" else "", label, count)
                      for value, label, count in (("all", "All", len(items)), ("session", "From sessions", sessions), ("monitor", "Upkeep", upkeep)))
    listing = "".join(_list_row(i, n, n in markable) for n, i in enumerate(items))
    details = "".join(_proposal(i, n in markable, n) for n, i in enumerate(items))
    body = ('<div class="proposals-bar">%s</div><div class="focus-bar">%s<div class="proposal-filter" id="proposal-filter" hidden>%s</div></div>'
            '<div class="master-detail"><ol class="proposal-list" id="proposal-list" hidden>%s</ol><div class="proposal-details">%s'
            '<p class="proposal-empty" id="proposal-empty" hidden>No proposals match this filter.</p></div></div>') % (counts_html, FOCUS_NAV, filters, listing, details)
    return head % body, rows


def _strip(cards):
    segments = []
    for raw in _list(cards)[:MAX_SEGMENTS]:
        card = _dict(raw)
        segments.append('<span class="seg %s" title="%s"></span>' % (_level_class(card.get("level")), esc(card.get("title", card.get("id", "Unknown")))))
    return '<div class="strip">%s</div>' % "".join(segments) if segments else ""


def page_script():
    """The exact text of the one inline script. Raises when the file is missing, too big or could close its own tag."""
    with open(SCRIPT_PATH, "r", encoding="utf-8") as handle:
        text = handle.read(SCRIPT_MAX_BYTES + 1)
    if len(text) > SCRIPT_MAX_BYTES or re.search(r"</script|<!--", text, re.IGNORECASE):
        raise ValueError("report_marks.js is not safe to inline")
    return text


def csp_for(script):
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
    return ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; script-src 'sha256-%s'; base-uri 'none'; form-action 'none'" % digest)


def data_block(rows):
    """The one JSON block the script reads. json.dumps with ensure_ascii, then every character that could end or change the block is a \\u escape."""
    clean = [r for r in rows if ID_RE.fullmatch(r["id"]) and HASH_RE.fullmatch(r["hash"])]
    text = json.dumps(clean, separators=(",", ":"), ensure_ascii=True)
    for char in "<>&\u2028\u2029":
        text = text.replace(char, "\\u%04x" % ord(char))
    return '<script type="application/json" id="marks-data">%s</script>' % text


TABS = (("health", "Health"), ("usage", "Usage"), ("kb", "Knowledge base"), ("reviewer", "Reviewer"), ("proposals", "Proposals"))


def _proposal_count(queue):
    """The Proposals tab count: max(rendered items, the queue's own waiting figure). Zero for a missing or untrusted queue."""
    if not isinstance(queue, dict) or type(queue.get("version")) is not int or queue["version"] != 1 or not isinstance(queue.get("items"), list):
        return 0
    shown = sum(1 for i in queue["items"][:MAX_ITEMS] if isinstance(i, dict))
    waiting = _num(queue.get("waiting"))
    return max(shown, int(waiting) if waiting is not None else 0)


def _tabs(panels, queue, bar=""):
    """The CSS-only tab set: radios first, then the labels, then the panels, then the marks footer, so :checked ~ reaches all of them. The footer is shown by CSS only on the Proposals tab."""
    count = _proposal_count(queue)
    radios = "".join('<input type="radio" name="tab" id="tab-%s" class="tab-input"%s>' % (name, " checked" if n == 0 else "") for n, (name, _) in enumerate(TABS))
    labels = "".join('<label for="tab-%s" class="tab" data-tab="%s"><kbd>%d</kbd> %s%s</label>' % (
        name, name, n + 1, title, '<span class="count"> %d</span>' % count if name == "proposals" and count > 0 else "") for n, (name, title) in enumerate(TABS))
    return '<div class="tabs">%s<nav class="tab-bar">%s</nav><main>%s</main>%s</div>' % (radios, labels, "".join(panels), bar)


PAGE_MSG = ('<p id="page-msg" class="page-msg">The page script did not run. Tabs still work; to mark proposals use the kb-learn review commands shown on each proposal.</p>')


def render(snapshot, insights=None, queue=None, marks_path=None):
    """Render the snapshot as one HTML5 document. Missing keys, wrong types and extra keys never raise."""
    snap = _dict(snapshot)
    extra = insights if isinstance(insights, dict) and insights.get("version") == 1 else None
    reason_text = _dict(snap.get("reason_text"))
    proposals, rows = _proposals_section(queue, marks_path)
    has_proposals = 'class="master-detail"' in proposals
    script = page_script()
    panels = [_health_section(snap, reason_text), _usage_section(snap, extra), _kb_section(snap, extra), _reviewer_section(snap, queue), proposals]
    return ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="%s">'
            '%s%s'
            '<title>Mnemosyne health</title><style>%s</style></head><body%s>'
            '<header>%s<div class="title"><h1>Mnemosyne</h1><span class="muted">Snapshot %s. Terminal view: <code>kb/mnemosyne status</code></span></div>%s</header>'
            '%s%s%s%s<script>%s</script></body></html>\n') % (
        csp_for(script), "" if has_proposals else '<meta http-equiv="refresh" content="%d">' % REFRESH_SECONDS, icon_link(), STYLE, ' class="has-marks"' if rows else "", icon_inline(), esc(snap.get("generated", "unknown")), _badge(snap.get("level")),
        _strip(snap.get("cards")), PAGE_MSG, _tabs(panels, queue, _marks_bar(marks_path) if rows else ""), data_block(rows), script)
