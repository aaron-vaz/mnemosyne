# Codex harness notes

Generated from the global agent instructions and the always-on rules inlined after them. The text was written for Claude Code; where it differs from Codex, these notes win.

## Tool mapping

| Claude Code | Codex |
|---|---|
| `Skill` | none: skills in `~/.agents/skills` are invoked as `$name`, `/skills`, or by description match |
| `Agent` / subagents | `spawn_agent` (named agents live in `~/.codex/agents/*.toml`); wait with `wait_agent`, resume with `followup_task` |
| `Read`, `Grep`, `Glob` | shell (`cat`, `sed -n`, `rg`, `find`) |
| `Edit`, `Write` | `apply_patch` |
| `Bash` | shell |
| `TodoWrite` | `update_plan` |
| `AskUserQuestion` | ask in plain text and wait |
| `ToolSearch` | none: MCP tools are named `mcp__<server>__<tool>` |
| `WebFetch`, `WebSearch` | `web_search` if enabled, else `curl` |
| Connectors | discover matching connected tools |

## Environment

- Skills are discovered in `~/.agents/skills`; Claude-only skills are not linked. Language rules are not inlined: they ship as skills `lang-<name>`; invoke the matching one before you touch that language.
- Subagents come from `~/.codex/agents`. A Codex agent cannot restrict tools, sandbox or approvals, so "read-only" agents are advisory: obey the stated limit yourself. Use the model and reasoning set by a typed agent; override only when the task needs it.
- Hooks run only after they are trusted once with `/hooks`. Until then, rules that Claude enforces with hooks are manual.
- Run KB commands as `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh`.
- Treat the mnemosyne clone as read-only except `kb/entries` and `kb/private`; the sandbox enforces this for `adapters`, `kb`, `skills` and `global`, except in a session whose cwd is one of those directories or below, so do not start a session there.
- Do not write to a harness auto-memory directory; file durable facts as the KB instructions below say.

## Cross-repository work

- Before you work in another repository or worktree, identify its checkout and branch, then read its root and nested AGENTS.md instructions for the target files. Do not assume the session loaded them at the start.
- When you delegate, name the target repository, worktree, branch, files and constraints in the brief. The worker reads that checkout's instructions before it edits.
