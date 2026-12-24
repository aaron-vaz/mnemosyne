#!/usr/bin/env python3
"""Writes a Claude JSON config as the public base plus each overlay's deltas, or puts the link to the base back.

Merge: objects merge key by key; permissions.allow/deny/ask are unioned; hooks.<event> lists are concatenated;
every other list and every scalar is replaced by the overlay's value. --exclude-mcp then drops servers.
"""
import argparse
import json
import os
import sys
import tempfile

UNIONED = {("permissions", "allow"), ("permissions", "deny"), ("permissions", "ask")}


def merge(base, over, path=()):
    if isinstance(base, dict) and isinstance(over, dict):
        merged = dict(base)
        for key, value in over.items():
            merged[key] = merge(base[key], value, path + (key,)) if key in base else value
        return merged
    if isinstance(base, list) and isinstance(over, list):
        if path in UNIONED:
            return base + [item for item in over if item not in base]
        if len(path) == 2 and path[0] == "hooks":
            return base + over
    return over


def note(tag, message):
    stream = sys.stderr if tag == "WARN" else sys.stdout
    print("  [ %s ] %s" % (tag, message), file=stream, flush=True)


def read_bytes(path):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def read_object(path):
    with open(path, encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError("not a JSON object")
    return value


def replace_file(path, data):
    """Renames a new file over path, so a symlink there is replaced and its target is never written."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    handle, temp = tempfile.mkstemp(prefix=".mnemosyne.", dir=os.path.dirname(path))
    with os.fdopen(handle, "wb") as out:
        out.write(data)
    os.replace(temp, path)


def drop_servers(merged, names, dest):
    servers = merged.get("mcpServers")
    servers = dict(servers) if isinstance(servers, dict) else {}
    for name in dict.fromkeys(names):
        if servers.pop(name, None) is None:
            note("WARN", "exclude mcp/%s: no such server for %s" % (name, dest))
    if "mcpServers" in merged:
        merged["mcpServers"] = servers

def restore_link(args):
    saved = read_bytes(args.state)
    if saved is None:
        return
    if not os.path.islink(args.dest) and read_bytes(args.dest) not in (None, saved):
        note("WARN", "%s was edited after it was generated, so it is not replaced by the link to %s; "
             "keep what you need, delete the file and rerun" % (args.dest, args.base))
        return
    if args.dry_run:
        note("..", "would put the link %s -> %s back" % (args.dest, args.base))
        return
    if not os.path.islink(args.dest):
        temp = args.dest + ".mnemosyne.%d" % os.getpid()
        os.symlink(args.base, temp)
        os.replace(temp, args.dest)
        note("OK", "%s -> %s linked again (no overlay adds to it)" % (args.dest, args.base))
    os.remove(args.state)


def generate(args):
    try:
        path = args.base
        merged = read_object(path)
        for path in args.overlay:
            merged = merge(merged, read_object(path))
    except (OSError, ValueError) as error:
        note("WARN", "%s is not readable JSON (%s)" % (path, error))
        sys.exit(1)
    if args.exclude_mcp:
        drop_servers(merged, args.exclude_mcp, args.dest)
    data = (json.dumps(merged, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    saved = read_bytes(args.state)
    if os.path.islink(args.dest):
        if not args.ours:
            note("WARN", "%s is a symlink to %s, not ours; not generated" % (args.dest, os.readlink(args.dest)))
            return
    elif os.path.exists(args.dest):
        live = read_bytes(args.dest)
        if live != data and live != saved:
            reason = "was edited after it was generated" if saved is not None else "exists and was not generated here"
            note("WARN", "%s %s; left alone. Move what you want to keep into an overlay, delete the file and rerun"
                 % (args.dest, reason))
            return
        if live == data:
            if saved != data and not args.dry_run:
                replace_file(args.state, data)
            note("OK", "%s: ok, generated file is current" % args.dest)
            return
    if args.dry_run:
        note("..", "would write %s from %s and %d overlay file(s)" % (args.dest, args.base, len(args.overlay)))
        return
    replace_file(args.dest, data)
    replace_file(args.state, data)
    note("OK", "%s written from %s and %d overlay file(s)" % (args.dest, args.base, len(args.overlay)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--dest", required=True)
    parser.add_argument("--state", required=True, help="copy of the last generated output")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--ours", action="store_true", help="dest is a link the installer may replace")
    parser.add_argument("--exclude-mcp", action="append", default=[], metavar="NAME", help="server to drop")
    parser.add_argument("overlay", nargs="*")
    args = parser.parse_args()
    if args.overlay or args.exclude_mcp:
        generate(args)
    else:
        restore_link(args)


if __name__ == "__main__":
    main()
