# Codex Global Instructions

Read `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/global/AGENTS.md` and `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/global/persona.md` first. They are the source of truth for every agent. This file adds only what is specific to Codex. The installer links it only when it finds no Python 3.11 or newer, or when its first render fails and there is no earlier one. If the two disagree, the global files win.

## Differences in Codex

- Codex has no documented import syntax. Open and read both files above yourself.
- Skills come from `~/.agents/skills`. Invoke one by typing or mentioning `$name`, where `name` is the skill's name.
- This install adds no hooks, rules or agents. Run `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/mnemosyne sync` by hand. `MNEMOSYNE_HOME` can be unset; the fallback path covers that.

## Skills written for other harnesses

Map Claude-only tool names by what they do.

| A skill says | Do this |
|--------------|---------|
| `Read`, `Grep`, `Glob`, `Edit`, `Write`, `Bash` | Use your file and shell tools |
| The `Skill` tool, or `/name` | Use `$name` |
| The `Agent` tool, or a `subagent_type` | Use your subagent tool. Without one, do the steps yourself |
| `AskUserQuestion` | Ask in chat |
| `TodoWrite` or the `Task` tools | Use your plan tool, or keep a short list |

## Knowledge base

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --tag <tag> --brief
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh <keyword> --brief
```
