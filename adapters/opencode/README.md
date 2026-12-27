# OpenCode Configuration

OpenCode config for mnemosyne: instructions, settings, skills, snippets and a learnings file. `install.sh` links it into `~/.config/opencode/`.

## Layout

```
adapters/opencode/
├── AGENTS.md          # OpenCode-specific instructions (read global/AGENTS.md first)
├── agents.d/          # Reference modules (not linked; read from the clone)
├── settings.json      # OpenCode settings
├── plugin/index.js    # OpenCode plugin: agents, default model, MCP (linked)
├── opencode.jsonc     # npm plugin list, deny rules of plan and review (linked)
├── opencode.json      # Not linked
├── install.sh         # Link script
├── skills/            # Skills (linked)
├── extra-skills/      # Skills nobody links (manual use, see below)
├── snippet/           # Config snippet (linked)
└── learnings/         # Learnings file (linked)
```

## What install.sh links

`install.sh` runs from the repo-root `install.sh`. It links these into `~/.config/opencode/`:

- `plugins/mnemosyne`: a link to the `plugin/` directory.
- `opencode.jsonc`: the installer never moves your own `opencode.jsonc` aside. It skips it with a warning, prints an `opencode plugin add <name>` hint for each plugin and tells you to copy its `agents` block.
- `AGENTS.md`, `settings.json`: an existing plain file is moved aside as `<name>.pre-mnemosyne`.
- `skills`, `snippet`, `learnings`: one directory link each. When `skills` is already a real directory, the installer makes one link per skill inside it instead, and removes a dangling link to a skill that left `skills/`.

It never changes a regular `opencode.json`. When `opencode.json` is still a link to the file in this directory (of this clone, of a clone it takes over, or a dangling link to that path or to its path in the old dotfiles layout), the installer replaces the link with your newest `opencode.json.pre-mnemosyne*` backup, else `opencode.json.pre-agent-home`. With no backup it only removes the link.

It skips a conflicting file or link with a warning. An unwritable `plugins` or `skills` directory also gets a warning, and the rest is still linked. It does nothing when OpenCode is not set up (no `~/.config/opencode` and no `opencode` command).

`agents.d/` and `extra-skills/` are not linked.

## Plugin

The plugin and `opencode.jsonc` need OpenCode 2 (tested with 2.6.7). Update OpenCode before you rerun `install.sh`.

`plugin/index.js` is an OpenCode 2 server plugin with the id `mnemosyne`. OpenCode discovers it in `~/.config/opencode/plugins/` and resolves `@opencode/plugin` itself, so there is no `npm install` step.

It sets:

- the `build`, `plan` and `review` agents,
- the default model,
- the `aws-mcp` MCP server.

To change models, edit `plugin/index.js`.

A plugin cannot do these:

- Load npm plugins. `opencode.jsonc` lists them: `cc-safety-net`, `envsitter-guard`, `opencode-notify`.
- Keep the deny rules of `plan` and `review` above a global `permissions` allow. `opencode.jsonc` repeats those rules.
- Set `"update": "disable"`. Set it in your own `opencode.json`.

Keep other keys out of `opencode.jsonc`, because its scalar values win over your `opencode.json`. OpenCode combines the arrays of both files.

Precedence:

- Agents and model: your `opencode.json` applies after the plugin, so your settings win, except over the deny rules of `plan` and `review` (see Permissions).
- MCP: the plugin runs after the config, so it adds `aws-mcp` only when you have no server of that name.
- Permissions: the deny rules of `plan` and `review` come from `opencode.jsonc` and win over a global `permissions` allow in your files and in project files. Rules for `plan` or `review` in your own `~/.config/opencode/opencode.json` therefore lose against these denies. A project file can still change them with its own `agents.plan.permissions` or `agents.review.permissions` rules, which apply later.
- If the installer keeps your own `opencode.jsonc`, ours is not linked, and a global allow cancels the deny rules of the plugin. Copy the `agents` block into your file.

Not included: `tokenscope` (not on npm), `opencode-worktree` (no plugin entry point) and the empty `go` provider stub.

`opencode.json` in this directory is not linked. It stays until every machine has rerun `install.sh`, because older links point at it.

### Check it

The server and the client need the same `OPENCODE_PASSWORD`. Pick a free port for `N`.

```bash
export OPENCODE_PASSWORD="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
opencode serve --port N &
server=$!
for _ in 1 2 3 4 5 6 7 8 9 10; do
  sleep 2
  opencode --server http://127.0.0.1:N api get /api/plugin | grep mnemosyne && break
done
kill "$server"
```

Before the `kill`, also query `/api/agent`, `/api/mcp` and `/api/skill`. The result can be empty while OpenCode loads, so the loop tries again.

## Instructions

OpenCode reads `~/.config/opencode/AGENTS.md`, which links to `adapters/opencode/AGENTS.md`. OpenCode has no documented import. That file therefore tells the agent to read `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/global/AGENTS.md` and `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/global/persona.md` first. It also tells the agent to read each overlay's `global/AGENTS.md` ([docs/runbooks.md](../../docs/runbooks.md#add-a-private-overlay)). Shared rules live only in `global/`. `AGENTS.md` here keeps the OpenCode differences: modes, Kotlin test style and the `agents.d/` references.

## Knowledge base

The KB is shared. Search it with the canonical script:

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh <keyword> --brief
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --tag <tag> --brief
```

`kb/install.sh` also links the KB to `~/.opencode/kb` when that directory exists. Nothing in the OpenCode docs depends on that link.

## Skills

`skills/` is linked as one directory. When `~/.config/opencode/skills` is a real directory, each skill gets its own link in it.

- OpenCode only: `agents-md-validator`, `find-skills`, `jvm`, `learnings`.
- Shared: `adversarial-review`, `checkpoint`, `conventional-commits`, `deslop`, `graphify`, `grill-me`, `investigation-intake`, `jira-writing`, `junior-review-walkthrough`, `kotlin-review`, `mac-handoff`, `pickup`, `pr-review`, `rex`, `self-review`, `session-archiver`, `skelly`, `skill-audit`, `tech-discovery`, `web-design-guidelines`.

Each shared skill is a relative link to `../../../skills/<name>`, the source that every harness shares. Edit it there. `tests/test-install.sh` fails when a tracked shared skill has no link.

OpenCode also scans `~/.agents/skills`, where the [Codex adapter](../codex/README.md) links the shared skills and its overlay, language and plugin skills. OpenCode keys skills by ID, so it lists each one once, and the copy in `~/.config/opencode/skills` wins.

`extra-skills/` holds `jvm` and `react-best-practices`. No installer links it. `jvm` also exists in `skills/` with different content, so linking it would collide. To use one, copy or link it by hand, for example:

```bash
ln -s ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/adapters/opencode/extra-skills/react-best-practices ~/.config/opencode/skills/react-best-practices
```

When `~/.config/opencode/skills` is a link to `skills/`, that command writes into the repo. Commit or remove the new link afterwards.

## Learnings

`learnings/learnings.json` is a deprecated pointer. New knowledge goes in the KB. See `agents.d/AGENTS.learnings.md`.

## Making changes

Edit the files in the clone, not the links. Changes are live at once. Restart OpenCode if an edit to `plugin/index.js` or `opencode.jsonc` does not show.

- Add a skill: for OpenCode only, create `skills/<name>/SKILL.md`; the directory link picks it up (with a real `skills` directory, rerun `install.sh`). Every tracked shared skill needs a relative link: `ln -s ../../../skills/<name> skills/<name>`.
- Add a new linked file or directory: add it to `install.sh`, to `tests/test-install.sh`, to `contract_links` in `cutover.sh` and to `contract_paths` in `rollback.sh`.

Run `bash tests/test-install.sh` after any change to `install.sh`. Run `bash tests/test-cutover.sh` after any change to `cutover.sh` or `rollback.sh`.

## Troubleshooting

| Issue | Solution |
|-------|----------|
| Link missing | Re-run `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/install.sh` and read its WARN lines |
| Config not loading | Check `ls -la ~/.config/opencode` |
| Agents or `aws-mcp` missing | Check the `~/.config/opencode/plugins/mnemosyne` link, then [check the plugin](#check-it) |
| npm plugins missing | Your own `opencode.jsonc` was skipped: run `opencode plugin add <name>` for each plugin |
| Wrong model | Your `opencode.json` wins over the plugin; else edit `plugin/index.js` |
| `plan` or `review` can edit | Look for `agents.plan` or `agents.review` permissions in the project's config: they win over ours. If your own `opencode.jsonc` was kept, copy the `agents` block from ours into it |
| Skill not found | Check the directory exists in `skills/` |
| Changes not showing | Edit the clone, not a copy |

## See also

- [OpenCode documentation](https://opencode.ai/docs)
- `agents.d/AGENTS.config.md`: config reference
