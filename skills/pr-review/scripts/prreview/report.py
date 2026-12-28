"""findings.json (after sanitise.clean) to report.md (stage 8).

No value can leave its place: paths are code spans, one-line values are escaped, free text goes into a fence.
"""
from __future__ import annotations

import re

LOST_SHOWN_CHARS = 2000

_SPECIAL = re.compile(r"([\\`*_\[\]<>#|~!])")


_ENUMS = frozenset(("complete", "incomplete", "failed", "ready", "with_fixes", "not_ready", "blocking",
                    "should_fix", "note", "new", "old", "ok", "timeout", "over_budget", "unparsable"))


def _enum(value) -> str:
    return value if value in _ENUMS else _inline(value)


def _code(value) -> str:
    text = " ".join(str(value).split())
    delimiter = "`" * (max((len(run) for run in re.findall(r"`+", text)), default=0) + 1)
    pad = " " if not text or "`" in (text[0], text[-1]) else ""
    return delimiter + pad + text + pad + delimiter


def _inline(value) -> str:
    text = " ".join(str(value).split())
    return _SPECIAL.sub(r"\\\1", text.replace("&", "&amp;"))


def _fenced(value) -> list:
    text = "\n".join(str(value).splitlines())
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return [fence + "text", text, fence]


def _section(title: str, items: list) -> list:
    if not items:
        return []
    return ["", "## " + title, ""] + ["- " + item for item in items]


def _cost(value) -> str:
    return "unknown" if value is None else f"{value:.2f} USD"


def _unfinished(review: dict) -> str:
    return ", ".join(f"{_inline(p['name'])} ({_enum(p['status'])})"
                     for p in review["passes"] if p["status"] != "ok")


def _headline(review: dict) -> list:
    lines = ["# Review report", ""]
    if review["state"] == "failed":
        lines.append(f"**RUN FAILED.** The main pass did not finish. Unfinished passes: {_unfinished(review)}.")
    if review["state"] == "incomplete":
        lines.append(f"**REVIEW INCOMPLETE.** Unfinished passes: {_unfinished(review)}.")
    confidence = "none" if review["confidence"] is None else f"{review['confidence']:g}"
    lines += ["", f"- Verdict: **{_enum(review['verdict'])}**", f"- State: {_enum(review['state'])}",
              f"- Confidence: {confidence}"]
    if review["model_verdict"] is not None:
        lines.append(f"- Model verdict: {_enum(review['model_verdict'])}, "
                     f"model confidence: {review['model_confidence']:g}")
    lines += [f"- Repository: {_code(review['repo'])}",
              f"- Base: {_code(review['base_ref'] or 'default')} at {_inline(review['base_sha'])}",
              f"- Head tree: {_inline(review['head_tree'])}"]
    if review["briefing"]:
        lines += ["", "## Briefing", ""] + _fenced(review["briefing"])
    return lines


def _no_findings(review: dict) -> str:
    if review["state"] != "complete":
        return (f"No findings were retained from the passes that finished. This is NOT a clean result: "
                f"these passes did not finish: {_unfinished(review)}.")
    if review["coverage"]["missing"] or review["coverage"]["missing_tests"] or review["malformed"] or review["cut"]["low_confidence"]:
        return "No findings were retained. See the coverage and the cut and lost findings for the gaps."
    return "No findings."


def _findings(review: dict) -> list:
    lines = ["", "## Findings", ""]
    if not review["findings"]:
        return lines + [_no_findings(review)]
    for rank, finding in enumerate(review["findings"], 1):
        outside = ", outside the diff" if finding["outside_hunk"] else ""
        lines += [
            f"### {rank}. {_inline(finding['title'])}", "",
            f"Location: {_code(finding['path'])} line {finding['line']} "
            f"({_enum(finding['side'])} side{outside})", "",
            f"- Severity: {_enum(finding['severity'])}, confidence: {finding['confidence']:g}",
            f"- Category: {_inline(finding['category'])}",
            f"- Found by: {', '.join(_inline(name) for name in finding['found_by'])}",
            f"- Id: {_inline(finding['id'])}", "",
        ] + _fenced(finding["body"]) + [""]
        for other in finding["also_reported"]:
            lines += [f"Also reported by {_inline(other['pass'])} at line {other['line']} "
                      f"({_enum(other['severity'])}): {_inline(other['title'])}", ""] + _fenced(other["body"]) + [""]
    return lines


def _lost(lost: dict) -> list:
    if not lost["count"]:
        return []
    lines = ["", "## Malformed findings that could be blocking", "",
             f"{lost['count']} lost. Each counts as blocking; check it by hand."]
    for text in lost["texts"]:
        cut = " [truncated]" if len(text) > LOST_SHOWN_CHARS else ""
        lines += [""] + _fenced(text[:LOST_SHOWN_CHARS] + cut)
    if lost["count"] > len(lost["texts"]):
        lines += ["", f"{lost['count'] - len(lost['texts'])} more not shown."]
    return lines


def _refusal(entry) -> str:
    if isinstance(entry, (list, tuple)):
        return " ".join(_inline(part) for part in entry)
    return _inline(entry)


def _passes(review: dict) -> list:
    lines = ["", "## Passes", "", "| Pass | Status | Model | Cost | Seconds | Reason |",
             "|---|---|---|---|---|---|"]
    costs = []
    for p in review["passes"]:
        costs.append(p.get("cost_usd"))
        seconds = "" if p.get("duration_s") is None else f"{p['duration_s']:.0f}"
        lines.append(f"| {_inline(p['name'])} | {_enum(p['status'])} | {_inline(p.get('model') or '')} | "
                     f"{_cost(p.get('cost_usd'))} | {seconds} | {_inline(p.get('reason') or '')} |")
    known = sum(cost for cost in costs if cost is not None)
    total = f"unknown (known part: {_cost(known)})" if None in costs else _cost(known)
    return lines + ["", f"Total cost of the passes: {total}"]


def _named(entries: list) -> list:
    return [f"{_code(entry['path'])}: {_inline(entry['reason'])}" for entry in entries]


def render(review: dict) -> str:
    coverage, cut = review["coverage"], review["cut"]
    lines = _headline(review) + _findings(review) + _lost(review["lost_blocking"])
    lines += _section("Not read", _named(review["not_read"]))
    lines += _section("Dropped files", _named(review["dropped"]))
    lines += _section("Stripped from the exported tree", [_code(path) for path in review["stripped"]])
    lines += _section("Base docs used", _named(review["base_docs"]))
    lines += _section("Untracked files included", [_code(path) for path in review["untracked"]])
    cuts = [f"{_enum(e['severity'])}: {_inline(e['title'])} ({_code(e['path'])} line {e['line']})"
            + "".join(f"; also reported by {_inline(o['pass'])} at line {o['line']} ({_enum(o['severity'])}): "
                      f"{_inline(o['title'])}" for o in e["also_reported"])
            for e in cut["over_cap"]]
    if cut["low_confidence"]:
        cuts.append(f"{cut['low_confidence']} finding(s) below the confidence limit")
    if review["malformed"]:
        cuts.append(f"{review['malformed']} malformed entry(ies) lost")
    lines += _section("Cut and lost findings", cuts)
    lines += _section("Confidence caps applied",
                      [f"{c['cap']}: {_inline(c['reason'])}" for c in review["confidence_caps"]])
    lines += ["", "## Coverage", "",
              f"{coverage['examined']} of {coverage['total']} changed non-test files examined "
              f"({coverage['percent']:g}%)."]
    lines += ["- Not covered: " + _code(path) for path in coverage["missing"]]
    lines += ["- Not covered (test file): " + _code(path) for path in coverage["missing_tests"]]
    lines += _passes(review)
    lines += _section("Refused proxy requests", [_refusal(entry) for entry in review["proxy_refused"]])
    lines += _section("Warnings", [_inline(warning) for warning in review["warnings"]])
    return "\n".join(lines) + "\n"
