# Codex Configuration

Codex CLI adapter for mnemosyne. It installs the instructions, a sandbox profile, command rules, hooks, agents and skills, and the `cdx` launcher. Personal or employer parts come from [overlays](#overlays).

## Status

| Checked with Codex CLI 0.180.0, in a throwaway home | Not checked |
|------------------------------------------------------|-------------|
| `codex features list` loads the generated config | A live interactive session |
| `codex sandbox` follows the profile for writes | Hook trust in the TUI |
| `codex execpolicy check` decides with the generated rules | Hook timing, hook output in a session, agent spawns |
| | The read denies of the sandbox profile |

## Layout

| Path | Content |
|------|---------|
| `install.sh` | Renders, links and merges. The repo-root `install.sh` runs it |
| `build.sh`, `find-python.sh` | Render everything into `STATE/out` |
| `render_config.py`, `config.base.toml`, `models.map` | `config.toml` |
| `render_agents_md.py`, `preamble.md`, `delegation-note.md` | `AGENTS.md` |
| `rules/`, `hooks/`, `agents/`, `skills/` | One generator each |
| `activate.py` | Merges `config.toml` into the live file, and restores it |
| `cdx-lib.sh`, `doctor.sh`, `notify.sh`, `monthly-spend.py` | Launcher, health check, notification, spend status |
| `AGENTS.md` | Fallback instructions for a machine without Python 3.11 |
| `tests/run.sh` | All Codex tests |

## What gets installed where

`STATE` is `${MNEMOSYNE_CODEX_STATE:-$HOME/.config/mnemosyne/state/codex}`. The Codex home is `${CODEX_HOME:-$HOME/.codex}`. Set `CODEX_HOME` for the install when Codex runs with it.

| Destination | Source |
|-------------|--------|
| `<codex home>/AGENTS.md` | link to `STATE/out/AGENTS.md` |
| `<codex home>/hooks.json` | link to `STATE/out/hooks.json` |
| `<codex home>/rules/mnemosyne.rules` | link to `STATE/out/rules/default.rules` |
| `<codex home>/agents/<name>.toml` | links into `STATE/out/agents` |
| `~/.agents/skills/<name>` | links to the repo skills and into `STATE/out/agents-skills` |
| `<codex home>/config.toml` | a real file, merged (see below) |

Also in `STATE`: `backups` (earlier configs), `kb-cache`, `usage` and `session` (the sandbox can write these three).

- The rules link has its own name because Codex loads every `*.rules` file in that directory and appends your "always allow" answers to `default.rules`. That file stays yours.
- A plain `AGENTS.md` or `hooks.json` is moved aside first, as `<name>.pre-mnemosyne`. Any other foreign file or link is left alone with a warning.
- `config.toml` is written last, and only when the hooks link and the rules link are in place.
- `--dry-run` changes nothing. `--links-only` renders and links, and leaves `config.toml` alone.
- The installer refuses a path with a glob character (`[`, `]`, `*` or `?`): your home, the Codex home, `STATE` or the clone. It also refuses a relative `MNEMOSYNE_CODEX_STATE`. It then changes nothing. A restore accepts glob characters.
- The installer skips Codex when there is no Codex home and no `codex` command. It also changes nothing from a clone that does not own the install ([Where mnemosyne lives](../../docs/runbooks.md#where-mnemosyne-lives-and-how-to-move-it)).
- Without Python 3.11 or newer you get the fallback `AGENTS.md` and the repo skills only. The hooks of an earlier install stay.

Steps: [Install or update the Codex config](../../docs/runbooks.md#install-or-update-the-codex-config).

## The config merge

| Part of `config.toml` | Result |
|------------------------|--------|
| A key the generated config sets | Ours. A replaced value of yours is recorded, and comes back when we drop the key |
| An MCP server we set, with the same transport (the same `url`, or the same `command` and `args`) | Your extra keys are kept |
| `model`, `model_reasoning_effort` | Your value wins when you set or changed it |
| `enabled` of an MCP server | Your value wins when you set or changed it |
| A deny row that you added to the profile | Kept |
| `sandbox_mode`, `sandbox_workspace_write` | Removed: either one overrides the named profile |
| Everything else, `[projects]` included | Yours, untouched |

- The install prints each replaced key. `--dry-run` also lists each key that would change. Values are never printed.
- A rewrite drops TOML comments. The backup keeps them.
- Each rewrite first saves the old file as `STATE/backups/config-<n>.toml`.
- A symlinked or invalid `config.toml` is left alone.

To put `config.toml` back as it was before the first write, run from the repo root (Python 3.11 or newer; add `--dry-run` to preview):

```bash
python3 -I adapters/codex/activate.py --restore --home "$HOME" --codex-home "${CODEX_HOME:-$HOME/.codex}"
```

It refuses when the file changed since the install wrote it, and names the backup. It does not remove the links, and the next install writes the config again.

## Sandbox profile

The profile `claude-parity` extends `:workspace`. The network is on. `approval_policy` is `on-request` and `approvals_reviewer` is `auto_review`.

| Access | Paths |
|--------|-------|
| Write | The session cwd, `~/workspaces`, `~/Code`, `kb/entries` and `kb/private` of the clone, `kb-cache`, `usage` and `session` in `STATE`, the mnemosyne monitor state |
| Read only | Everything else by default. Named rows: the clone, the Codex home, the overlays and their files, `STATE` |
| Denied | `~/.ssh`, `~/.gnupg`, `~/.kube`, `~/Library` (Keychains stays readable), `~/.netrc`, `~/.npmrc`, `~/.pypirc`, `~/.docker/config.json` |

- The clone is read-only. Edit mnemosyne itself in a worktree, or approve the write.
- There is **no deny** for the cloud, `gh` and git credential paths (`~/.aws`, `~/.config/gh`, `~/.git-credentials`). Only the guard hook covers them, and it does nothing until you [trust the hooks](#hooks). It checks the command text only. It is best effort: a program that opens the file itself is not stopped. It needs `jq`. Without `jq`, the commands that match this guard are blocked, and the other hooks that need `jq` are skipped.
- A command that an `allow` rule matches runs outside the sandbox.

**The cwd case.** The sandbox gives write on the exact cwd, even where a read row names it.

| Session cwd | Effect |
|-------------|--------|
| The clone root | Files at the top level without their own read row are writable. Subdirectories with a row stay read-only |
| At or below `adapters`, `skills`, `global`, `docs`, `tests`, `.claude-plugin` or `kb` of the clone, an overlay, the Codex home or `STATE` | `cdx` refuses to start, also for a `-C` or `--cd` target |
| `kb/entries`, `kb/private` or `session` in `STATE`, or below them | Starts: the profile makes these writable |
| Your home directory | Writable except the named rows. Do not start a session there |

Only `cdx` refuses these directories. Plain `codex`, started inside a protected directory, can write there.

## Rules

`rules/build_rules.py` turns the merged Claude `permissions` into execpolicy rules. An entry with no exact form goes to `STATE/out/rules/unmapped.md` with the reason. For a denied `Read`, that file also says which layer covers it.

## Hooks

[`hooks/hook-map.json`](hooks/hook-map.json) says which plugin hooks Codex runs and why the others are dropped. Its `_doc` key defines the fields. To see the result on your machine, run from the repo root (Python 3.11 or newer):

```bash
python3 -I adapters/codex/hooks/build_hooks.py --root "$PWD" --home "$HOME" --report
```

Trust the hooks once with `/hooks` in Codex, and again each time `hooks.json` changes. The file names the Python interpreter, so a new Python changes it too. Until you trust them, no hook runs.

## Agents and models

The Claude agent files of the repo and the overlays become Codex agents. A Codex agent cannot restrict tools, so a read-only agent is read-only by instruction only.

`models.map` maps each Claude tier to `model:effort`. `main` sets the session model, `sonnet` the default subagent model, and `agent.<name>` overrides one agent.

## Skills

Invoke a skill with `$name`. `~/.agents/skills` gets:

- each tracked skill of the repo,
- each skill of an overlay,
- one `lang-<name>` skill per path-scoped rule file,
- the skills of enabled Claude plugins, as `skills/plugins.policy` says. This is the only part that reads `~/.claude`, and it is skipped when there is no plugin data.

Plugin skill descriptions are shortened to fit the budget (`SKILLS_BUDGET_TOKENS`, default 10000). `STATE/out/skills-report.txt` lists what was emitted, excluded and why.

## The cdx launcher

Add to your shell rc (bash or zsh):

```bash
source "$HOME/.config/mnemosyne/home/adapters/codex/cdx-lib.sh"
```

| Command | Effect |
|---------|--------|
| `cdx` | Attach to the tmux session of this directory, else offer to resume the last session |
| `cdx -n [name]` | New session |
| `cdx -r` | Pick a session to resume |
| `cdx <prompt>` | New session with that prompt |
| `cdx doctor` | Health check. Exit 1 only on a `FAIL` line |

`cdx` refuses to start without Python 3.11 or newer, and when the install fails while the hooks or rules are missing. Each start runs `codex update`, then renders and relinks. It does **not** rewrite `config.toml`: run `install.sh` after a change to the config, the models or the MCP servers. Without tmux, Codex runs in the terminal. The tmux status shows a monthly spend estimate when `ccusage` is installed.

A session that `cdx` starts with the startup prompt or resumes can rename its own tmux session. Each such launch has its own request file, `STATE/session/.rename-request.XXXXXX`, because a shared file let parallel sessions take each other's names. The path is in the startup prompt and in `CDX_RENAME_REQUEST`; the variable wins, since a resumed transcript holds the path of an earlier launch. A watcher reads the file, never through a link, and removes it when the session ends. The sandbox needs no access to the tmux socket.

| Variable | Effect |
|----------|--------|
| `CDX_MODEL`, `CDX_EFFORT`, `CDX_COMPACT_WINDOW` | Override the config for one launch |
| `CDX_NO_UPDATE=1` | Skip `codex update` |
| `CDX_ALLOW_UNSANDBOXED=1` | Start without a `config.toml` |
| `CDX_PYTHON` | Python 3.11 or newer to use |
| `CDX_DOCTOR_DENY`, `CDX_DOCTOR_ALLOW` | Commands that doctor tests against the rules |
| `CODEX_HOME`, `MNEMOSYNE_CODEX_STATE` | Other Codex home or state directory |

## Overlays

An overlay is a directory in `~/.config/mnemosyne/overlays/` ([Add a private overlay](../../docs/runbooks.md#add-a-private-overlay)). Codex reads these parts. All are optional.

```text
<overlay>/
  global/AGENTS.md
  skills/<name>/SKILL.md
  adapters/claude/agents/  rules/  settings.json  exclude
  adapters/codex/config.toml  hook-map.json  models.map  plugins.policy  lang.tsv
  adapters/codex/preamble.md  delegation-note.md  agent-conventions.md  exclude  cdx.sh
```

Overlays apply in name order.

| File | Merge rule |
|------|------------|
| `config.toml` | Tables merge, scalars and lists replace. Later overlay wins. MCP servers go here |
| `models.map`, `plugins.policy`, `lang.tsv` | A row replaces the row of the same key. Later overlay wins |
| `hook-map.json` | Entries add to the repo map. An `id` replaces the same entry. Later overlay wins |
| `settings.json` | Permissions become rules. A hook becomes a Codex hook only with an entry for it in the overlay's `hook-map.json`; else it is dropped with a warning. Merged as [for Claude Code](../../docs/runbooks.md#add-a-private-overlay) |
| `global/AGENTS.md`, `preamble.md`, `delegation-note.md` | Appended |
| `agent-conventions.md` | A `## <agent name>` section is appended to that agent. All overlays apply |
| `skills`, `agents`, path-scoped rules | The repo wins, then the first overlay |
| Always-on rules | The repo wins, then the last overlay |
| `exclude` (both harness directories) | All are unioned |
| `cdx.sh` | Sourced by `cdx`. May define `cdx_overlay_pre_launch` and `cdx_overlay_install_hint` |

- `config.toml` can use `${HOME}`, `${ROOT}`, `${STATE}`, `${OVERLAY}`, `${KB_PRIVATE}`, `${CODEX_DIR}` and `${XDG_STATE}`.
- A hook entry can list `requires`, the programs the script needs. When one is missing, a `fail_closed` hook blocks and any other hook is skipped.
- Exclude entries: `skills/<name>`, `agents/<file>`, `rules/<file>`, `hooks/<id>`, `mcp/<server>`. An excluded repo skill, agent or path-scoped rule lets an overlay item of the same name take its place. An always-on rule does not.

An overlay can never:

- set `sandbox_mode`, `sandbox_workspace_write`, `profile` or `profiles`;
- change `default_permissions` or `extends`, add another permissions profile, or set `approval_policy = "never"`;
- open a path that the base or another overlay denies;
- make the home, the clone, the overlays, the Codex home or `STATE` writable, beyond what the base already grants;
- use a glob for anything but a deny (a trailing `/**` for a subtree is fine), or a nested table for anything but new denies;
- replace or exclude the protected guard hook.

An error in an overlay file stops the build and names the file. An overlay directory with a glob character (`[`, `]`, `*` or `?`) in its name or path also fails the build.

A child of an overlay can be a link to a place outside the overlay. The sandbox protects the link target only for `adapters/` and `skills/`.

## Switching from another generated install

The installer detects links that another generator made into its own `out` directory. A plain run leaves them all, writes no config, and prints the command.

| Command | Effect |
|---------|--------|
| `install.sh --replace-generated` | Records those links, then installs |
| `install.sh --replace-generated --dry-run` | Changes nothing, and lists what a replace removes |
| `install.sh --restore-generated` | Restores `config.toml` first, then the recorded links and the moved files. When the config step fails, it restores nothing |

`--restore-generated` needs the record of an earlier replace. It is not an uninstall. Without a record, it ends with `nothing restored`.

The config step fails when `config.toml` was edited since the install, when the backup is missing, or when a needed Python 3.11 or newer is not found. The command then restores nothing, keeps every record and ends with `nothing restored`. For an edited config, it also names the backup, if there is one, and prints the commands that finish the restore.

When the config step passes but a link or a moved file stays unrestored, it ends with `partly restored`. This happens when something else now holds the path, or when a file operation fails. It also ends this way when one of the installed links cannot be removed. Steps: [Switch from an old generated install](../../docs/runbooks.md#switch-from-an-old-generated-install).

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| Unsure what is wrong | `cdx doctor` |
| No hook runs | Trust them with `/hooks` |
| Instructions have no effect | Look for `AGENTS.override.md` in the Codex home: Codex reads it instead |
| `WARN` a link names another target | The installer leaves it. Remove it if it is old, then rerun |
| `config.toml not written` | Fix the hooks or rules link that the earlier lines name |
| `cdx` says the hooks cannot run, or the hooks or rules are missing | Install Python 3.11 or newer (or set `CDX_PYTHON`), or run `install.sh` and read its `WARN` lines |
| `cdx` refuses the directory | Start from the clone root or a directory outside the clone and the overlays |
| A skill is missing | Check `skills-report.txt`. A repo skill must be tracked by git |
| `build.sh` says another build holds the lock | Wait for it to end |

## Making changes

Edit the files in the clone, not the links and not `STATE/out`. A new linked file also goes into `install.sh`, `cutover.sh`, `rollback.sh` and `tests/install/run.sh`. Run `bash adapters/codex/tests/run.sh`, and `bash tests/test-install.sh` after a change to `install.sh`.
