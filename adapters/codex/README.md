# Codex Configuration

Codex CLI adapter for mnemosyne: an instruction file and the shared skills.

**Status: UNTESTED with a real Codex CLI.** It is written from the Codex docs. Only the installer is tested. See [Check it on a machine with Codex](#check-it-on-a-machine-with-codex).

## Layout

```
adapters/codex/
├── AGENTS.md     # Instructions Codex reads (points at global/)
├── README.md
└── install.sh    # Link script
```

The skills are not here. They come from the repo-root `skills/`.

## What install.sh links

`install.sh` runs from the repo-root `install.sh`, after the OpenCode one. `--dry-run` previews it. The Codex home is `${CODEX_HOME:-$HOME/.codex}`; set `CODEX_HOME` for the install when Codex runs with it.

- `<codex home>/AGENTS.md` links to `adapters/codex/AGENTS.md`. An existing plain file is moved aside first, as `AGENTS.md.pre-mnemosyne` (with a timestamp suffix when that name is taken).
- Each tracked skill in `skills/` gets its own link, `~/.agents/skills/<name>`. That is the Codex user skills directory.

It never overwrites or deletes a foreign file, directory or link: it warns and skips. A directory that it cannot write also gives a warning, and the rest of the install runs. A dangling link to a skill that left `skills/` is removed. A clone that does not own the install moves and removes nothing (see [Where mnemosyne lives](../../docs/runbooks.md#where-mnemosyne-lives-and-how-to-move-it)). It does nothing (`codex not set up, skipped`) when the Codex home does not exist and there is no `codex` command.

The skill links are skipped, with one info line, when the parent directory of `~/.agents/skills` is itself a mnemosyne clone, or when `~/.agents/skills` resolves into one. `AGENTS.md` is still linked. The clone never lives there; the links are all the installer creates in that directory.

## Instructions

Codex has no documented import. `adapters/codex/AGENTS.md` therefore tells the agent to read `global/AGENTS.md` and `global/persona.md` from the clone first. Shared rules live only in `global/`.

- `AGENTS.override.md` in the Codex home is read first and hides our file. The installer warns when it exists.
- Codex caps the instruction text it loads at 32 KiB (`project_doc_max_bytes`).

## Skills

Codex follows symlinked skill folders. Invoke a skill with `$name`.

- A newer CLI may omit skill descriptions. To keep them, set `omit_skill_descriptions = false` under `[features]` in `config.toml` in the Codex home (`~/.codex/config.toml` by default). The installer does not write config.
- OpenCode also scans `~/.agents/skills`. It keys skills by ID, so it lists each one once, and the copy in `~/.config/opencode/skills` wins.

## Check it on a machine with Codex

1. Run `install.sh` from the repo root and read its WARN lines.
2. Run `ls -la "${CODEX_HOME:-$HOME/.codex}/AGENTS.md" ~/.agents/skills/`. The links point into the clone.
3. Start Codex and ask which instruction files it read.
4. Invoke a skill with `$name`.

## Not included

- Hooks. There is no session-start KB sync and no leak-check judge. Run `kb/mnemosyne sync` by hand.
- Subagent definitions.
- A transcript reader for `kb-learn`.

## Making changes

Edit the files in the clone, not the links.

- Add a new linked file: add it to `install.sh`, to `tests/test-install.sh`, to `contract_links` in `cutover.sh` and to `contract_paths` in `rollback.sh`.
- Add a skill: track it, then rerun `install.sh`.

Run `bash tests/test-install.sh` after any change to `install.sh`.

## Troubleshooting

| Issue | Solution |
|-------|----------|
| WARN: the `AGENTS.md` symlink names another target | The installer leaves it. It relinks only a link into another mnemosyne clone, or a dangling link to a clone that is gone, and only from the clone that owns the install. If it is an old link, remove it yourself and rerun |
| Our instructions have no effect | Look for `AGENTS.override.md` in the Codex home |
| Skill not found | Check the skill is tracked in `skills/`, then rerun `install.sh` and read its WARN lines |
