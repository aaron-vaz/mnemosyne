"""Converts the repo's and each overlay's Claude agent files to Codex agent TOML."""
import argparse
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True
import codexlib
from codexlib import CodexError

AGENTS = "adapters/claude/agents"
CONVENTIONS = "adapters/codex/agent-conventions.md"
ROLES = ("opus", "sonnet", "haiku")
EDIT_TOOLS = {"Edit", "Write", "NotebookEdit", "MultiEdit"}
ORCHESTRATOR = "impl-orchestrator"

MODEL_RULES_SECTION = re.compile(r"^## Model rules\n.*?(?=^## |\Z)", re.M | re.S)
MODEL_RULES_ANCHORS = ("model: opus", "model: fable")
CODEX_MODEL_RULES = """## Model rules

- Omit `model` and `reasoning_effort` when you spawn: each typed Codex role has a fixed model. `haiku`, `sonnet` and `opus` in this text are Claude tiers, not Codex parameters.
- If an `implementer` fails twice, return the failure notes to the caller for escalation.
- The `change-reviewer` role already runs on a different model than the `implementer` role.

"""


def warn(message):
    print(f"build-agents: WARNING {message}", file=sys.stderr)


def agent_files(directory):
    """The agent files of one source, by link name."""
    found = []
    for path in sorted(directory.glob("*.md")):
        if path.name.startswith("."):
            continue
        if not path.is_file():
            raise CodexError(f"{path}: not a readable file (dangling link?)")
        found.append(path)
    return found


def sources(root, home):
    """(path, from the repo) per agent name. The first source of a name wins, as in link-items.sh."""
    excluded = codexlib.excludes(home)
    chosen = {}
    for path in agent_files(root / AGENTS):
        if f"agents/{path.name}" not in excluded:
            chosen[path.stem] = (path, True)
    for overlay in codexlib.overlays(home):
        for path in agent_files(overlay / AGENTS):
            if path.stem in chosen:
                warn(f"{path} ignored: {chosen[path.stem][0]} has the same name and wins")
                continue
            chosen[path.stem] = (path, False)
    return chosen


def sections(path):
    """"## <agent name>" -> body of one conventions file."""
    parts = re.split(r"^## +(.*)$", path.read_text(encoding="utf-8"), flags=re.M)
    found = {}
    for name, body in zip(parts[1::2], parts[2::2]):
        name, body = name.strip(), body.strip()
        if name in found:
            raise CodexError(f"{path}: section {name!r} is there twice")
        if not body:
            raise CodexError(f"{path}: section {name!r} is empty")
        found[name] = body
    return found


def conventions(home, names):
    """Agent name -> the bodies of every overlay, in overlay order."""
    found = {}
    for overlay in codexlib.overlays(home):
        path = overlay / CONVENTIONS
        if not path.is_file():
            continue
        for name, body in sections(path).items():
            if name not in names:
                # An excluded or not-yet-added agent is legitimate, so this is not a failure.
                warn(f"{path}: no agent named {name!r}")
                continue
            found.setdefault(name, []).append(body)
    return found


def model_of(meta, models, path):
    override = models.get(f"agent.{meta['name']}")
    if override:
        return override
    role = next((r for r in ROLES if r in meta["model"].lower()), None)
    if role is None:
        raise CodexError(f"{path}: unknown model {meta['model']!r}")
    if role not in models:
        raise CodexError(f"{path}: no models.map row for {role!r} or agent.{meta['name']}")
    return models[role]


def codex_body(name, body, path, from_repo):
    if name != ORCHESTRATOR:
        return body
    section = MODEL_RULES_SECTION.search(body)
    if section and all(anchor in section[0] for anchor in MODEL_RULES_ANCHORS):
        return body[:section.start()] + CODEX_MODEL_RULES + body[section.end():]
    message = f"{path}: no '## Model rules' section with {' and '.join(MODEL_RULES_ANCHORS)!r} to rewrite for Codex"
    if from_repo:
        raise CodexError(message)
    # An overlay's replacement is its own text and may need no rewrite.
    warn(message)
    return body


def footer(name):
    base = ("**Codex notes.** No outward writes (ticket, chat or wiki posts, `gh pr` writes, `gh api` "
            "POST/PATCH/DELETE): return drafts for the caller. Never kill processes by pattern "
            "(`pkill`, `killall`, `xargs kill`); kill by explicit PID. Claude tool names in the text above "
            "map to Codex: Read/Grep/Glob/Bash -> shell commands, Edit/Write -> `apply_patch`. ")
    if name != ORCHESTRATOR:
        return base + "You are a worker: never spawn agents. Return the report in the format specified above."
    return base + (
        "Locate code with `scout`, or directly with shell commands (`rg`, `rg --files`, `sed`). "
        "You may spawn the Codex agents `implementer`, `quick-editor`, `test-runner`, `scout` and `change-reviewer` "
        "using `spawn_agent` with `agent_type` set to that role; spawn nothing else. "
        "Omit `model` and `reasoning_effort`: each typed role uses its own fixed definition. "
        'Pass `fork_turns="none"` in every `spawn_agent` call, so that `change-reviewer` and the workers start without '
        "your conversation, and put everything the agent needs into its message. "
        "Return the report in the format specified above.")


def tool_list(meta, path):
    tools = meta.get("tools") or []
    if isinstance(tools, str):
        tools = [t.strip() for t in tools.split(",") if t.strip()]
    return tools


def parse(path):
    meta, body = codexlib.split_frontmatter(path.read_text(encoding="utf-8"))
    if meta is None:
        raise CodexError(f"{path}: no terminated frontmatter")
    for key in ("name", "description", "model"):
        if not isinstance(meta.get(key), str) or not meta[key]:
            raise CodexError(f"{path}: missing field {key!r}")
    if meta["name"] != path.stem:
        raise CodexError(f"{path}: name {meta['name']!r} does not match the file name")
    body = body.strip("\n")
    if not body.strip():
        raise CodexError(f"{path}: empty body")
    return meta, body


def convert(path, from_repo, models, extra):
    meta, body = parse(path)
    name = meta["name"]
    model, effort = model_of(meta, models, path)
    tools = tool_list(meta, path)
    parts = []
    if tools and not EDIT_TOOLS & set(tools):
        parts.append("**Read-only agent (advisory in Codex, not enforced).** Do not create, edit, move or delete "
                     "project files or change git state (commits, checkouts, resets). Allowed tools in the Claude "
                     f"definition: {', '.join(tools)}.")
    parts.append(codex_body(name, body, path, from_repo))
    parts += [f"**Conventions.** {text}" for text in extra.get(name, [])]
    parts.append(footer(name))
    return codexlib.toml_dumps({
        "name": name,
        "description": meta["description"],
        "model": model,
        "model_reasoning_effort": effort,
        "developer_instructions": "\n\n".join(parts) + "\n",
    })


def build(root, home, out):
    chosen = sources(root, home)
    if not chosen:
        raise CodexError(f"no agent files in {root / AGENTS} or the overlays")
    models = codexlib.models(root, home)
    extra = conventions(home, chosen)
    rendered = {name: convert(path, repo, models, extra) for name, (path, repo) in sorted(chosen.items())}
    dest = out / "agents"
    for name, text in rendered.items():
        codexlib.write_text(dest / f"{name}.toml", text)
    for stale in dest.glob("*.toml"):
        if stale.stem not in rendered:
            stale.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("--root", "--home", "--out"):
        parser.add_argument(name, required=True)
    args = parser.parse_args()
    try:
        build(Path(os.path.realpath(args.root)), Path(os.path.abspath(args.home)), Path(os.path.abspath(args.out)))
    except (CodexError, OSError, UnicodeError) as error:
        sys.exit(f"build-agents: {error}")


if __name__ == "__main__":
    main()
