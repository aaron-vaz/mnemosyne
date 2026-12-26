#!/usr/bin/env python3
"""Generate Codex hooks.json from the overlays' settings hooks, the public plugin's hooks and the hook maps.

build_hooks.py --root ROOT --home HOME (--out DIR | --report)
"""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import codexlib  # noqa: E402

STATUSES = ("portable", "adapter", "extracted", "native", "dropped")


def warn(message):
    sys.stderr.write("build-hooks: WARNING %s\n" % message)


def read_json(path):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise codexlib.CodexError("%s: not readable JSON (%s)" % (path, error)) from None
    if not isinstance(value, dict):
        raise codexlib.CodexError("%s: not a JSON object" % path)
    return value


def registrations(path, origin):
    """-> [(overlay or None, event, matcher, hook)] of one file's hooks block, in order."""
    try:
        return [(origin, event, group.get("matcher"), hook)
                for event, groups in (read_json(path).get("hooks") or {}).items()
                for group in groups
                for hook in group.get("hooks", [])]
    except (AttributeError, TypeError):
        raise codexlib.CodexError("%s: malformed hooks block" % path) from None


def validate(entry, path):
    where = "%s: hook %r" % (path, entry.get("id"))
    missing = [key for key in ("id", "event", "status") if not isinstance(entry.get(key), str)]
    if missing:
        raise codexlib.CodexError("%s: missing %s" % (where, ", ".join(missing)))
    if entry["status"] not in STATUSES:
        raise codexlib.CodexError("%s: unknown status %r" % (where, entry["status"]))
    if not entry.get("synthetic") and not entry.get("match"):
        raise codexlib.CodexError("%s: needs match or synthetic" % where)
    if entry.get("synthetic") and entry.get("sub"):
        raise codexlib.CodexError("%s: sub needs a registered command" % where)
    if entry.get("synthetic") and entry["status"] != "dropped" and not entry.get("target"):
        raise codexlib.CodexError("%s: a synthetic hook needs a target" % where)
    for key in ("match", "target", "if_bash", "codex_matcher", "suffix"):
        if not isinstance(entry.get(key, ""), str):
            raise codexlib.CodexError("%s: %s must be a string" % (where, key))
    if "sub" in entry and not (strings(entry["sub"]) and len(entry["sub"]) == 2):
        raise codexlib.CodexError("%s: sub must be [old, new]" % where)
    requires = entry.get("requires", [])
    if not (strings(requires) and all(requires)):
        raise codexlib.CodexError("%s: requires must be a list of program names" % where)
    if requires and entry.get("sub"):
        raise codexlib.CodexError("%s: requires needs the adapter, which a sub command does not run" % where)
    if entry.get("if_bash"):
        probe = subprocess.run(["grep", "-qE", "--", entry["if_bash"]], input=b"", stderr=subprocess.DEVNULL)
        if probe.returncode > 1:
            raise codexlib.CodexError("%s: if_bash is not a valid ERE" % where)


def strings(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def objects(value):
    return isinstance(value, list) and all(isinstance(item, dict) for item in value)


def check_shapes(table, path):
    rules = table.get("matcher_rules", {})
    rename = rules.get("rename", {}) if isinstance(rules, dict) else None
    if not isinstance(rename, dict) or not strings(list(rename.values())) or not strings(rules.get("drop", [])):
        raise codexlib.CodexError("%s: matcher_rules needs a drop list and a rename object of strings" % path)
    for pattern in rules.get("drop", []):
        try:
            re.compile(pattern)
        except re.error as error:
            raise codexlib.CodexError("%s: bad drop pattern %r (%s)" % (path, pattern, error)) from None
    for key in ("hooks", "dispatchers"):
        if not objects(table.get(key, [])):
            raise codexlib.CodexError("%s: %s must be a list of objects" % (path, key))


class Table:
    """The base hook map with every overlay's map on top."""

    def __init__(self, root, home):
        path = root / "adapters" / "codex" / "hooks" / "hook-map.json"
        base = read_json(path)
        self.default_timeout = base["default_timeout"]
        self.drop = list(base["matcher_rules"]["drop"])
        self.rename = dict(base["matcher_rules"]["rename"])
        for entry in base["hooks"]:
            validate(entry, path)
        self.public = {entry["id"]: entry for entry in base["hooks"]}
        self.protected = [entry for entry in base["hooks"] if entry.get("protected")]
        overlaid = {}
        dispatchers = []
        for overlay in codexlib.overlays(home):
            path = overlay / "adapters" / "codex" / "hook-map.json"
            if path.is_file():
                self._add(overlay, path, overlaid, dispatchers)
        self.hooks = list(overlaid.values()) + [e for e in base["hooks"] if e["id"] not in overlaid]
        self.dispatchers = dispatchers + base.get("dispatchers", [])
        self.by_id = {entry["id"]: entry for entry in self.hooks}

    def _add(self, overlay, path, overlaid, dispatchers):
        table = read_json(path)
        check_shapes(table, path)
        rules = table.get("matcher_rules", {})
        self.drop += rules.get("drop", [])
        self.rename.update(rules.get("rename", {}))
        for entry in table.get("hooks", []):
            validate(entry, path)
            if self.public.get(entry["id"], {}).get("protected"):
                raise codexlib.CodexError("%s: %s is protected and cannot be replaced" % (path, entry["id"]))
            # A later overlay wins.
            overlaid[entry["id"]] = dict(entry, overlay=overlay, protected=False)
        for dispatcher in table.get("dispatchers", []):
            texts = [dispatcher.get("event"), dispatcher.get("match")]
            if not (all(texts) and strings(texts) and dispatcher.get("expands") and strings(dispatcher["expands"])):
                raise codexlib.CodexError("%s: dispatcher needs event, match and expands" % path)
            dispatchers.append(dispatcher)

    def entry_for(self, event, matcher, hook):
        for entry in self.hooks:
            if entry.get("synthetic") or entry.get("protected") or entry["event"] != event:
                continue
            if entry.get("claude_matcher") not in (None, matcher):
                continue
            if entry.get("claude_if") != hook.get("if"):
                continue
            if names(hook, entry["match"]):
                return entry
        return None

    def dispatcher_for(self, event, matcher, hook):
        for dispatcher in self.dispatchers:
            if dispatcher["event"] != event or dispatcher.get("claude_matcher") not in (None, matcher):
                continue
            if names(hook, dispatcher["match"]):
                return dispatcher
        return None

    def translate_matcher(self, raw):
        """-> (codex matcher, dropped tokens). None or "" stays "" (all tools)."""
        kept, dropped = [], []
        for token in (raw or "").split("|"):
            if not token:
                continue
            if any(re.match(pattern, token) for pattern in self.drop):
                dropped.append(token)
                continue
            token = self.rename.get(token, token)
            if token not in kept:
                kept.append(token)
        return "|".join(kept), dropped


def names(hook, match):
    """match occurs in the command, not as the tail of a longer name."""
    return re.search(r"(?<![A-Za-z0-9_-])" + re.escape(match), hook.get("command", "")) is not None


class Resolver:
    """Finds the script an entry runs."""

    def __init__(self, root, home, overlays):
        self.root = root
        self.home = str(home)
        self.overlays = overlays

    def expand(self, text):
        text = text.replace("${HOME}", self.home).replace("$HOME", self.home)
        return re.sub(r"(^|[\s\"'=])~(?=/)", lambda found: found[1] + self.home, text)

    def public(self, entry_id, target):
        adapter = "codex/hooks" if target.startswith("scripts/") else "claude"
        path = os.path.join(self.root, "adapters", adapter, target)
        if not runnable(path):
            raise codexlib.CodexError("%s: target %s missing or not executable" % (entry_id, path))
        return path

    def named(self, command, basename):
        """The path with this file name in a registered command."""
        text = self.expand(command)
        try:
            tokens = shlex.split(text)
        except ValueError:
            tokens = []
        # A nested shell command keeps its path inside one token.
        tokens += re.findall(r"[^\s\"';|&()]+", text)
        return next((t for t in tokens if os.path.basename(t) == basename and os.path.isabs(t)
                     and (not any(c.isspace() for c in t) or os.path.isfile(t))), None)

    def script(self, entry, hook, origin, public_target):
        """-> the script path, or None when an overlay's script is missing."""
        target = entry.get("target")
        if origin is None and "overlay" not in entry:
            return self.public(entry["id"], target)
        wanted = os.path.basename(target or entry["match"].split()[0])
        named = self.named(hook.get("command", ""), wanted) if origin is not None else None
        dirs = [d for d in dict.fromkeys((origin, entry.get("overlay"))) if d is not None]
        local = []
        if target:
            expanded = self.expand(target)
            if os.path.isabs(expanded):
                local.append(expanded)
            else:
                local = [str(d / "adapters" / harness / expanded) for d in dirs for harness in ("codex", "claude")]
        into_root = named is not None and os.path.realpath(named).startswith(os.path.realpath(self.root) + os.sep)
        # A named link into this clone is the public script, which an overlay's own copy replaces.
        candidates = local + [named] if into_root else [named] + local
        found = next((c for c in candidates if c and runnable(c)), None)
        if found:
            return os.path.realpath(found) if into_root and found == named else found
        # Every spelling of an overlay dir: the link and its target.
        inside = named is not None and any(
            named.startswith(base + os.sep) for d in self.overlays for base in (str(d), os.path.realpath(d)))
        if public_target and not inside and target in (None, public_target):
            return self.public(entry["id"], public_target)
        return None


def runnable(path):
    return os.path.isfile(path) and os.access(path, os.X_OK)


class Build:
    def __init__(self, root, home):
        self.root = os.path.abspath(root)
        self.table = Table(Path(self.root), home)
        self.excludes = codexlib.excludes(home)
        self.overlays = codexlib.overlays(home)
        self.resolver = Resolver(self.root, home, self.overlays)
        self.adapter = os.path.join(self.root, "adapters", "codex", "hooks", "codex-adapter.sh")
        self.groups = {}
        self.rows = []
        self.done = set()
        self.missing = {}

    def registered(self):
        found = []
        for overlay in self.overlays:
            path = overlay / "adapters" / "claude" / "settings.json"
            if path.is_file():
                found += registrations(path, overlay)
        plugin = os.path.join(self.root, "adapters", "claude", "plugin")
        for origin, event, matcher, hook in registrations(os.path.join(plugin, "hooks", "hooks.json"), None):
            command = hook.get("command", "").replace("${CLAUDE_PLUGIN_ROOT}", plugin)
            found.append((origin, event, matcher, dict(hook, command=command)))
        return found

    def run(self):
        registered = self.registered()
        for entry in self.table.protected:
            self.emit_protected(entry, registered)
        for origin, event, matcher, hook in registered:
            self.register(origin, event, matcher, hook)
        for entry in self.table.hooks:
            if entry.get("synthetic"):
                self.emit(entry, None, {}, None)
        for hook_id, row in self.missing.items():
            if hook_id not in self.done:
                self.rows.append(row)

    def emit_protected(self, entry, registered):
        if not any(origin is None and event == entry["event"] and names(hook, entry["match"])
                   for origin, event, _, hook in registered):
            raise codexlib.CodexError("%s: protected hook is not in the plugin's hooks.json" % entry["id"])
        if "hooks/" + entry["id"] in self.excludes:
            warn("exclude of protected hook %s ignored" % entry["id"])
        self.emit(entry, entry.get("claude_matcher"), {}, None)

    def register(self, origin, event, matcher, hook):
        for entry in self.table.protected:
            if event == entry["event"] and names(hook, entry["match"]):
                if origin is not None:
                    warn("%s: registration of protected hook %s ignored" % (origin.name, entry["id"]))
                return
        entry = self.table.entry_for(event, matcher, hook)
        if entry is not None:
            self.emit(entry, matcher, hook, origin)
            return
        dispatcher = self.table.dispatcher_for(event, matcher, hook)
        if dispatcher is None:
            command = hook.get("command", "")[:60]
            warn("unclassified hook dropped: %s %s %r" % (event, matcher, command))
            self.rows.append(("unclassified:%s:%s" % (event, command), "dropped", event, "", "not in a hook map"))
            return
        for hook_id in dispatcher["expands"]:
            child = self.table.by_id.get(hook_id)
            if child is None:
                raise codexlib.CodexError("dispatcher %s references unknown hook %s" % (dispatcher["match"], hook_id))
            if not child.get("protected"):
                self.emit(dict(child, event=event), matcher, {}, origin)

    def emit(self, entry, raw_matcher, hook, origin):
        hook_id, event = entry["id"], entry["event"]
        if hook_id in self.done:
            return
        status, reason = entry["status"], entry.get("reason", "")
        matcher, dropped = self.table.translate_matcher(raw_matcher)
        if "codex_matcher" in entry:
            matcher, dropped = entry["codex_matcher"], []
        if not entry.get("protected") and "hooks/" + hook_id in self.excludes:
            status, reason = "dropped", "excluded by an overlay"
        elif status != "dropped" and dropped and not matcher:
            status, reason = "dropped", "no matcher token has a Codex equivalent (%s)" % "|".join(dropped)
        if status == "dropped":
            self.done.add(hook_id)
            self.rows.append((hook_id, "dropped", event, "", reason))
            return
        command = self.command(entry, hook, origin)
        if command is None:
            if entry.get("fail_closed"):
                raise codexlib.CodexError("%s: overlay script of a fail_closed hook is missing" % hook_id)
            warn("%s: overlay script missing; hook dropped" % hook_id)
            self.missing[hook_id] = (hook_id, "dropped", event, "", "overlay script missing")
            return
        self.done.add(hook_id)
        item = {"type": "command", "command": command,
                "timeout": entry.get("timeout") or hook.get("timeout") or self.table.default_timeout}
        message = hook.get("statusMessage") or entry.get("statusMessage")
        if message:
            item["statusMessage"] = message
        limit = entry.get("additionalContextLimit", hook.get("additionalContextLimit"))
        if limit is not None:
            item["additionalContextLimit"] = limit
        self.groups.setdefault((event, matcher), []).append(item)
        if dropped:
            reason = "; ".join(filter(None, (reason, "matcher tokens dropped: " + ", ".join(dropped))))
        self.rows.append((hook_id, status, event, matcher, reason))

    def command(self, entry, hook, origin):
        if entry.get("sub"):
            old, new = entry["sub"]
            base = self.resolver.expand(hook.get("command", ""))
            if old not in base:
                raise codexlib.CodexError("%s: %r not in the registered command %r" % (entry["id"], old, base))
            return base.replace(old, new)
        public = self.table.public.get(entry["id"], {}).get("target")
        path = self.resolver.script(entry, hook, origin, public)
        if path is None:
            return None
        parts = [shlex.quote(self.adapter), "--python", shlex.quote(sys.executable)]
        if entry.get("if_bash"):
            parts += ["--if-bash", shlex.quote(entry["if_bash"])]
        if entry.get("fail_closed"):
            parts.append("--fail-closed")
        for program in entry.get("requires", []):
            parts += ["--require", shlex.quote(program)]
        parts += ["--", shlex.quote(path)]
        return " ".join(parts) + entry.get("suffix", "")

    def report(self):
        for row in self.rows:
            print("\t".join(row))

    def write(self, outdir):
        events = {}
        for (event, matcher), hooks in self.groups.items():
            events.setdefault(event, []).append({"matcher": matcher, "hooks": hooks})
        codexlib.write_text(Path(outdir) / "hooks.json",
                            json.dumps({"hooks": events}, indent=2, ensure_ascii=False) + "\n")
        counts = {"kept": 0, "adapted": 0, "dropped": 0}
        for row in self.rows:
            counts["dropped" if row[1] == "dropped" else
                   "adapted" if row[1] in ("adapter", "extracted") else "kept"] += 1
        print("hooks: kept=%(kept)d adapted=%(adapted)d dropped=%(dropped)d" % counts)


def main(argv):
    parser = argparse.ArgumentParser(prog="build-hooks")
    parser.add_argument("--root", required=True)
    parser.add_argument("--home", required=True)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--out")
    target.add_argument("--report", action="store_true")
    args = parser.parse_args(argv)
    try:
        build = Build(args.root, Path(args.home))
        build.run()
        build.report() if args.report else build.write(args.out)
    except (codexlib.CodexError, OSError, KeyError, TypeError, ValueError) as error:
        sys.stderr.write("build-hooks: %s\n" % error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
