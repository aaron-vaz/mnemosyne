#!/usr/bin/env python3
"""Translates the merged Claude Code permissions into Codex execpolicy rules.

Every allow, ask and deny entry becomes exactly one prefix_rule or one row in unmapped.md.
"""
import argparse
import json
import os
import re
import shlex
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import codexlib

SOURCE = "adapters/codex/rules/build_rules.py"
# Order of the output: strictest first.
DECISIONS = (("deny", "forbidden"), ("ask", "prompt"), ("allow", "allow"))
SHELL_META = set("|;&<>$`(){}[]?")
HOME_PREFIX = re.compile(r"^(~|\$HOME|\$\{HOME\})(?=/|$)")

# (previous token, glob stem) -> (tokens that replace the stem, note, broader than the glob).
# A Claude "foo*" is a string glob but execpolicy compares whole argv elements, so each stem lists
# the elements it can match; a flag glued to its value (--force-with-lease=ref) stays unmatched.
STEMS = {
    ("push", "--force"): (
        [["--force", "--force-with-lease", "--force-if-includes"]],
        "`--force*` expanded to the three git push flags it can match",
        False,
    ),
    ("reset", "--hard"): (["--hard"], None, False),
    ("clean", "-f"): ([], "`-f*` matches -f, -fd, -fdx, ...; coarsened to every `git clean` (stricter)", True),
    ("git", "commit"): (
        [["commit", "commit-tree"]],
        "`commit*` also matches the `commit-tree` plumbing command",
        False,
    ),
}


class Unmapped(Exception):
    pass


def reason_for_tool(entry):
    name = entry.split("(", 1)[0]
    if name in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit"):
        return "file-access path rule; execpolicy only matches commands (use the Codex sandbox or permission profile)"
    if name.startswith("mcp__"):
        return "MCP tool permission; set the approval per server or tool in config.toml"
    if name in ("WebFetch", "WebSearch"):
        return "network permission; use the Codex network_access and web_search settings"
    return "non-Bash tool permission; execpolicy only matches shell commands"


def home_forms(token, home):
    """Every literal spelling of a home-relative token, with and without a trailing slash."""
    match = HOME_PREFIX.match(token)
    rest = token[match.end():]
    paths = [prefix + rest for prefix in ("~", match[1], home.rstrip("/"))]
    if rest and not rest.endswith("/"):
        return list(dict.fromkeys(paths))
    return list(dict.fromkeys(form for path in paths for form in (path.rstrip("/") + "/", path.rstrip("/"))))


def split_spec(entry):
    """(command text, is a prefix entry) of a Bash(...) entry."""
    if not (entry.startswith("Bash(") and entry.endswith(")")):
        raise Unmapped(reason_for_tool(entry))
    spec = entry[5:-1].strip()
    if spec.endswith((":*", " *")):
        return spec[:-2], True
    return spec, False


def tokenize(body, decision):
    try:
        tokens = shlex.split(body)
    except ValueError:
        raise Unmapped("unparseable command string") from None
    if not tokens:
        raise Unmapped("empty command")
    # A rule compares literal argv, so an allow for "~/x" never matches the expanded path the shell passes.
    if decision == "allow" and any(HOME_PREFIX.match(t) for t in tokens):
        raise Unmapped("home-relative command; execpolicy matches literal argv, not the path the shell expands it to")
    if any(set(HOME_PREFIX.sub("", t)) & SHELL_META for t in tokens):
        raise Unmapped("shell operator in entry (pipe, redirect or subshell); execpolicy matches argv prefixes only")
    return tokens


def expand_glob(tokens, decision):
    """(tokens, note) for an entry whose last token ends in a known "*" stem."""
    if any("*" in t and "/" in t for t in tokens):
        raise Unmapped("path glob; execpolicy matches argv elements, not path patterns")
    last = tokens[-1]
    starred = [i for i, t in enumerate(tokens) if "*" in t]
    if starred != [len(tokens) - 1] or not last.endswith("*") or last == "*":
        raise Unmapped("mid-command or leading wildcard; execpolicy patterns are literal argv prefixes")
    key = (tokens[-2] if len(tokens) > 1 else "", last[:-1])
    if key not in STEMS:
        raise Unmapped("glob suffix on a token with no known expansion")
    replacement, note, broader = STEMS[key]
    if broader and decision == "allow":
        raise Unmapped("glob allow with no exact argv form; the coarser rule would allow more than the entry")
    return tokens[:-1] + replacement, note


def classify(entry, decision, home):
    """(pattern, approximation note or None); raises Unmapped with the reason."""
    body, is_prefix = split_spec(entry)
    tokens = tokenize(body, decision)
    note = None
    if "*" in body:
        tokens, note = expand_glob(tokens, decision)
    elif not is_prefix:
        # A prefix rule also accepts extra arguments: stricter for deny and ask, broader for allow.
        if decision == "allow":
            raise Unmapped("exact-match allow; a prefix rule would also allow extra arguments")
        note = "exact entry emitted as a prefix; also covers extra arguments (stricter)"
    pattern = [
        home_forms(t, home) if isinstance(t, str) and HOME_PREFIX.match(t) else t
        for t in tokens
    ]
    return pattern, note


def render_elem(elem):
    if isinstance(elem, list):
        return "[" + ", ".join(json.dumps(a) for a in elem) + "]"
    return json.dumps(elem)


def examples(pattern):
    """(match, not_match) argv examples that Codex verifies when it loads the file."""
    first = [e[0] if isinstance(e, list) else e for e in pattern]
    match = [
        first[:i] + [alternative] + first[i + 1:] + ["target"]
        for i, elem in enumerate(pattern)
        if isinstance(elem, list)
        for alternative in elem
    ]
    miss = first[:-1] + [first[-1] + "x", "target"]
    return match or [first + ["target"]], [miss]


def render_examples(items):
    return "[" + ", ".join(json.dumps(shlex.join(x)) for x in items) + "]"


def render_rule(entry, key, decision, pattern, note):
    match, not_match = examples(pattern)
    lines = [f"# src: {entry}"]
    if note:
        lines.append(f"# approximated: {note}")
    lines += [
        "prefix_rule(",
        f"    pattern=[{', '.join(render_elem(e) for e in pattern)}],",
        f"    decision={json.dumps(decision)},",
        f"    justification={json.dumps(f'Claude permissions.{key}: {entry}')},",
        f"    match={render_examples(match)},",
        f"    not_match={render_examples(not_match)},",
        ")",
        "",
    ]
    return "\n".join(lines)


def check_permissions(path, settings):
    """Rejects shapes that would be iterated wrongly or would inject lines into the rules file."""
    permissions = settings.get("permissions", {})
    if not isinstance(permissions, dict):
        raise codexlib.CodexError(f"{path}: permissions is not an object")
    for key, _ in DECISIONS:
        entries = permissions.get(key, [])
        if not isinstance(entries, list) or not all(isinstance(e, str) and e.isprintable() for e in entries):
            raise codexlib.CodexError(f"{path}: permissions.{key} is not a list of one-line strings")


def read_settings(root, home):
    paths = [root / "adapters" / "claude" / "settings.json"]
    paths += [o / "adapters" / "claude" / "settings.json" for o in codexlib.overlays(home)]
    merged = codexlib.merged_settings(root, home)
    # After the merge, so that unreadable JSON is already reported with its file name.
    for path in paths:
        if path.is_file():
            check_permissions(path, json.loads(path.read_text(encoding="utf-8")))
    if not merged.get("permissions"):
        raise codexlib.CodexError(f"{paths[0]}: no permissions")
    return merged


def literal_words(entry, home):
    """The argv words every command matched by a deny or ask entry starts with, or None for a non-Bash entry.
    A word is its set of spellings; the list stops at the first glob or operator."""
    if entry == "Bash":
        return []
    if not entry.startswith("Bash("):
        return None
    try:
        tokens = shlex.split(split_spec(entry)[0])
    except (Unmapped, ValueError):
        return []
    words = []
    for token in tokens:
        if set(HOME_PREFIX.sub("", token)) & (SHELL_META | {"*"}):
            break
        words.append(set(home_forms(token, home)) if HOME_PREFIX.match(token) else {token})
    return words

def partial_words(pattern):
    """The words to guard when a rule's stem expansion cannot list every argv the entry matches."""
    flags = pattern[-1]
    if isinstance(flags, list) and "--force" in flags:
        return [set(elem if isinstance(elem, list) else [elem]) for elem in pattern[:-1]]
    return None

def overlaps(pattern, words):
    """Whether a command below the pattern could also start with the words."""
    return all(word & set(elem if isinstance(elem, list) else [elem]) for elem, word in zip(pattern, words))

def check_shadowed(pattern, guarded):
    for key, entry, words in guarded:
        if overlaps(pattern, words):
            raise Unmapped(f"not emitted: the {key} entry `{entry}` has no rule for every command below this prefix")

def translate(permissions, home):
    rules, unmapped, guarded = [], [], []
    for key, decision in DECISIONS:
        for entry in permissions.get(key, []):
            try:
                pattern, note = classify(entry, decision, home)
                # A matched allow runs outside the sandbox, so it must not outrank what has no rule.
                if decision == "allow":
                    check_shadowed(pattern, guarded)
            except Unmapped as reason:
                unmapped.append((key, entry, str(reason)))
                words = None if decision == "allow" else literal_words(entry, home)
                if words is not None:
                    guarded.append((key, entry, words))
                continue
            # A value glued to the flag (--force-with-lease=ref) matches the entry but not the rule.
            if decision != "allow" and (words := partial_words(pattern)) is not None:
                guarded.append((key, entry, words))
            rules.append((note, render_rule(entry, key, decision, pattern, note)))
    return rules, unmapped


def render_rules(rules, unmapped):
    approximated = sum(1 for note, _ in rules if note)
    header = [
        f"# GENERATED by {SOURCE} from the merged Claude permissions.",
        "# Do not edit; change the settings or the generator and build again.",
        f"# rules: {len(rules)} (approximated: {approximated}), unmapped: {len(unmapped)} (see unmapped.md)",
        "# Order: forbidden, prompt, allow (the strictest decision wins at match time).",
        "",
    ]
    return "\n".join(header + [text for _, text in rules])


def cell(text):
    return text.replace("|", "\\|")


def expand_home(path, home):
    return os.path.normpath(HOME_PREFIX.sub(lambda _: home, path.replace("${HOME}", "~")))

def read_coverage(root, home):
    """(paths the base and overlay permission profiles deny, the command pattern of the guard hook)."""
    codex = root / "adapters" / "codex"
    configs = [codex / "config.base.toml"]
    configs += [o / "adapters" / "codex" / "config.toml" for o in codexlib.overlays(home)]
    denied = set()
    for path in configs:
        if not path.is_file():
            continue
        try:
            rows = tomllib.loads(path.read_text(encoding="utf-8"))
        except ValueError as error:
            raise codexlib.CodexError(f"{path}: {error}") from None
        for key in ("permissions", "claude-parity", "filesystem"):
            rows = rows.get(key, {}) if isinstance(rows, dict) else {}
        denied |= {expand_home(key.removesuffix("/**"), str(home)) for key, access in rows.items() if access == "deny"}
    hooks = json.loads((codex / "hooks" / "hook-map.json").read_text(encoding="utf-8"))["hooks"]
    return denied, [hook["if_bash"] for hook in hooks if hook["id"] == "pre.guard-sensitive-paths"]

def read_deny_reason(entry, denied, guards, home):
    """Which layer covers a denied Read of a credential or dotenv file."""
    path = entry[len("Read("):-1].removesuffix("/**")
    if expand_home(path, home) in denied:
        return "covered by the permission profile (deny row in config.toml)"
    if any(re.search(pattern, path) for pattern in guards):
        return ("covered only by the guard hook, which checks the command text; "
                "a program that opens the file itself is not stopped")
    return "NOT covered: neither the permission profile nor the guard hook denies it"

def render_unmapped(unmapped, settings):
    lines = [
        "# Claude permission entries without a Codex execpolicy rule",
        "",
        f"Generated by `{SOURCE}`; do not edit.",
        "",
        "| list | entry | reason |",
        "|------|-------|--------|",
    ]
    lines += [f"| {key} | `{cell(entry)}` | {cell(reason)} |" for key, entry, reason in unmapped]
    mode = settings["permissions"].get("defaultMode")
    lines += [
        "",
        "## Notes (not counted above)",
        "",
        f"- `permissions.defaultMode` = `{mode}` has no execpolicy equivalent; "
        "the nearest Codex setting is `approvals_reviewer` in config.toml.",
    ]
    auto = settings.get("autoMode") or {}
    soft = [s for s in auto.get("soft_deny", []) if s != "$defaults"]
    if soft:
        lines.append("- `autoMode.soft_deny` is classifier guidance, not a permission list, so it produced no rules:")
        lines += [f"  - {s}" for s in soft]
    if auto.get("environment"):
        lines.append("- `autoMode.environment` is free text for the Claude classifier; not translated.")
    return "\n".join(lines) + "\n"


def build(root, home, out):
    settings = read_settings(root, home)
    rules, unmapped = translate(settings["permissions"], str(home))
    denied, guards = read_coverage(root, home)
    unmapped = [
        (key, entry, f"{reason}; {read_deny_reason(entry, denied, guards, str(home))}"
         if key == "deny" and entry.startswith("Read(") else reason)
        for key, entry, reason in unmapped
    ]
    texts = {"default.rules": render_rules(rules, unmapped), "unmapped.md": render_unmapped(unmapped, settings)}
    for name, text in texts.items():
        codexlib.write_text(out / "rules" / name, text)
    print(f"build-rules: rules={len(rules)} unmapped={len(unmapped)}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("--root", "--home", "--out"):
        parser.add_argument(name, type=Path, required=True)
    args = parser.parse_args()
    try:
        build(args.root, args.home, args.out)
    except (codexlib.CodexError, OSError) as error:
        sys.exit(f"build-rules: {error}")


if __name__ == "__main__":
    main()
