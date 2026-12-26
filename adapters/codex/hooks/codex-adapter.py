#!/usr/bin/env python3
"""Run a Claude-shaped hook under Codex:
codex-adapter.sh [--python PATH] [--if-bash ERE] [--fail-closed] [--require PROGRAM]... -- <hook command...>
(--python is read by the launcher.)

Codex stdin JSON -> Claude-shaped stdin for the wrapped hook; wrapped stdout/stderr/exit code
back out. Adapter-internal errors fail open (exit 0), except that --fail-closed (blocking guards)
exits 2 when the wrapped hook cannot start. A block (exit 2) from any wrapped run is never masked.
A --fail-closed guard also gets every shell argv word, and still runs when the filter or the
payload conversion fails. A hook whose --require program is missing is not run: a guard blocks,
anything else is skipped. With no ~/.claude, the Claude directory paths hooks write to are moved
below the Codex state directory. Python 3.9+.
"""
import copy
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

PATCH_FILE_RE = re.compile(r"^\*\*\* (?:(Add|Update|Delete) File|Move to): (.+?)\s*$", re.M)
SHELLS = {"sh", "bash", "zsh", "dash"}
SHELL_FLAG_RE = re.compile(r"^-[A-Za-z]+$")
SHELL_TOOLS = {"Bash", "shell", "local_shell", "exec_command"}
TOOL_CONTEXT_EVENTS = {"PreToolUse", "PostToolUse"}


def note(msg):
    sys.stderr.write("codex-adapter: %s\n" % msg)


def parse_args(argv):
    if_bash = None
    fail_closed = False
    requires = []
    i = 0
    while i < len(argv) and argv[i] != "--":
        if argv[i] == "--if-bash" and i + 1 < len(argv):
            if_bash = argv[i + 1]
            i += 2
        elif argv[i] == "--fail-closed":
            fail_closed = True
            i += 1
        elif argv[i] == "--require" and i + 1 < len(argv):
            requires.append(argv[i + 1])
            i += 2
        else:
            raise ValueError("unknown option %r" % argv[i])
    cmd = argv[i + 1:]
    if not cmd:
        raise ValueError("missing wrapped command after --")
    return if_bash, fail_closed, requires, cmd

def missing_program(requires, fail_closed):
    """-> None when every program is there, else the exit code that replaces the hook run."""
    missing = [program for program in requires if not shutil.which(program)]
    if not missing:
        return None
    names = ", ".join(missing)
    if fail_closed:
        note("%s is missing; blocking the call, because this guard hook cannot check it without %s" % (names, names))
        return 2
    note("%s is missing; hook skipped" % names)
    return 0

def redirect_claude_paths(env):
    """Without ~/.claude, hooks that log or snapshot there would fail or create it."""
    home = env.get("HOME")
    if not home or os.path.isdir(os.path.join(home, ".claude")):
        return
    state = env.get("MNEMOSYNE_CODEX_STATE") or os.path.join(home, ".config", "mnemosyne", "state", "codex")
    env.setdefault("COMMAND_LOG", os.path.join(state, "command-log.txt"))
    env.setdefault("CLAUDE_CONFIG_DIR", os.path.join(state, "claude-compat"))
    try:
        # The log writer does not make its directory.
        os.makedirs(state, mode=0o700, exist_ok=True)
    except OSError as exc:
        note("cannot make %s: %s" % (state, exc))


def patch_text(tool_input):
    if isinstance(tool_input, str):
        return tool_input
    if isinstance(tool_input, dict):
        for key in ("command", "input", "patch", "cmd"):
            val = tool_input.get(key)
            if isinstance(val, str) and PATCH_FILE_RE.search(val):
                return val
        for val in tool_input.values():
            if isinstance(val, str) and "*** Begin Patch" in val:
                return val
    return ""


def bash_command(tool_input, every_word=False):
    """The command text of a shell call. every_word keeps the argv words a shell -c script can
    read as $0, $1, ..., which a guard must see."""
    if not isinstance(tool_input, dict):
        return ""
    cmd = tool_input.get("command")
    if isinstance(cmd, list):
        argv = [str(c) for c in cmd]
        at = shell_script_index(argv)
        if at is None:
            return shlex.join(argv)
        extra = [a for i, a in enumerate(argv) if i not in (0, at) and not SHELL_FLAG_RE.match(a)]
        if every_word and extra:
            return argv[at] + "\n" + shlex.join(extra)
        return argv[at]
    return cmd if isinstance(cmd, str) else ""


def shell_script_index(argv):
    """Where the -c script is in ["bash", <options>, "-c", script, ...], else None. Trailing args are $0/$1..."""
    if not argv or os.path.basename(argv[0]) not in SHELLS:
        return None
    i = 1
    while i < len(argv):
        arg = argv[i]
        if arg in ("-o", "+o"):
            i += 2
        elif arg.startswith("--") or (SHELL_FLAG_RE.match(arg) and "c" not in arg):
            i += 1
        elif SHELL_FLAG_RE.match(arg):
            return i + 1 if i + 1 < len(argv) else None
        else:
            return None
    return None


def variants(payload, every_word=False):
    """Claude-shaped payloads: one per patched file for apply_patch, else exactly one."""
    tool = payload.get("tool_name")
    tool_input = payload.get("tool_input")
    cwd = payload.get("cwd") or os.getcwd()
    if tool == "apply_patch":
        out = []
        for op, path in PATCH_FILE_RE.findall(patch_text(tool_input)):
            v = copy.deepcopy(payload)
            v["tool_name"] = "Write" if op == "Add" else "Edit"
            ti = dict(tool_input) if isinstance(tool_input, dict) else {}
            ti["file_path"] = path if os.path.isabs(path) else os.path.normpath(os.path.join(cwd, path))
            v["tool_input"] = ti
            out.append(v)
        if out:
            return out
        v = copy.deepcopy(payload)
        v["tool_name"] = "Edit"
        return [v]
    v = copy.deepcopy(payload)
    if tool == "spawn_agent":
        v["tool_name"] = "Agent"
    elif tool in SHELL_TOOLS:
        v["tool_name"] = "Bash"
        if isinstance(tool_input, dict):
            v["tool_input"] = dict(tool_input, command=bash_command(tool_input, every_word))
    return [v]


def run_wrapped(cmd, stdin_text, payload, fail_closed=False):
    """-> (exit code, stdout, stderr) of the wrapped hook."""
    env = os.environ.copy()
    redirect_claude_paths(env)
    cwd = None
    if isinstance(payload, dict):
        pcwd = payload.get("cwd")
        if isinstance(pcwd, str) and os.path.isdir(pcwd):
            cwd = pcwd
            env["CLAUDE_PROJECT_DIR"] = pcwd
        if payload.get("tool_name") == "Bash":
            command = bash_command(payload.get("tool_input"))
            # NUL or an oversized value would stop the hook from starting.
            command = command.replace("\0", "")[:65536]
            env["CLAUDE_BASH_COMMAND"] = command.encode("utf-8", "replace").decode("utf-8")
    try:
        proc = subprocess.run(cmd, input=stdin_text.encode("utf-8", "replace"), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env=env, cwd=cwd)
    except (OSError, ValueError) as exc:
        if fail_closed:
            return 2, "", "codex-adapter: guard hook %s could not start (%s); blocked\n" % (cmd[0], exc)
        note("cannot run %s: %s; skipped" % (cmd[0], exc))
        return 0, "", ""
    return proc.returncode, proc.stdout.decode("utf-8", "replace"), proc.stderr.decode("utf-8", "replace")


def parse_json_obj(text):
    try:
        val = json.loads(text)
    except ValueError:
        return None
    return val if isinstance(val, dict) else None


def merge_stdout(outs, event):
    outs = [o for o in outs if o.strip()]
    if len(outs) <= 1:
        return outs[0] if outs else ""
    parsed = [(o, parse_json_obj(o)) for o in outs]
    for _, obj in parsed:
        hso = (obj or {}).get("hookSpecificOutput") or {}
        if hso.get("permissionDecision") == "deny":
            return json.dumps(obj, ensure_ascii=False) + "\n"
    objs = [o for _, o in parsed if o is not None]
    plains = [t.rstrip("\n") for t, o in parsed if o is None]
    if not objs:
        return "\n".join(plains) + "\n"
    merged = copy.deepcopy(objs[0])
    hso = merged.setdefault("hookSpecificOutput", {})
    hso.setdefault("hookEventName", event or "PreToolUse")
    ctx = [(o.get("hookSpecificOutput") or {}).get("additionalContext") for o in objs] + plains
    ctx = [c for c in ctx if c]
    if ctx:
        hso["additionalContext"] = "\n\n".join(ctx)
    sysmsg = [o.get("systemMessage") for o in objs if o.get("systemMessage")]
    if sysmsg:
        merged["systemMessage"] = "\n".join(sysmsg)
    return json.dumps(merged, ensure_ascii=False) + "\n"


def translate_stdout(out, event):
    """Plain stdout is context only on SessionStart/UserPromptSubmit; wrap it elsewhere."""
    if not out.strip() or parse_json_obj(out) is not None:
        return out
    text = out.rstrip("\n")
    if event in TOOL_CONTEXT_EVENTS:
        return json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}},
                          ensure_ascii=False) + "\n"
    if event in ("Stop", "SubagentStop"):
        return json.dumps({"systemMessage": text}, ensure_ascii=False) + "\n"
    return out


def matches(if_bash, variant, fail_closed):
    if variant.get("tool_name") != "Bash":
        return False
    command = bash_command(variant.get("tool_input"))
    if not command:
        return fail_closed  # a guard decides for itself about a shell call with no readable command
    probe = subprocess.run(["grep", "-qE", "--", if_bash], input=command.encode("utf-8", "replace"))
    # grep exits 1 for "no match"; anything above is a broken filter, so a guard still runs.
    return probe.returncode == 0 or (fail_closed and probe.returncode != 1)


def main():
    try:
        if_bash, fail_closed, requires, cmd = parse_args(sys.argv[1:])
    except ValueError as exc:
        options = sys.argv[1:]
        options = options[:options.index("--")] if "--" in options else options
        if "--fail-closed" in options:
            note("%s; blocking guard hook" % exc)
            return 2
        note("%s; hook skipped" % exc)
        return 0
    raw = sys.stdin.read()
    payload = parse_json_obj(raw)
    if payload is None:
        # The filter cannot read this payload: only a guard runs.
        if if_bash and not fail_closed:
            return 0
        blocked = missing_program(requires, fail_closed)
        if blocked is not None:
            return blocked
        rc, out, err = run_wrapped(cmd, raw, None, fail_closed)
        sys.stdout.write(out)
        sys.stderr.write(err)
        return rc

    event = payload.get("hook_event_name")
    try:
        vs = variants(payload, fail_closed)
        if if_bash and not matches(if_bash, vs[0], fail_closed):
            return 0
    except Exception as exc:  # adapter-internal errors only
        if not fail_closed:
            note("conversion failed (%s); hook skipped" % exc)
            return 0
        note("conversion failed (%s); guard runs on the raw payload" % exc)
        vs = [payload]

    blocked = missing_program(requires, fail_closed)
    if blocked is not None:
        return blocked

    rcs, outs, errs = [], [], []
    for v in vs:
        rc, out, err = run_wrapped(cmd, json.dumps(v, ensure_ascii=False), v, fail_closed)
        rcs.append(rc)
        outs.append(out)
        errs.append(err)
    rcs = [1 if r < 0 else r for r in rcs]  # a hook killed by a signal is a failure, not a pass
    rc = 2 if 2 in rcs else max(rcs)
    out = merge_stdout(outs, event)
    if rc == 0:
        out = translate_stdout(out, event)
    sys.stdout.write(out)
    sys.stderr.write("".join(errs))
    return rc


if __name__ == "__main__":
    sys.exit(main())
