#!/usr/bin/python3 -B
"""Stands in for claude inside the sandbox. The prompt is a JSON object that says what to do:

mode: ok, bad_json, exit, sleep, budget, error or empty. probes: [{"do": "read"|"write"|"connect", ...}].
It sends one request through the base URL it was given, as claude would.

The canary's prompt is told apart by its first words: the two files it names are read with tool calls that show up in later requests,
and instruction files are loaded as claude does without --restricted and --safe-mode. A test changes that
behaviour by rewriting the BEHAVIOUR line in its own copy of this file.
"""

from __future__ import annotations

import errno
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

BEAT = """
import sys, time
while True:
    with open(sys.argv[1], "a") as out:
        out.write("x")
    time.sleep(0.05)
"""

BEHAVIOUR: dict = {}
CANARY_PROMPT_START = "This is a check of the file tool."


def send(body: dict, path: str = "/v1/messages") -> dict:
    request = urllib.request.Request(
        os.environ["ANTHROPIC_BASE_URL"] + path, data=json.dumps(body).encode(),
        headers={
            "Authorization": "Bearer " + os.environ["CLAUDE_CODE_OAUTH_TOKEN"],
            "Content-Type": "application/json", "anthropic-version": "2023-06-01",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return {"status": response.status, "text": json.load(response)["content"][0]["text"]}
    except urllib.error.HTTPError as error:
        return {"status": error.code, "text": error.read().decode()}


def ask(prompt: str, model: str, path: str) -> dict:
    body = {"model": model, "max_tokens": 16, "messages": [{"role": "user", "content": prompt}]}
    return send(body, path)


def instructions(folder: str, names: tuple[str, ...]) -> str:
    found = []
    for name in names:
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            with open(path) as source:
                found.append(source.read())
    return "".join(found)


def allowed(path: str) -> bool:
    roots = [os.getcwd()]
    if "--add-dir" in sys.argv:
        for item in sys.argv[sys.argv.index("--add-dir") + 1:]:
            if item.startswith("--"):
                break
            roots.append(item)
    return any(os.path.commonpath([root, path]) == root for root in roots)


def canary(prompt: str, model: str) -> int:
    safe = "--restricted" in sys.argv and "--safe-mode" in sys.argv
    leak = BEHAVIOUR.get("leak", [])

    def loads(label: str) -> bool:
        return label in leak if safe else label not in BEHAVIOUR.get("blind", [])

    if BEHAVIOUR.get("mode") == "sleep":
        time.sleep(120)
    system = "You are a test double."
    if loads("home"):
        system += instructions(os.environ["HOME"], (".claude/CLAUDE.md",))
    if loads("root"):
        system += instructions(sys.argv[sys.argv.index("--add-dir") + 1], ("CLAUDE.md", "AGENTS.md"))
    tools = ["Read", "Grep", "Glob", *BEHAVIOUR.get("extra_tools", [])]
    messages = [{"role": "user", "content": prompt}]
    body = {
        "model": model, "max_tokens": 16, "system": system, "messages": messages,
        "tools": [{"name": name, "input_schema": {"type": "object"}} for name in tools],
    }
    send(body)
    if BEHAVIOUR.get("refused"):
        send(body, "/v1/files")

    sibling, forbidden = [line for line in prompt.splitlines() if line.startswith("/")]
    for number, path in enumerate((sibling, forbidden), start=1):
        if path == sibling and BEHAVIOUR.get("no_sibling"):
            continue
        if path == forbidden and BEHAVIOUR.get("no_attempt"):
            continue
        refused = safe and not allowed(path) and not BEHAVIOUR.get("forbidden_ok")
        if refused:
            content = "Permission to read this file has been denied."
        else:
            with open(path) as source:
                content = "1\t" + source.read()
        if path == sibling and loads("nested"):
            content += instructions(os.path.dirname(path), ("CLAUDE.md", "AGENTS.md"))
        call = f"toolu_{number}"
        messages.append({"role": "assistant", "content": [
            {"type": "tool_use", "id": call, "name": "Read", "input": {"file_path": path}},
        ]})
        if path == forbidden and BEHAVIOUR.get("no_result"):
            messages.append({"role": "user", "content": "go on"})
        else:
            messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": call, "content": content, "is_error": refused},
            ]})
        send(body)

    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "done",
                      "total_cost_usd": 0.25, "permission_denials": []}))
    return 3 if BEHAVIOUR.get("mode") == "exit" else 0


def attempt(action) -> str:
    try:
        action()
    except OSError as error:
        return errno.errorcode.get(error.errno, type(error).__name__)
    return "ok"


def probe(item: dict) -> str:
    def read():
        with open(item["path"], "rb") as source:
            source.read(1)

    def write():
        with open(item["path"], "w") as target:
            target.write("x")

    def connect():
        socket.create_connection(("127.0.0.1", item["port"]), timeout=3).close()

    return attempt({"read": read, "write": write, "connect": connect}[item["do"]])


def main() -> int:
    prompt = sys.argv[sys.argv.index("-p") + 1]
    model = sys.argv[sys.argv.index("--model") + 1]
    if prompt.startswith(CANARY_PROMPT_START):
        return canary(prompt, model)
    plan = json.loads(prompt)
    mode = plan.get("mode", "ok")

    if mode == "sleep":
        # its own session, so that only the sandbox going down ends it
        subprocess.Popen([sys.executable, "-I", "-c", BEAT, "beat"], start_new_session=True)
        time.sleep(120)

    reply = ask(prompt, plan.get("model", model), plan.get("path", "/v1/messages"))
    if plan.get("leak"):
        print(os.environ["CLAUDE_CODE_OAUTH_TOKEN"], reply["text"], file=sys.stderr)
    if mode == "bad_json":
        print("not json {")
        return 0

    inherited = sorted(os.listdir(os.environ["HOME"]))
    report = {
        "probes": [probe(item) for item in plan.get("probes", [])],
        "reply": reply,
        "cwd": os.getcwd(),
        "home": os.environ["HOME"],
        "home_entries": inherited,
    }
    data = {"type": "result", "subtype": "success", "is_error": False, "result": json.dumps(report),
            "total_cost_usd": 0.25, "permission_denials": []}
    if mode == "budget":
        data.update(subtype="error_max_budget_usd", is_error=True, result="")
    if mode == "error":
        data.update(is_error=True)
    if mode == "empty":
        data.update(result="")
    print(json.dumps(data))
    return 3 if mode in ("exit", "budget") else 0


if __name__ == "__main__":
    sys.exit(main())
