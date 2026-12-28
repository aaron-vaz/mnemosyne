"""Validation of the model output (stage 4) and merge and rank (stage 7)."""
from __future__ import annotations

import hashlib
import json
import math
import re

SEVERITIES = ("blocking", "should_fix", "note")
SIDES = ("new", "old")
VERDICTS = ("ready", "with_fixes", "not_ready")
FINDING_KEYS = ("path", "line", "side", "severity", "confidence", "category", "title", "body")
MAX_TEXT = 2_000_000
MAX_FINDINGS_PER_PASS = 200
MAX_EXAMINED = 20_000
MAX_LENGTHS = {"path": 1024, "category": 100, "title": 300, "body": 8000}
MAX_BRIEFING = 8000
MINOR_SEVERITIES = ("should_fix", "note")
# coarse bounds only: report.py truncates for display, after the sanitiser has seen whole tokens
MAX_LOST_SHOWN = 10
MAX_LOST_TEXT = 16_000
CUT_MARK = " [truncated]"
OVERLAP = 0.34
NEAR_LINES = 3


class Unparsable(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _no_duplicates(pairs):
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise Unparsable("duplicate keys in the JSON")
    return dict(pairs)


def _no_constant(_name):
    raise Unparsable("NaN or Infinity in the JSON")


def _is_number(value) -> bool:
    if type(value) is int:
        return True
    return type(value) is float and math.isfinite(value)


def _is_confidence(value) -> bool:
    return _is_number(value) and 0 <= value <= 100


def _is_text(value, limit: int) -> bool:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        return False
    # a lone surrogate survives json.loads and fails at the first encode
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _block(text: str, marker: str) -> str:
    if len(text) > MAX_TEXT:
        raise Unparsable("output too long")
    lines = text.split("\n")
    stripped = [line.strip() for line in lines]
    begin, end = "BEGIN-" + marker, "END-" + marker
    if stripped.count(begin) != 1 or stripped.count(end) != 1:
        raise Unparsable("expected exactly one BEGIN and one END marker line")
    first, last = stripped.index(begin), stripped.index(end)
    if last < first:
        raise Unparsable("END marker before BEGIN marker")
    return "\n".join(lines[first + 1:last])


def _finding_problem(item, line_text) -> str | None:
    if not isinstance(item, dict):
        return "not an object"
    if set(item) - set(FINDING_KEYS):
        return "unknown key"
    for key in FINDING_KEYS:
        if key not in item:
            return "missing " + key
    for key, limit in MAX_LENGTHS.items():
        if not _is_text(item[key], limit):
            return "bad " + key
    if not isinstance(item["side"], str) or item["side"] not in SIDES:
        return "bad side"
    if not isinstance(item["severity"], str) or item["severity"] not in SEVERITIES:
        return "bad severity"
    if type(item["line"]) is not int or item["line"] < 1:
        return "bad line"
    if not _is_confidence(item["confidence"]):
        return "bad confidence"
    if line_text(item["side"], item["path"], item["line"]) is None:
        return "no such line"
    return None


def _could_block(item) -> bool:
    severity = item.get("severity") if isinstance(item, dict) else None
    return not (isinstance(severity, str) and severity in MINOR_SEVERITIES)


def _lost_text(item) -> str:
    """Raw strings on real lines: JSON escapes would hide tokens and mentions from the sanitiser."""
    parts, size, stack = [], 0, [("", item)]
    while stack and size <= MAX_LOST_TEXT:
        label, value = stack.pop()
        if isinstance(value, dict):
            stack.extend(reversed([(str(key), entry) for key, entry in value.items()]))
        elif isinstance(value, list):
            stack.extend(reversed([(label, entry) for entry in value]))
        else:
            shown = value if isinstance(value, str) else json.dumps(value)
            parts.append(f"{label}: {shown}" if label else shown)
            # the newline counts, else empty strings never reach the bound
            size += len(parts[-1]) + 1
    text = "\n".join(parts)
    # a surrogate from the model would fail at the first encode
    text = text.encode("utf-8", "replace").decode("utf-8")
    if not stack and len(text) <= MAX_LOST_TEXT:
        return text
    # no half token at the cut; a regex for the trailing run would be quadratic
    end = min(len(text), MAX_LOST_TEXT - len(CUT_MARK))
    while 0 < end < len(text) and not text[end - 1].isspace() and not text[end].isspace():
        end -= 1
    return text[:end] + CUT_MARK


def parse_output(text: str, marker: str, pass_name: str, line_text) -> dict:
    if not isinstance(text, str):
        raise Unparsable("no output")
    try:
        data = json.loads(_block(text, marker), object_pairs_hook=_no_duplicates, parse_constant=_no_constant)
    except (ValueError, RecursionError):
        raise Unparsable("invalid JSON between the markers") from None
    if not isinstance(data, dict):
        raise Unparsable("the JSON is not an object")
    if not isinstance(data.get("findings"), list):
        raise Unparsable("findings is not a list")
    if not isinstance(data.get("files_examined"), list):
        raise Unparsable("files_examined is not a list")

    verdict = confidence = briefing = None
    if pass_name == "main":
        verdict, confidence, briefing = data.get("verdict"), data.get("confidence"), data.get("briefing")
        if not isinstance(verdict, str) or verdict not in VERDICTS:
            raise Unparsable("main has no valid verdict")
        if not _is_confidence(confidence):
            raise Unparsable("main has no valid confidence")
        if not _is_text(briefing, MAX_BRIEFING):
            raise Unparsable("main has no valid briefing")

    findings, reasons, lost = [], [], []
    for index, item in enumerate(data["findings"]):
        if index >= MAX_FINDINGS_PER_PASS:
            problem = "over the per-pass limit"
        else:
            problem = _finding_problem(item, line_text)
        if problem:
            reasons.append(f"finding {index + 1}: {problem}")
            if _could_block(item):
                lost.append(item)
            continue
        findings.append({key: item[key] for key in FINDING_KEYS})

    examined = []
    for index, path in enumerate(data["files_examined"][:MAX_EXAMINED]):
        if not isinstance(path, str):
            reasons.append(f"files_examined {index + 1}: not a string")
            continue
        examined.append(path)

    return {"findings": findings, "malformed": len(reasons), "malformed_reasons": reasons,
            "lost_count": len(lost), "lost_texts": [_lost_text(item) for item in lost[:MAX_LOST_SHOWN]],
            "files_examined": examined, "verdict": verdict, "confidence": confidence, "briefing": briefing}


def _words(title: str) -> set:
    return set(re.findall(r"\w+", title.lower()))


def _expanded(words: set, other: set) -> set:
    """An identifier becomes its parts only where the other title spells it as plain words. Otherwise the parts
    of one shared name would outweigh the words that tell two defects apart."""
    out = set()
    for word in words:
        parts = set(word.split("_")) - {""}
        out |= parts if parts and parts <= other else {word}
    return out


def _overlap(first: str, second: str) -> float:
    first_words, second_words = _words(first), _words(second)
    a, b = _expanded(first_words, second_words), _expanded(second_words, first_words)
    if not a or not b:
        return 1.0 if first.strip() == second.strip() else 0.0
    return len(a & b) / len(a | b)


def _same(first: dict, second: dict) -> bool:
    return (first["path"] == second["path"] and first["side"] == second["side"]
            and abs(first["line"] - second["line"]) <= NEAR_LINES
            and _overlap(first["title"], second["title"]) >= OVERLAP)


def _strength(finding: dict) -> tuple:
    return (SEVERITIES.index(finding["severity"]), -finding["confidence"], finding["path"], finding["side"],
            finding["line"], finding["title"], finding["category"], finding["body"], finding["pass"])


def _dedupe(candidates: list) -> list:
    """Within one pass only an exact repeat goes. Across passes a similar finding is recorded on the stronger one."""
    kept, seen = [], set()
    for candidate in sorted(candidates, key=_strength):
        text = tuple(candidate[key] for key in ("pass", "path", "side", "line", "title", "body"))
        if text in seen:
            continue
        seen.add(text)
        # one pass that reports two texts means two defects, however alike they are
        match = next((other for other in kept
                      if _same(other, candidate) and candidate["pass"] not in other["found_by"]), None)
        if not match:
            kept.append({**candidate, "found_by": [candidate["pass"]], "also_reported": []})
            continue
        match["found_by"] = sorted(set(match["found_by"]) | {candidate["pass"]})
        if any(candidate[key] != match[key] for key in ("line", "severity", "title", "body")):
            match["also_reported"].append({key: candidate[key] for key in ("pass", "line", "severity", "title", "body")})
    for finding in kept:
        del finding["pass"]
    return kept


def _rank(finding: dict) -> tuple:
    return (SEVERITIES.index(finding["severity"]), -len(finding["found_by"]), -finding["confidence"],
            finding["path"], finding["line"], finding["side"], finding["title"], finding["body"])


def _assign_ids(findings: list, line_text) -> None:
    seen: dict = {}
    for finding in sorted(findings, key=lambda f: (f["path"], f["line"], f["side"], f["title"], f["body"])):
        code = " ".join((line_text(finding["side"], finding["path"], finding["line"]) or "").split())
        material = "\0".join((finding["path"], code, finding["category"]))
        digest = hashlib.sha256(material.encode("utf-8", "surrogatepass")).hexdigest()[:12]
        seen[digest] = seen.get(digest, 0) + 1
        finding["id"] = digest if seen[digest] == 1 else f"{digest}-{seen[digest]}"


def _spans(hunks: dict, side: str) -> list:
    """The changed ranges of one side. A change with no line on this side is an empty range [p, p - 1].

    The unchanged lines pair up in order, which places a pure deletion or insertion on the other side.
    """
    old, new = list(hunks["old"]), list(hunks["new"])
    old_at = new_at = 1
    spans = {"old": [], "new": []}
    while old or new:
        old_gap = old[0][0] - old_at if old else math.inf
        new_gap = new[0][0] - new_at if new else math.inf
        gap = min(old_gap, new_gap)
        old_at, new_at = old_at + gap, new_at + gap
        removed = old.pop(0) if old_gap == gap else [old_at, old_at - 1]
        added = new.pop(0) if new_gap == gap else [new_at, new_at - 1]
        spans["old"].append(removed)
        spans["new"].append(added)
        old_at, new_at = removed[1] + 1, added[1] + 1
    return spans[side]


def _outside_hunk(finding: dict, changed: list) -> bool:
    """More than the diff context away from every change."""
    side = finding["side"]
    for entry in changed:
        renamed = side == "old" and entry.get("old_path") == finding["path"]
        if entry["path"] != finding["path"] and not renamed:
            continue
        near = _spans(entry["hunks"], side)
        if any(start - NEAR_LINES <= finding["line"] <= end + NEAR_LINES for start, end in near):
            return False
    return True


def _coverage(changed: list, unnamed: list, examined: set) -> dict:
    # an unnamed file is never examined, whatever a pass claims
    total, seen, missing, missing_tests = len(unnamed), 0, list(unnamed), []
    # a submodule can be both: a recorded bump and a further move
    changed = [entry for entry in changed if entry["path"] not in unnamed]
    for entry in changed:
        if entry["dropped"]:
            continue
        if not entry["reviewable"]:
            missing.append(entry["path"])
            continue
        read = entry["path"] in examined or (entry.get("old_path") or entry["path"]) in examined
        if entry["test"]:
            if not read:
                missing_tests.append(entry["path"])
            continue
        total += 1
        if read:
            seen += 1
            continue
        missing.append(entry["path"])
    percent = 100.0 if not total else round(100 * seen / total, 1)
    return {"examined": seen, "total": total, "percent": percent, "missing": sorted(missing),
            "missing_tests": sorted(missing_tests)}


def _ordered_passes(pass_results: list, pipeline: dict) -> list:
    """Every configured pass, in config order; one without a result counts as failed."""
    by_name = {result["name"]: result for result in pass_results}
    configured = list(pipeline["passes"])
    if "main" not in configured:
        configured.insert(0, "main")
    out = []
    for name in configured + sorted(set(by_name) - set(configured)):
        result = by_name.get(name) or {"name": name, "status": "failed", "reason": "no result", "model": None,
                                       "cost_usd": None, "duration_s": None, "parsed": None}
        if result["status"] == "ok" and not result.get("parsed"):
            result = {**result, "status": "unparsable", "reason": "no parsed output"}
        out.append(result)
    return out


def _caps(findings: list, verdict: str, unfinished: list, coverage: dict, malformed: int) -> list:
    caps = []
    if any(f["severity"] == "blocking" and f["confidence"] >= 75 for f in findings):
        caps.append({"cap": 39, "reason": "blocking finding with confidence of 75 or more"})
    if verdict == "not_ready":
        caps.append({"cap": 49, "reason": "verdict not_ready"})
    if verdict == "with_fixes":
        caps.append({"cap": 74, "reason": "verdict with_fixes"})
    if unfinished:
        caps.append({"cap": 60, "reason": "incomplete passes"})
    if coverage["examined"] * 100 < coverage["total"] * 90:
        caps.append({"cap": 60, "reason": "less than 90% of the changed non-test files examined"})
    if malformed:
        caps.append({"cap": 60, "reason": "malformed findings were lost"})
    return caps


def merge(pass_results: list, prepared: dict, pipeline: dict, line_text, proxy_refused: list) -> dict:
    passes = _ordered_passes(pass_results, pipeline)
    finished = [result for result in passes if result["status"] == "ok"]
    unfinished = [result["name"] for result in passes if result["status"] != "ok"]
    main = next((result["parsed"] for result in finished if result["name"] == "main"), None)

    candidates, low_confidence, examined, malformed = [], 0, set(), 0
    lost_count, lost_texts = 0, []
    for result in finished:
        parsed = result["parsed"]
        malformed += parsed["malformed"]
        lost_count += parsed["lost_count"]
        lost_texts += parsed["lost_texts"]
        examined.update(parsed["files_examined"])
        for finding in parsed["findings"]:
            if finding["confidence"] < pipeline["min_confidence"]:
                low_confidence += 1
                continue
            candidates.append({**finding, "pass": result["name"]})

    findings = sorted(_dedupe(candidates), key=_rank)
    coverage = _coverage(prepared["changed"], prepared["unnamed"], examined)
    severities = {finding["severity"] for finding in findings}

    model_verdict = main["verdict"] if main else None
    model_confidence = main["confidence"] if main else None
    verdict = model_verdict or "not_ready"
    # a lost finding that could be blocking counts as one
    if main is None or "blocking" in severities or lost_count:
        verdict = "not_ready"
    # a pass without a result may have held a blocking finding
    elif unfinished:
        verdict = "not_ready"
    # whatever the model says: neither its verdict nor a finding can improve the verdict of a partial run
    elif coverage["missing"] or coverage["missing_tests"]:
        verdict = "not_ready"
    elif verdict == "ready" and "should_fix" in severities:
        verdict = "with_fixes"

    caps = _caps(findings, verdict, unfinished, coverage, malformed)
    confidence = None if model_confidence is None else min([model_confidence] + [cap["cap"] for cap in caps])

    limit = pipeline["max_findings"]
    kept = findings[:limit]
    over_cap = [
        {**{key: f[key] for key in ("title", "path", "line", "severity")},
         "also_reported": [{key: other[key] for key in ("pass", "line", "severity", "title")}
                           for other in f["also_reported"]]}
        for f in findings[limit:]
    ]
    _assign_ids(kept, line_text)
    for finding in kept:
        finding["outside_hunk"] = _outside_hunk(finding, prepared["changed"])

    state = "failed" if main is None else "incomplete" if unfinished else "complete"
    copied = ("not_read", "dropped", "stripped", "base_docs", "untracked", "warnings", "repo", "base_ref",
              "base_sha", "head_tree")
    return {
        "schema": 1, "state": state, "verdict": verdict, "model_verdict": model_verdict,
        "confidence": confidence, "model_confidence": model_confidence, "confidence_caps": caps,
        "briefing": main["briefing"] if main else None, "findings": kept,
        "cut": {"low_confidence": low_confidence, "over_cap": over_cap},
        "passes": [{k: v for k, v in result.items() if k != "parsed"} for result in passes],
        "malformed": malformed, "lost_blocking": {"count": lost_count, "texts": lost_texts[:MAX_LOST_SHOWN]},
        "coverage": coverage, "proxy_refused": list(proxy_refused),
        **{key: prepared[key] for key in copied},
    }
