# adapters/claude

Claude Code config: `settings.json`, `CLAUDE.md`, hooks, agent definitions, rules, references, startup prompts and tests. `install.sh` links them into `~/.claude`. Reference: [README.md](README.md).

## Entry points

- `settings.json`: permissions, env, model, status line (`statusLine` only; subagent rows come from the agents mod). Linked, so an edit here changes the live config.
- `plugin/`: the hooks, as the `mnemosyne` plugin (`plugin/hooks/hooks.json`), so they load even where `settings.json` is not linked. It loads in place from the clone.
- `mods/`: the `mnemosyne-agents` and `mnemosyne-health` mod plugins (subagent rows, health row and the five-tab `/mnemosyne` pane with the Proposals tab). The health mod writes only the review marks file and submits one fixed prompt, when Investigate is pressed. Steps: [runbook](../../docs/runbooks.md#change-a-claude-code-mod).
- `hooks/`: scripts that read the tool payload as JSON on stdin ([`references/hooks.md`](references/hooks.md), "Hook Input Contract").
- `agents/`, `rules/`, `references/`, `startup/`, `scripts/`, `workflows/`.
- `CLAUDE.md`: Claude-only text. It imports `global/` with relative paths.
- `install.sh` links an explicit list of files and directories, not a glob. `link-items.sh` links every item of one kind (skills off macOS; agents, rules, references, scripts, workflows and skills with an overlay, see `docs/runbooks.md`).
- Steps for a hook: [runbook](../../docs/runbooks.md#add-or-change-a-claude-code-hook).

## Test

```bash
bash adapters/claude/tests/<name>-mechanical.sh   # one suite, from an installed home
bash adapters/claude/tests/mods-mechanical.sh    # the mods (skips without claude 2.1.326 or newer)
bash tests/test-install.sh                        # the installer, in a fake home
```

## Traps

- The mechanical tests run against `~/.claude` and `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb`, not against a development clone.
- `hooks/run-claude-config-tests.sh` denies a `git commit` when any `~/.claude/tests/*.sh` fails and files here are staged, or changed in any way and the command is not a plain index-only commit.
- There is no `~/.claude/AGENTS.md` link on purpose: Claude Code would load the global text twice. Keep the `CLAUDE.md` imports relative.
- This directory's `AGENTS.md` is not in the installer's list, so it is not linked. Keep it so.
