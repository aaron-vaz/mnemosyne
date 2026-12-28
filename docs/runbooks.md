# Runbooks

Numbered steps for the tasks that repeat in this repo. Rules and reasons live in the linked docs; this file sequences them. Commands run from the repo root unless a path starts with `~`. A machine's checkout is a clone next to the dotfiles repo, `~/Code/shell/mnemosyne` by default; agents reach it through `~/.config/mnemosyne/home`. A clone at another path works the same, hooks included, because every script finds the repo from its own location.

## Set up a new machine

1. Clone the repo next to the dotfiles repo (the dotfiles installer does this). For another path, or a machine that still has a clone at `~/.agents`, follow [Where mnemosyne lives and how to move it](#where-mnemosyne-lives-and-how-to-move-it) instead. <!-- legacy ~/.agents -->

   ```bash
   git clone <origin> ~/Code/shell/mnemosyne
   ```

2. Optional: set the private KB store (see [Set up the private KB store](#set-up-the-private-kb-store)) and the repos to guard against leaks (see [Add a public repo to the leak guard](#add-a-public-repo-to-the-leak-guard)) before the first install, so one run does all of it.
3. Preview, then install:

   ```bash
   ~/Code/shell/mnemosyne/install.sh --dry-run
   ~/Code/shell/mnemosyne/install.sh
   ```

4. Verify: the output ends with `mnemosyne installed`. Any `WARN` line names a skipped conflict (a failed `schedule` step is only a warning too). Then run `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh never-guess-identifiers --brief`: it prints one row (a listing with no query is not capped by `--limit`).
5. Before `mnemosyne installed`, the owning clone lists each optional per-machine step that is not done, with the command or the section here that does it (no list means all are done; `--dry-run` prints it too, without the private store when `private-url` names one to clone). The reviewer token counts only at `~/.config/agent-evals/claude-token`, the path the scheduled job reads; `AGENT_EVALS_CONFIG_DIR` is ignored here. The steps: [Set up the private KB store](#set-up-the-private-kb-store), the repo list and the judge in [Add a public repo to the leak guard](#add-a-public-repo-to-the-leak-guard), the reviewer token in [Rotate the reviewer token](#rotate-the-reviewer-token) and [Set up semantic search](#set-up-semantic-search).

What the installer links, for each harness that is present:

- Claude Code (`~/.claude`): `CLAUDE.md`, `persona.md`, `settings.json`, `mcp.json`, `README.md`, `agents`, `hooks`, `rules`, `references`, `scripts`, `startup`, `tests`, `workflows`, `skills` and `kb`, plus `~/.mcp.json`. It also creates the empty `sessions`, `learnings`, `logs`, `ideas` and `costs` directories, and installs the hooks plugin `mnemosyne@mnemosyne` with the `claude` CLI (a warning when `claude` is not on `PATH`; `MNEMOSYNE_CLAUDE_BIN` names another binary). After the hooks plugin it installs the mods `mnemosyne-agents` and `mnemosyne-health` (a failure only warns) and deletes the cache of the removed subagent tracker, `${CLAUDE_CONFIG_DIR:-~/.claude}/state/subagents`. A clone that does not own the install installs neither and deletes nothing: it only reports.
- The unattended reviewer job, for the owning clone: a launchd agent on macOS or a systemd user timer on Linux, both running `kb-learn run --if-due` through the stable symlink. It does nothing without the reviewer token file. See [Schedule the reviewer](#schedule-the-reviewer).
- OpenCode (`~/.config/opencode`): `AGENTS.md`, `settings.json`, `opencode.jsonc`, `plugins/mnemosyne`, `skills`, `snippet` and `learnings`. A real `skills` directory gets one link per skill. `agents.d` and `extra-skills` are not linked. The plugin and `opencode.jsonc` need OpenCode 2 (tested with 2.6.7); update OpenCode before you rerun `install.sh`. OpenCode reads the KB through `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh`; `kb/install.sh` also links it to `~/.opencode/kb` when that directory exists.
- Codex (`${CODEX_HOME:-$HOME/.codex}`): `AGENTS.md`, `hooks.json`, the rules file and the agents in the Codex home, one link per skill in `~/.agents/skills`, and a merged `config.toml`. See [adapters/codex/README.md](../adapters/codex/README.md).

Pitfalls:

- It is idempotent. It never overwrites or deletes a foreign file or link: a conflict is skipped with a warning. An existing OpenCode `AGENTS.md` or `settings.json` that is a plain file is moved aside as `<name>.pre-mnemosyne` first. An existing OpenCode `opencode.jsonc` or regular `opencode.json` is never moved (see [adapters/opencode/README.md](../adapters/opencode/README.md)). A plain Codex `AGENTS.md` or `hooks.json` is moved aside too, with a timestamp suffix when that name is taken.
- There is no `~/.claude/AGENTS.md` link on purpose. Claude Code also loads `.claude/AGENTS.md` from every ancestor directory including `~`, and `CLAUDE.md` already imports the global file, so the link made it load twice. The installer warns when one exists and leaves it.
- Claude Code is skipped when `~/.claude` does not exist, and OpenCode when neither `~/.config/opencode` nor the `opencode` command exists, and Codex when neither the Codex home nor the `codex` command exists. Start the harness once, then rerun the installer.
- Without `~/.config/mnemosyne/private-url` the private store is skipped with a warning.

## Where mnemosyne lives and how to move it

The clone sits next to the dotfiles repo, `~/Code/shell/mnemosyne` by default, on every machine (Mac, Omarchy, work laptop): there are no per-machine exceptions. The dotfiles installer clones it; by hand, `git clone <origin> ~/Code/shell/mnemosyne`. `~/.agents` is not mnemosyne's home and may hold anything else (work files, a skills directory). The Codex adapter only adds skill links in `~/.agents/skills`. Agents reach the clone through the stable symlink `~/.config/mnemosyne/home`, which `install.sh` keeps pointing at it. <!-- legacy ~/.agents -->

To put the clone somewhere else, or to switch to another clone:

1. Clone it at the new path.
2. Optional: the private store URL and the leak-guard repo list, as in [Set up a new machine](#set-up-a-new-machine), step 2.
3. Preview, then install from that clone (add `--adopt` when another clone already owns the install):

   ```bash
   ~/Code/shell/mnemosyne/install.sh --dry-run
   ~/Code/shell/mnemosyne/install.sh
   ```

4. Verify: the output has `installed from <clone>` and ends with `mnemosyne installed`. `cat ~/.config/mnemosyne/root` prints the clone path (mode 644, one line). `readlink ~/.config/mnemosyne/home` prints the same path. `readlink ~/.claude/CLAUDE.md` points into the clone.
5. Start a new Claude Code session. The first line of the KB context is `mnemosyne root: <clone>`, and the session's shell commands see `MNEMOSYNE_HOME=<clone>`. Check with `echo $MNEMOSYNE_HOME`.

Resolution rules:

- Every script takes the repo from its own location. `MNEMOSYNE_HOME` overrides it when it names a directory that holds `kb/search-kb.sh`; an invalid value is ignored. The existing overrides (`KB_ROOT`, `KB_PRIVATE_DIR`, `KB_ENTRIES_DIR`, `KB_SEARCH`, `KB_LEARN_*`, `AGENT_EVALS_*`) keep their precedence; only their default moved.
- The instruction files say `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/...`, so they work with the variable unset: the fallback is the stable symlink. Where a harness does not set `MNEMOSYNE_HOME` (OpenCode, Codex, a plain shell), the fallback is enough; no profile export is needed.
- `~/.config/mnemosyne/root` (a text file, for tools that read text) and `~/.config/mnemosyne/home` (a symlink, for the paths agents type) are read by tools outside the repo (the dotfiles update, for one). The installer writes them last, and only when they are absent or already name this clone. A regular file or directory at the `home` path is left alone with a warning.
- A second clone: before it writes anything the installer finds the root that owns the install now: the alias file; else the root that the `~/.claude` links point into; else a clone left at the previous default location that holds `kb/search-kb.sh` (see [Move an existing ~/.agents install to the new location](#move-an-existing-agents-install-to-the-new-location)). When that root is not this clone, the run warns, names both roots and the switch command, and leaves the alias file, the stable symlink, the links and the hooks plugin alone (links that are missing are not created either). A machine with no previous root (a fresh one) is owned by the first clone that installs. Rerunning the owning clone's `install.sh` restores a missing alias file or symlink. <!-- legacy ~/.agents -->
- A dead alias root: the alias file names a path that is no longer a clone, and no other root owns the install. A plain `install.sh` then changes nothing, prints `[ WARN ] the alias file <alias path> names <dead root>, which is not a clone any more: this clone, <ROOT>, changes nothing. To take over the install here: <ROOT>/install.sh --adopt`, and exits 0 (`--dry-run` the same), so a dotfiles update carries on. `<ROOT>/install.sh --adopt` takes the install over: it sweeps the dangling links and links. The private store of the dead root is not moved.
- To move the install to the new clone on purpose, run `<clone>/install.sh --adopt`. It writes the alias file and the stable symlink, relinks the links that point into the old root (a link it did not create is never replaced), moves the old root's private store (see the next section) and registers the hooks plugin again from the new clone. Preview with `--adopt --dry-run`.
- A clone path that contains a newline or another control character is refused with exit 2 and nothing is written.
- The evals runner clears `MNEMOSYNE_HOME` for the agent and its scripts (its environment is a whitelist, and the throwaway home holds its own copy of the repo under `home/` of the run). The `kb-learn` reviewer child drops it too.
- Test: `bash tests/test-relocatable.sh`.

## Move an existing ~/.agents install to the new location

For a machine that has a live clone at `~/.agents` (the old default) or at any other previous root. Run the new clone's installer with `--adopt`; `~/.agents` stays a possible migration source, never a target. <!-- legacy ~/.agents -->

1. Close every running agent session (Claude Code, OpenCode, Codex). A session started from the old clone keeps that clone as its root until it ends.
2. Clone the repo next to the dotfiles repo: `git clone <origin> ~/Code/shell/mnemosyne`.
3. Preview: `~/Code/shell/mnemosyne/install.sh --adopt --dry-run`. It prints each link it would move and, when the old root has a private store, `would move the private store <old> to <new>`.
4. Run `~/Code/shell/mnemosyne/install.sh --adopt`.
5. Verify as in the previous section. The private store (`kb/private`, a git clone) is now in the new clone, with its uncommitted edits and untracked files intact. The old clone's `kb/private` is a symlink to it.
6. Near the end, the run prints `left behind: the previous clone <path> ...` when that clone still exists, then the list of optional setup steps that are not done ([Set up a new machine](#set-up-a-new-machine), step 5). Delete that clone yourself once no agent session uses it and you have checked that it holds nothing you need. Deleting it removes only the symlink, never the store. The installer never deletes the clone. On a machine with Codex, rerun `install.sh` from the new clone after you delete the old one: the Codex skill links are made then.

What `--adopt` does with the private store:

- **Order.** The plan comes first: it checks both locations and, when a move is planned, sets `MNEMOSYNE_PRIVATE_FROM` so `kb/install.sh` does not clone a second, fresh store from `private-url`. The child installers run next. The move comes after they succeed, then the alias file and the stable symlink change hands.
- The old root has `kb/private` as a git clone and the new clone has none: it moves it (`mv` on one filesystem; otherwise a copy to a temporary `kb/private.adopt.*` sibling, a check that the copy matches, then a rename and removal of the old store). Then it puts a symlink at the old root's `kb/private`, so a session that still has the old root writes into the live store and never into a plain directory.
- A killed copy removes its `kb/private.adopt.*` staging directory (it holds part of the private store). A kill that cannot run that cleanup (`SIGKILL`, a power cut) leaves one: git ignores it, and the next `--adopt` removes it.
- Both have one: nothing moves and one `WARN` names both paths. Keep one and merge by hand.
- The old root has none: nothing to move.
- The symlink is already in place (a rerun): nothing to do.
- An installer or the move fails: the run exits non-zero and the old store stays where it was. The alias file and the stable symlink still name the old clone, so the old root still owns the install, although a link in `~/.claude` may already point at the new clone. Fix the cause and rerun `--adopt`.

## Update a machine

The dotfiles repo's `up` command does this through its `mnemosyne/update.sh`. Do it by hand when `up` is not an option.

The session-start sync already fast-forwards the clone and the private store, so the entries stay current without `up`: [Keep the KB in sync across machines](#keep-the-kb-in-sync-across-machines). `up` or `install.sh` is still needed to apply install changes, when the health line says "run up to apply the update".

1. Check the checkout. `update.sh` skips the whole update when `git diff --shortstat` shows unstaged changes to tracked files, and it then skips the private store too. It does not see staged or untracked files.

   ```bash
   git -C ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home} status --short
   ```

2. Fast-forward and reinstall (this also refreshes the reviewer job files when they changed):

   ```bash
   git -C ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home} pull --ff-only
   ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/install.sh
   ```

3. Update the private store, when the machine has one:

   ```bash
   git -C ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private pull --ff-only
   ```

4. Verify: `install.sh` ends with `mnemosyne installed` and no `WARN`. `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/audit-kb.sh` ends with a summary; exit 1 means `MISSING METADATA` or `DUPLICATE SLUG` to fix.
5. With Codex: run `/hooks` and trust the hooks again when `hooks.json` changed.

Pitfalls:

- A failed `--ff-only` (local commits) is a stop, not a reason to merge or reset: report it.
- The reinstall also installs the mods `mnemosyne-agents` and `mnemosyne-health` (user scope; a failure warns and does not fail the hooks plugin) and deletes `${CLAUDE_CONFIG_DIR:-~/.claude}/state/subagents`, the cache of the removed subagent tracker. See [Change a Claude Code mod](#change-a-claude-code-mod).
- The reinstall is what links new files. On Linux it also relinks skills one by one, so a new skill reaches the machine only through it.
- Action-reminder claims stored before this update use the old flat layout and are not found. Running sessions get each action reminder once more. No action is needed.
- When the semantic backend is installed, `install.sh` starts a semantic index refresh in the background and does not wait for it. Only the owning clone does this, and `--dry-run` does not.
- The KB index (`kb/index.db`) rebuilds by itself on the next search after entries change. Force it with `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --rebuild-index`.

## Keep the KB in sync across machines

A sync pulls the clone and the private KB store, and pushes the private store, so every machine has the newest entries. It needs no setup: `install.sh` wires the hook.

What runs when:

- The SessionStart hook `adapters/claude/hooks/kb-sync-poke.sh` fires on `startup` and `resume` and starts `kb/mnemosyne sync` detached. It prints nothing and never blocks.
- A run happens at most every 30 minutes per machine. A run inside the interval, or while another run holds the lock, prints `sync: throttled` or `sync: busy` and writes nothing.
- OpenCode has no session-start hook here, and the Codex hooks leave out the sync. On both, run `kb/mnemosyne sync` by hand or from a shell profile.

What a run does to each repo:

- The clone: `git fetch`, then a fast-forward only (a diverged clone is never merged). It is never committed to or pushed.
- The private store (when it is its own git repo): `git fetch`, then a fast-forward when it is only behind. The fast-forward, the commit step and the merge run while the sync holds the reviewer's lock. Then it commits changed KB entry files with `chore(kb): sync entries` (paths come from `git status`, committed with literal pathspecs; nothing else is staged), and pushes when it is ahead. When both sides have commits (diverged), it runs `git merge --no-ff` of the upstream with the message `chore(kb): merge entries from another machine`, but only when the tree is clean after the commit step, every file changed on either side since the merge base is an entry file, and the merge has no conflict. Any conflict or failure runs `git merge --abort` and leaves the repo as it was, with code `diverged`. After a clean merge it pushes. It never forces, rebases, stashes or resets, and it uses your git config as is (hooks included).
- After a pull that changed entries it rebuilds the keyword index, and starts a detached semantic refresh (`search-kb.sh --refresh-semantic`: only changed entries are embedded again, and a missing index is built) when the semantic install exists.
- It never runs an installer. A pull that changed install files writes the `install-needed` marker instead.

Commands:

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/mnemosyne sync            # one run, honours the 30 minute interval
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/mnemosyne sync --force    # ignore the interval
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/mnemosyne sync --dry-run  # show what a run would do from local state; write nothing
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/mnemosyne sync --json     # print the result as JSON
```

State, in `${XDG_STATE_HOME:-$HOME/.local/state}/mnemosyne/sync/` (mode 700):

| File | Role |
|------|------|
| `sync.lock` | Held for a whole run, and by a second run only to find out it is busy |
| `last-run` | Its mtime starts the 30 minute interval |
| `last-result.json` | The last run: `status` (`ok`, `skipped`, `error`), `codes`, `consecutive_failures`, `last_ok` (the finish time of the last `ok` run, or null), `first_run` (the start time of the first run recorded), and per repo (`repo`, `private`) the counts `pulled`, `committed`, `pushed`, `ahead`, `behind` and a `code`. Codes and counts only: no paths, branch names or commit text |
| `install-needed` | Marker: a pull changed install files. Only a successful `install.sh` removes it |
| `semantic.lock` | Held by the detached semantic refresh |

Codes (a repo `code`, or an entry of the top-level `codes`). Status is `error` when any code is a fail, else `skipped` when any is a skip, else `ok`:

| Class | Code | Meaning and fix |
|-------|------|-----------------|
| ok | `ok` | Up to date, or pulled, committed and pushed cleanly |
| ok | `absent` | No private store, or it is not its own repo. Not a skip |
| skip | `worktree` | The clone is a linked worktree. The sync only runs from the main clone |
| skip | `detached` | HEAD is detached. Check out the default branch |
| skip | `no-upstream` | The branch tracks nothing. `git branch --set-upstream-to origin/<branch>` |
| skip | `no-default-branch` | `refs/remotes/origin/HEAD` is unset. Run `git remote set-head origin --auto` in that repo |
| skip | `not-default-branch` | A branch other than the default is checked out. Switch back when its work is done |
| skip | `dirty` | Uncommitted local changes overlap a path the pull would change, so the fast-forward is refused. Commit or stash them by hand. Changes that do not overlap do not block the pull |
| skip | `in-progress` | A merge, rebase, cherry-pick, revert or bisect is in progress in the repo, or a path is unmerged (for example after a `git stash pop` conflict). The sync touches nothing. Finish or abort it by hand (`git merge --abort`, or resolve and commit); the next sync goes on |
| skip | `diverged` | Local and remote both have commits and the sync could not merge them: the clone (never merged), a change to a non-entry file on either side, a dirty tree, or a merge conflict (already aborted). Fix by hand (merge or rebase, then push). Never reset blindly: that loses entries |
| skip | `install-needed` | A pull changed install files. Run `up`, or `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/install.sh`. A successful `install.sh` clears the marker |
| skip | `review-busy` | The reviewer holds its lock, and the private store had entry changes to commit or commits to pull. Nothing is pulled or committed that run (a push of existing local commits still happens). It waits for the next sync |
| fail | `fetch-failed`, `push-failed` | Network, SSH or remote problem. Run the git command by hand in that repo to see the error |
| fail | `push-rejected` | The remote moved. The next sync retries, and after its pull or merge the push goes through |
| fail | `merge-failed`, `commit-failed`, `index-failed` | Run the git or `kb/search-kb.sh --rebuild-index` step by hand to see why |
| fail | `timeout`, `git-missing` | A git call hung, or `git` is not on `PATH` |
| fail | `state-failed` | The state directory, `last-result.json` or the `install-needed` marker is not writable. Make the directory writable |

Turn it off on one machine: set `MNEMOSYNE_SYNC=off` in the environment Claude Code starts with (a shell profile). The hook then exits at once, and `kb/mnemosyne sync` prints `sync: off` and writes nothing. The health Backups card shows `sync-never` (neutral).

The events row: event `sync`, kind `run`, actor `monitor`, status `ok`, `skipped` or `error`, `n` the commits pulled (both repos), `detail` the codes joined by commas (`-` for none). See [Read or reset the events log](#read-or-reset-the-events-log). Throttled, busy, off and `--dry-run` runs write no row.

SSH: the sync uses your git and ssh config as is (keys, agent, `core.sshCommand`, `GIT_SSH_COMMAND`). When no ssh command is configured, it sets `GIT_SSH_COMMAND="ssh -o ConnectTimeout=15 -o ServerAliveInterval=10 -o ServerAliveCountMax=3"` so a dead host cannot hang a run. Command-line `-o` options override the same keys in the ssh config file, so a per-host `ConnectTimeout` there does not apply to the sync. To use your own settings, set `core.sshCommand` in the repo, or `GIT_SSH_COMMAND` or `GIT_SSH` in the environment: any of them replaces the defaults. The sync passes no `BatchMode`. It never prompts: `GIT_TERMINAL_PROMPT=0`, so a remote that needs a password fails with `fetch-failed`.

Verify:

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/mnemosyne sync --force --json
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/mnemosyne status    # the Backups card shows the sync figures
```

`status` is `ok` with no `codes`, or lists the skip you can fix from the table above.

Pitfalls:

- A pull that changed install files is not applied by the sync. Until you run `up`, the health line says "run up to apply the update".
- Only entry files (`*.md` in the store layout of [kb/AGENTS.md](../kb/AGENTS.md)) are committed. Other changes in `kb/private` stay local. They give `dirty` only when they overlap a path the pull would change. Otherwise the pull goes ahead.
- A dirty tree whose changes do not overlap the incoming paths is fast-forwarded, and the local changes stay in place. The clone is never committed to, merged or pushed: with local commits it reports `diverged` and stops. The private store with local commits is merged (only a clean entry-only merge) and pushed.
- Health figures `sync_age_s`, `repo_behind`, `repo_ahead`, `private_behind`, `private_ahead` and `sync_failures` come from `last-result.json`: see [Check Mnemosyne health](#check-mnemosyne-health).

## Move a machine from the dotfiles layout

For a machine on the old layout: `~/.agents` a plain directory and the configs linked into the dotfiles repo. Run it from a clone of this repo that is not at `~/.agents`. <!-- legacy ~/.agents -->

1. Preview:

   ```bash
   ./cutover.sh --dry-run
   ```

2. Run it:

   ```bash
   ./cutover.sh
   ```

   Options: `--source <git url or path>` (default: origin of this clone), `--old-root <dir>` (default: derived from `~/.claude/settings.json`), `--skip-claude-check` (skip the headless `claude` hook check).
3. Verify: the script's own verify step passes. `~/.agents` is the legacy path the cutover leaves the clone at, not where the clone lives now: to move to the one install location, follow [Move an existing ~/.agents install to the new location](#move-an-existing-agents-install-to-the-new-location) from a sibling clone.
4. Undo, if needed, with the meta directory the cutover printed (`~/.agents-cutover-<timestamp>/`):

   ```bash
   ./rollback.sh <meta-dir> --dry-run
   ./rollback.sh <meta-dir>
   ```

Pitfalls:

- On a machine with Codex, the cutover also records the Codex links and `config.toml`. `rollback.sh` removes the links it made and puts `config.toml` back, unless the file changed since the install. `--dry-run` says what stays.
- A changed `config.toml` stays, with the hooks and rules links and the Codex state. Every sandboxed Codex command then fails (the old layout has a symlinked `kb/entries`, which Codex rejects as a writable root) until you run the finishing steps that `rollback.sh` prints. The steps can run again: a config edited since the last run is copied to the meta directory first.
- When hooks that name the new clone stay live (a kept config, or the links of an earlier Codex install), `rollback.sh` links `~/.agents/adapters` into `~/.agents.failed-<timestamp>`. Keep both until the finishing steps are done and, with an earlier install, until its installer ran again (from a mnemosyne clone: `<clone>/adapters/codex/install.sh`, not `install.sh`). Then remove the link with the command that `rollback.sh` prints, which keeps it while `hooks.json` still names it or cannot be read. <!-- legacy ~/.agents -->
- `rollback.sh` removes `~/.config/mnemosyne/root` when the cutover created it, so that an earlier Codex installer from another clone runs again. A file from before the cutover stays; an earlier installer in another clone does nothing until you remove it, and `rollback.sh` says so.
- When another clone owns the install, `rollback.sh` leaves its Codex files and state alone and puts its skill links back into `~/.agents/skills`. It names each link it cannot put back. <!-- legacy ~/.agents -->
- Nothing is deleted. The old `~/.agents` moves to `~/.agents.pre-move-<timestamp>`, per-machine state is copied into the clone, and the retargeted links are recorded in the meta directory. <!-- legacy ~/.agents -->
- On a verify failure the script prints the rollback command and exits non-zero. It does not roll back by itself.
- `rollback.sh` moves the new `~/.agents` to `~/.agents.failed-<timestamp>` and restores the backup. It refuses if the backup is gone. <!-- legacy ~/.agents -->
- Test changes to either script with `bash tests/test-cutover.sh` (fake homes). Never try them against the real home.

## Set up the private KB store

The private store is a separate git clone at `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private`. It is gitignored here and never enters this repo. Per-machine config sits in `~/.config/mnemosyne/`.

1. With an existing store, write its git URL and let the installer clone it:

   ```bash
   mkdir -p ~/.config/mnemosyne
   echo '<private-store-git-url>' > ~/.config/mnemosyne/private-url
   ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/install.sh --dry-run
   ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/install.sh
   ```

2. Without a store yet, make one in place. Use the same tree as the public store ([kb/AGENTS.md](../kb/AGENTS.md)) and give it its own `AGENTS.md` with the project-folder table:

   ```bash
   git init ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private
   mkdir -p ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private/rules ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private/projects ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private/archive
   ```

   Add a remote that is private, then commit and push from that clone.
3. Verify:

   ```bash
   git -C ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private remote -v
   ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --only-private --brief    # lists every private entry; empty for a new store
   ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/audit-kb.sh --only-private
   ```

Pitfalls:

- An existing `kb/private` is left alone, even when it is not a clone. A missing or empty `private-url` skips the store with a warning.
- Commit and push the private store from its own clone. This repo cannot track it, and a public entry never links to a private one.
- The private store also holds `leak-patterns.txt` (see [Add a leak pattern](#add-a-leak-pattern)). Never copy private content into this repo.

## Add a skill

1. Create `skills/<name>/SKILL.md`. Follow a neighbouring skill and track it.
2. Installer-managed skills (`aws-*`, `amazon-bedrock`, `launch-with-aws`, `signing-in-to-aws`, `synced/`, `.trash/`) share `skills/` but are ignored by name in `.gitignore`. Add any new installer-written skill name there.
3. On Linux, run `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/install.sh` so `adapters/claude/link-skills.sh` links it. On macOS the whole `skills` directory is one link, so Claude Code needs nothing more, unless `~/.claude/skills` is a real directory (an [overlay](#add-a-private-overlay) makes it one): then rerun `install.sh` there too.
4. The OpenCode installer links `adapters/opencode/skills/`. Every tracked skill in `skills/` needs a relative link there, or `tests/test-install.sh` fails: `ln -s ../../../skills/<name> adapters/opencode/skills/<name>`. Do not copy it: copies drift. OpenCode-only skills are real directories there. On a machine where `~/.config/opencode/skills` is a real directory, rerun `install.sh` to link a new skill. Nothing links `adapters/opencode/extra-skills/`: its `jvm` shares a name with one in `adapters/opencode/skills/`, so link one by hand if you need it (see `adapters/opencode/README.md`).
5. Codex: after the skill is tracked, rerun `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/install.sh` on every OS (the `cdx` launcher also relinks on start). It links `~/.agents/skills/<name>`.
6. Verify: `bash tests/test-gitignore.sh`, `bash tests/test-install.sh`, `ls ~/.claude/skills/<name>/SKILL.md` and, with Codex set up, `ls ~/.agents/skills/<name>/SKILL.md`.

## Add an agent

1. Create `adapters/claude/agents/<name>.md` with `name` (same as the file name), `description` and `model` in the frontmatter. Follow a neighbouring agent.
2. Codex converts the same file. The model tier picks the Codex model; to override it for this agent, add an `agent.<name>` row to `adapters/codex/models.map`.
3. Run `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/install.sh`.
4. Verify: `ls "${CODEX_HOME:-$HOME/.codex}/agents/<name>.toml"` on a machine with Codex, and `bash adapters/codex/tests/agents/run.sh`.

## Add a KB entry

1. Pick the store and folder with the table in [kb/AGENTS.md](../kb/AGENTS.md). Unsure: `kb/private/`.
2. Copy `kb/TEMPLATE-feedback.md` (types `feedback`, `user`, `reference`, `preference`) or `kb/TEMPLATE.md` (types `project`, `knowledge`) or `kb/TEMPLATE-plan.md` (type `plan`). The slug is the file name minus `.md`. It must be unique across both stores, archive included.
3. Fill the flat frontmatter (`name`, `description`, `type`, `tags`, `status`). Nested or block metadata makes the parsers skip the entry. Keep `description` at 300 characters or fewer: it is the routing text of every `--brief` row. In Claude Code, an Edit or Write that exceeds this is reported at once (`kb-description-limit.sh`); the hook does not see Bash or other writes, and the audit in step 4 catches those.
4. Verify:

   ```bash
   ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/audit-kb.sh --no-private    # public entry; use --only-private for a private one
   ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh <slug> --full
   ```

   The audit must exit 0, and the search must print the entry.

Pitfalls: `critical: true` injects the description at every session start, so keep it rare. A public entry names no employer, private product, internal host or person (see the leak guard below).

## Read and resume KB entries

All commands are `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh`; [kb/README.md](../kb/README.md#search) has the matching rules.

1. Find: `search-kb.sh <words> --brief`. Every word must match; `(partial match)` rows hold only some. `--limit 0` shows all matches.
2. Read a large entry in parts: `<slug> --outline` (size and headings with line numbers), then `--section <heading>` or `--head N`. Use `--full` for small ones.
3. Resume ticket work: `search-kb.sh --resume <ticket>` prints only the `## Resume point` of each matching `type: plan` entry. For another type, read `<slug> --section "Resume point"`.
4. Update the resume point with `kb/write-resume-block.sh <entry-file>`, body on stdin (format: [kb/README.md](../kb/README.md#resume-point)). The `checkpoint` skill does this at every checkpoint.

## Audit and prune the KB

1. Audit both stores. The default is a dry run:

   ```bash
   ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/audit-kb.sh
   ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/audit-kb.sh --no-private    # or --only-private
   ```

   It exits 1 only for `MISSING METADATA` and `DUPLICATE SLUG`. The other findings are warnings: `LONG DESCRIPTION`, `INVALID CRITICAL`, `NESTED SCHEMA`, `UNTAGGED`, `UNFILED`, `MISFILED`, `STALE`, `PRUNE CANDIDATE` and the mandatory-context `WARN`. Unknown flags are ignored without a message.
2. Expire: `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/audit-kb.sh --apply` sets `status: stale` on every active `project`, `knowledge` or `plan` entry whose `expires:` date has passed, and logs it to `kb/audit-log.txt`. It edits with `sed -i.bak` and removes the backup, so it works with BSD and GNU sed. Evergreen types (`feedback`, `user`, `reference`, `preference`) never expire.
3. Prune: the audit never deletes. A stale entry 90 days past its `expires:` date is a `PRUNE CANDIDATE`. Retire it with `git mv` to the same path under `archive/` of its store, in the repo that holds it (public: this repo, private: the private clone). Never rename it. Delete one only when the owner says so.
4. Merge duplicates: fold the content into the entry that stays, fix every `[[duplicate-slug]]` link (`grep -rn '\[\[<slug>\]\]' kb/entries ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private`), then `git rm` the other file. Archiving does not clear a duplicate: archived slugs count.
5. Reindex: the keyword index (`kb/index.tsv`, `kb/index.db`) is generated, gitignored and rebuilt on the first search after a change. Force it with `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --rebuild-index`. The semantic index is separate: `search-kb.sh --refresh-semantic` embeds only the changed entries, and `--rebuild-semantic` deletes the index and embeds all of them (see [Set up semantic search](#set-up-semantic-search)).
6. Verify: the audit exits 0, and `git status --short` shows only the entries you changed (index files are ignored).

## Add a KB action route

A route maps a shell action to feedback entries that the reminder hook shows. Actions: `review`, `pr-create`, `pr-merge`, `gradle`, `test-other`.

1. Confirm the entry exists and is `type: feedback`, `status: active`: `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh <slug> --brief`.
2. Public slugs go in `kb/action-routes.json` (tracked). Slugs of private entries go in `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/action-routes.local.json` (per machine, ignored); it replaces the whole list of each action it names.
3. Never map by broad tags: map reviewed entries by slug.
4. Verify: `bash adapters/claude/tests/kb-action-reminder-mechanical.sh` from an installed home.

## Set up semantic search

Optional. Needs `uv`.

1. `kb/setup-semantic.sh`. It is safe to rerun. It builds a venv and downloads about 64 MB of model weights.
2. `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --refresh-semantic`. The first build takes minutes.
3. Verify: `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --hybrid "a question in your own words"` returns passages. Exit 3 means the backend is missing, and exit 4 means the index needs the rebuild.

Refresh or rebuild: `--refresh-semantic` is the routine one (`install.sh` starts it, and the sync runs it after a pull). It keeps the index, re-embeds only the entries that changed and builds the index if it is missing. A corrupt index file or a mismatched meta table it rebuilds on its own; any other failure stops it with an error. A missing table, or other damage refresh cannot fix, needs `--rebuild-semantic`. A locked or unreadable file needs its cause removed (another process, file permissions) and a retry: a rebuild would re-embed everything for minutes and not fix it. A change of model or schema gives a new index file, so refresh builds that one. `--rebuild-semantic` always deletes the index first and embeds every entry, for minutes: use it to force a clean build. Refresh, rebuild and every semantic search hold the index lock while they run, so each waits for the others.

Query instruction: `search` embeds the query with the bge instruction (`Represent this sentence for searching relevant passages: `, the model card's retrieval prefix), which lifts recall on short questions. Entries are embedded as before, so no reindex is needed. `similar` sends no instruction: kb-learn's query-match threshold (`RETAG_MATCH_COSINE`, used by retag and gap detection) was calibrated on plain queries.

Overrides, paths and removal: [kb/README.md](../kb/README.md) ("Semantic search").

## Edit global instructions

1. `global/AGENTS.md` and `global/persona.md` are the always-loaded text for Claude Code. Edit them there.
2. `global/` stays harness-neutral. Claude-only text (the delegation rules) lives in `adapters/claude/CLAUDE.md`, which imports the global files with the relative `@../../global/AGENTS.md` and `@../../global/persona.md`. Keep the imports relative: they resolve against the symlink target.
3. Codex gets a rendered `AGENTS.md` with `global/` and the always-on rules inlined. Run `install.sh` again after an edit (the `cdx` launcher also renders on start). `adapters/codex/AGENTS.md` is only the fallback for a machine without Python 3.11.
4. OpenCode does not import `global/`. `~/.config/opencode/AGENTS.md` links to `adapters/opencode/AGENTS.md`, a separate file. Edit it too when a rule applies to OpenCode.
5. Verify: `bash tests/test-install.sh` (it checks that the `CLAUDE.md` imports resolve).

## Add a workspace root to the repo index

`~/.claude/_index/` is per machine. It lives outside the repo and no installer touches it, so each machine lists its own workspace roots there. Agents follow every symlink in it (`global/AGENTS.md`, "Repo Discovery").

1. Create the directory: `mkdir -p ~/.claude/_index`
2. Link the root, one link per workspace root, with a short lowercase name: `ln -s <absolute path> ~/.claude/_index/<name>`
3. Verify: `ls -la ~/.claude/_index/` shows the link, and `ls ~/.claude/_index/<name> | head` lists the projects.

```bash
mkdir -p ~/.claude/_index
ln -s "$HOME/workspaces" ~/.claude/_index/workspaces
ls -la ~/.claude/_index/
ls ~/.claude/_index/workspaces | head
```

To remove a root, delete the symlink: `rm ~/.claude/_index/<name>`. Never delete the target.

Pitfalls:

- Use an absolute target. A link to a missing directory shows as broken in `ls -la`.
- Test T2 in `adapters/claude/tests/memory-system-mechanical.sh` needs the `code` link.

## Add a private overlay

An overlay is a directory, usually a symlink into another repo, that adds private instructions, skills and agent config to mnemosyne. Mnemosyne stays primary: an overlay only adds. Every part is optional.

```text
~/.config/mnemosyne/overlays/<name>/
  global/AGENTS.md                     instructions, always loaded
  skills/<skill>/SKILL.md
  adapters/claude/{agents,rules,references,scripts,workflows}/
  adapters/claude/hooks/               not linked; see below
  adapters/claude/settings.json        deltas only
  adapters/claude/mcp.json             deltas only
  adapters/claude/exclude              base parts this machine must not install
  adapters/codex/                      Codex deltas, see "Add a Codex overlay delta"
```

1. Link it: `mkdir -p ~/.config/mnemosyne/overlays && ln -s <absolute path> ~/.config/mnemosyne/overlays/<name>`
2. Preview, then install: `~/.config/mnemosyne/home/install.sh --dry-run`, then without the flag. Rerun it after every change to the overlay's file list, settings or MCP servers, and after every mnemosyne update: with an overlay, new base items and base settings no longer arrive through a directory link. An overlay link whose target is missing stops `install.sh` with exit code 3 before it changes anything. The KB sync marks a pull that changes these items as needing an install.
3. Verify: `ls -l ~/.claude/skills ~/.claude/rules` shows links into the overlay.

Links: with an overlay, `~/.claude/{skills,agents,rules,references,scripts,workflows}` are real directories with one link per item, and the overlay's `global/AGENTS.md` is `~/.claude/rules/overlay-<name>.md`. On a name clash the base item wins, then the first overlay in name order, with a warning. A directory symlink that is not ours is left alone, and nothing is linked into it. A link is ours only when it points into a mnemosyne clone or at an overlay item the installer itself links; a repo with its own `kb/search-kb.sh` does not count. On macOS, a `~/.claude/skills` that is already a real directory now gets one link per skill even without an overlay (before, the installer warned and skipped it). For OpenCode, `adapters/opencode/AGENTS.md` tells the agent to read the overlay instructions; its installer links no overlay skills.

Hooks: overlay scripts run from their own paths, so each repo keeps its own `hooks/lib`. In the overlay's `settings.json`, name them as `$HOME/.config/mnemosyne/overlays/<name>/adapters/claude/hooks/<script>`, a status line script included. `~/.claude/hooks` stays the link to mnemosyne's hooks.

Settings and MCP: when an overlay ships `settings.json` or `mcp.json`, the installer generates `~/.claude/settings.json`, or `~/.claude/mcp.json` and `~/.mcp.json`, from the public file plus the overlays in name order:

- `permissions.allow`, `deny` and `ask` are unioned.
- `hooks.<event>` lists are concatenated.
- Other objects merge key by key.
- Scalars and all other lists replace the base value.

The last output is kept in `~/.config/mnemosyne/state/`. Claude Code edits `settings.json` itself (`/model`, `/config`), and a file that differs from that copy is left alone with a warning. To recover, move what you want to keep into an overlay, delete the file and rerun the installer.

Exclude: one entry per line in the file `exclude` in the overlay's `adapters/claude/`; `#` starts a comment; all overlays' files are unioned. Claude Code and Codex read it; OpenCode ignores it. Codex also reads an `exclude` file in the overlay's `adapters/codex/`, and applies the entries [its own way](../adapters/codex/README.md#overlays).

- `plugins`: no marketplace add and no plugin install. Uninstall plugins installed earlier (`claude plugin uninstall mnemosyne@mnemosyne`, then the two mods) before you add the overlay; afterwards the uninstall edits the generated `settings.json`, so delete that file and rerun.
- `mcp/<name>`: that MCP server is left out of the generated `mcp.json` files, whether the base or an overlay declares it. The installer then generates both files even when no overlay ships `mcp.json`.
- `skills/<name>`, `agents/<file>`, `rules/<file>`, `references/<file>`, `scripts/<file>`, `workflows/<file>`: that base item is not linked, and an overlay item of the same name takes its place.

Where policy blocks local marketplaces, exclude `plugins` and load them by exporting `CLAUDE_CODE_PLUGIN_DIRS` with the colon-separated paths of `adapters/claude/plugin`, `adapters/claude/mods/agents` and `adapters/claude/mods/health` under `~/.config/mnemosyne/home`, or pass it from the launcher that starts tmux.

Remove an overlay: delete its link under `overlays/` and rerun the installer. Its links are dropped and an unedited generated file goes back to the link. A directory the installer made per item goes back to one link once it holds only our links; one you created, or one with your own files in it, stays per item.

### Cut over from a private repo that links these paths

For a machine where parts of `~/.claude` are links into a private repo. The installers leave links and files they do not own alone and only warn, so clear each path first. Set `P` to the private repo's absolute path.

1. Stop the private repo's own installer from linking these paths, or it takes them back on its next run.
2. Record what is linked, for undo: `cd ~/.claude && find . ~/.mcp.json -type l | while read -r l; do printf '%s %s\n' "$l" "$(readlink "$l")"; done > ~/claude-links.before`
3. Move the private parts into the overlay layout and add the overlay. `settings.json` and `mcp.json` hold only the deltas.
4. Remove the links the installer replaces. `rm` removes the link, not the target.

   | Path | Why it must go |
   |------|----------------|
   | `~/.claude/{agents,rules,references,scripts,workflows,hooks,startup,tests}` | linked to mnemosyne (or made real directories) by the installer |
   | `~/.claude/{settings.json,mcp.json,CLAUDE.md}` | linked or generated; the plugin step is skipped while `settings.json` is foreign |
   | `~/.mcp.json` | not generated while it is a link the installer does not own |
   | `~/.claude/AGENTS.md` | the global instructions would load twice |
   | `~/.claude/persona.md`, `~/.claude/README.md` | linked to mnemosyne's files; put a private persona in the overlay's `global/AGENTS.md` |

5. Remove the per-skill links into the private repo, or each one keeps its name and blocks the base or overlay skill:

   ```bash
   for l in ~/.claude/skills/*; do
     [[ -L "$l" && "$(readlink "$l")" == "$P"/* ]] && rm "$l"
   done
   ```

   A private skill the overlay does not provide disappears with its link: add it to the overlay, or link it again after the install.
6. Move a real `~/.claude/kb` aside (`mv ~/.claude/kb ~/.claude/kb.before`): `kb/install.sh` skips a directory. To keep the private entries in the private repo, link their folder as the private store when `kb/private` does not exist: `ln -s "$P"/<entries folder> ~/.config/mnemosyne/home/kb/private`. The KB sync skips a store that is not its own git clone, so commit it with the private repo.
7. Keep the links the overlay does not cover (`commands`, `tooling` and anything else only the private repo has). The installer does not touch them.
8. `~/.claude/hooks` now links to mnemosyne's hooks, so the overlay's `settings.json` must name its own hook scripts by their overlays path, and must not register a hook the mnemosyne plugin already runs.
9. Base items win name clashes. To keep the private item of a clashing name, list the base one in `exclude`.
10. Run `install.sh --dry-run`, read the warnings, then run it without the flag.
11. Verify: `ls -l ~/.claude ~/.claude/skills ~/.mcp.json` shows no unexpected link into `$P`, and `~/.claude/kb/search-kb.sh --all --include-plans --brief` lists the private entries.

## Install or update the Codex config

1. Check that `codex` is on `PATH` (or the Codex home exists), with Python 3.11 or newer and `jq`.
2. Preview, then install (`${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/install.sh` runs the same script):

   ```bash
   ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/adapters/codex/install.sh --dry-run
   ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/adapters/codex/install.sh
   ```

3. Verify: the output ends with `codex configuration installed`. Read each `WARN` line and each `Replaced key` line.
4. In Codex, run `/hooks` and trust the hooks. Do it again each time `hooks.json` changes.
5. Optional: source the [cdx launcher](../adapters/codex/README.md#the-cdx-launcher) from your shell rc.
6. Check the setup: [Check the Codex setup](#check-the-codex-setup).

To put `config.toml` back, see [The config merge](../adapters/codex/README.md#the-config-merge).

## Check the Codex setup

1. Run `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/adapters/codex/doctor.sh` (or `cdx doctor`).
2. Fix each `FAIL` line; it names the command. Read the `WARN` lines. `SKIPPED` means a check needs `codex` or an earlier step.
3. A stale render: run `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/adapters/codex/install.sh`.

## Switch from an old generated install

For a machine whose Codex links point into the `out` directory of another generator.

1. Close every Codex session.
2. Preview: `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/adapters/codex/install.sh --replace-generated --dry-run`. It lists what it removes.
3. Run it without `--dry-run`. It records the old links, then installs.
4. Verify with [Check the Codex setup](#check-the-codex-setup), and trust the hooks with `/hooks`.
5. To go back: `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/adapters/codex/install.sh --restore-generated`. It restores `config.toml` first, then the recorded links and the moved files. It restores nothing when `config.toml` was edited since the install, the backup is missing, or a needed Python 3.11 or newer is not found. It then keeps the records and ends with `nothing restored`. For an edited config, it names the backup, if there is one, and prints the commands that finish the restore. It ends with `partly restored` when a link or a moved file stays unrestored. Keep the old generator's `out` directory until you no longer need this.

## Add a Codex overlay delta

1. In the overlay, add the file under `adapters/codex/`. The file names and merge rules are in [Overlays](../adapters/codex/README.md#overlays).
2. Preview: `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/adapters/codex/install.sh --dry-run`. An error names the overlay file.
3. Run it without the flag. A `config.toml` delta needs this run: `cdx` does not merge the config.
4. A new overlay hook also needs an entry in the overlay's `hook-map.json`, or it is dropped with a warning. Trust the hooks again when `hooks.json` changed.
5. Verify: `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/adapters/codex/doctor.sh`.

## Add or change a Claude Code hook

Details: [adapters/claude/README.md](../adapters/claude/README.md) (hook table) and `adapters/claude/references/hooks.md` ("Hook Input Contract").

1. Put the script in `adapters/claude/hooks/<name>.sh`. It reads the tool payload as JSON on stdin; it does not read `CLAUDE_*` variables. 2. Wire it in the plugin, `adapters/claude/plugin/hooks/hooks.json`, under its event and matcher, with the command `"${CLAUDE_PLUGIN_ROOT}"/../hooks/<name>.sh`.
3. Add a mechanical test `adapters/claude/tests/<name>-mechanical.sh` and a row in the README hook table.
4. Verify: `python3 -m json.tool adapters/claude/plugin/hooks/hooks.json > /dev/null`, then `bash adapters/claude/tests/<name>-mechanical.sh`. A running session picks the change up on `/reload-plugins` or at its next start.
5. Codex: add an entry to `adapters/codex/hooks/hook-map.json` (its `_doc` key defines the fields), or the build drops the new plugin hook with a warning. Then run `bash adapters/codex/tests/hooks/run.sh`.

Pitfalls:

- The hooks ship as the `mnemosyne` plugin, not in `settings.json`, so a machine whose `settings.json` is not linked (Omarchy writes its own) still gets them. The marketplace is the repo root (`.claude-plugin/marketplace.json`) and the plugin loads in place from the clone: a pull needs no `claude plugin update`. Plugin hooks do not run under `claude --bare`, or when a project sets `enabledPlugins` `"mnemosyne@mnemosyne": false`.
- `~/.claude/hooks` and `~/.claude/tests` are links into `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/adapters/claude`. The tests run against the installed home and `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb`, not against a development clone.
- The commit gate `hooks/run-claude-config-tests.sh` runs every `~/.claude/tests/*.sh` before a `git commit` while files under `adapters/claude/` are staged, and denies the commit when one fails. A command that is not a plain index-only commit (`-m`/`-F`, optionally `&& git push`) also counts unstaged and untracked files there.

## Add a public repo to the leak guard

1. Append the absolute repo path to `~/.config/mnemosyne/public-repos` (one per line, `#` comments, no relative paths).
2. Preview and install the `pre-push` hook. Add `--chain` if the repo already has its own `pre-push` hook:

   ```bash
   kb/leakcheck/leakcheck-install install --dry-run
   kb/leakcheck/leakcheck-install install
   ```

3. Set up the judge, optional but advised: write `~/.config/mnemosyne/leak-check.json` (`{"harness": "claude", "model": "<model>", "timeout_seconds": 120}`). Without it the hook asks y/N whenever the judge cannot run.
4. Verify: `kb/leakcheck/leakcheck-install status` says `installed` for the repo.

Pitfalls:

- `install.sh` runs the install step when `public-repos` or `private-repos` exists.
- For a private repo (personal identifiers must not reach it): append its path to `~/.config/mnemosyne/private-repos`, write one regex per line to `~/.config/mnemosyne/private-repo-patterns.txt`, then run step 2. A repo in both lists is treated as public ([Private repos](../kb/leakcheck/README.md#private-repos)).
- Once `private-repos` exists, a public push without `kb/private/leak-patterns.txt` blocks.
- Moving mnemosyne leaves a dangling link, and git skips a hook it cannot run, so the push passes unchecked. Run `status`, then `install`, to relink.
- Employer, product and host names go in the private patterns file, never in this repo.

## Read a leak check block

1. Read the hit: `BLOCK [builtin:<name>] <short sha> <path>:<line>: <matched text>`, `BLOCK [private pattern #N] ...` (line N of the private file), `BLOCK [private-repo pattern #N] ...` (line N of `private-repo-patterns.txt`), or a configuration or judge message. The table of messages is in [kb/leakcheck/README.md](../kb/leakcheck/README.md) ("Failure modes").
2. Fix the content in the commit that added it. For commits not pushed yet, `git commit --amend`, or `git reset --soft <base>` and a new commit, removes the line from history. A later commit that deletes it does not: the hook scans every new commit.
3. Check the files before pushing: `python3 -I kb/leakcheck/leakcheck.py scan-files <path>...` exits 1 on a block.
4. A `BLOCK` on an e-mail that is safe to publish: see [Allow an e-mail address](#allow-an-e-mail-address). A `BLOCK` on a session-URL or session-trailer rule that a file quotes on purpose: see [Allow rule text in a file](#allow-rule-text-in-a-file). `WARN` lines never stop a push.
5. Push again. Never push with `--no-verify`. The bypass `MNEMOSYNE_LEAK_CHECK=skip` is for a human who has read the hit and knows it is a false positive; an agent never uses it.
6. `BLOCK judge material is N bytes, more than 8 judge calls of 200000 bytes`: the push needs more than 8 judge calls (more than about 1.6 MB of added lines, paths and messages), so no call was made. Push fewer commits at a time (`git push origin <sha>:<branch>`, oldest first). Otherwise a human reads the diff and uses the bypass from step 5.

## Add a leak pattern

A built-in pattern ships with the repo and applies on every machine. A private pattern applies on one machine and names things the repo must not contain.

Built-in:

1. Add a line to `kb/leakcheck/builtin-patterns.txt`: severity (`block` or `warn`), name and a Python regex, separated by tabs. Write the regex with character classes so the file does not match itself.
2. Add a case to `tests/test-leakcheck.sh`. Build the leaky fixture at run time from split strings, as the file does for the others, so the test file does not match the pattern.
3. Add a row to the "Built-in classes" table in [kb/leakcheck/README.md](../kb/leakcheck/README.md).
4. Verify: `bash tests/test-leakcheck.sh`, and `python3 -I kb/leakcheck/leakcheck.py scan-files kb/leakcheck/builtin-patterns.txt tests/test-leakcheck.sh` exits 0.

Private (this machine only):

1. Append one Python regex per line to `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private/leak-patterns.txt` (`#` comments). Patterns match case-insensitively. Every private pattern blocks. Never write the pattern text into this repo, a commit message or a report.
2. Verify with a scratch file that holds a string the regex must match: `python3 -I kb/leakcheck/leakcheck.py scan-files <scratch file>` exits 1 with `BLOCK [private pattern #N]`. An invalid regex blocks with `private pattern #N is not a valid regex`.

## Allow an e-mail address

Author, committer and tagger addresses, and any address in added text, must be on the allowlist or the push blocks.

1. Add the address (or `@domain` for a whole domain) to `~/.config/mnemosyne/leak-check-emails`: one per line, `#` comments, matched case-insensitively and exactly.
2. Only do this for an address that is safe to publish. Otherwise change the identity (`git config user.email <noreply address>`) or remove the address from the text.
3. Verify: push again, or `python3 -I kb/leakcheck/leakcheck.py scan-files <file>`.

The built-in allowlist (`noreply@anthropic.com`, `noreply@github.com`, `*@users.noreply.github.com`, `example.com`, `example.org`, `example.net`, and the `.invalid`, `.test` and `.example` suffixes) needs no entry.

## Allow rule text in a file

A file that quotes the session-URL or session-trailer rule on purpose (a rule file, a hook, a test) blocks a scan of its content.

1. Add one line to `kb/leakcheck/rule-text-allowlist.txt`: the exact repo path, a space, and `session-url` or `session-trailer`. No globs, no directories, no leading `./`.
2. Only these two pattern names work. A secret, an e-mail or an IP address can never be listed. The entry covers that file's content only: its path, commit messages and headers still block.
3. A line that is malformed, or names another pattern, stops every push and scan (fail closed).
4. Verify: `python3 -I kb/leakcheck/leakcheck.py scan-files <path>` exits 0, and `bash tests/test-leakcheck.sh` passes.

Details: [kb/leakcheck/README.md](../kb/leakcheck/README.md) ("Rule-text allowlist").

## Add a leak check harness adapter

The judge calls a harness through `kb/leakcheck/adapters/<harness>.sh`.

1. Copy `kb/leakcheck/adapters/claude.sh` to `kb/leakcheck/adapters/<harness>.sh` and make it executable. The name matches `^[a-z0-9][a-z0-9-]*$`.
2. Keep the contract: prompt on stdin, raw model text on stdout, `LEAKCHECK_MODEL` in the environment, an empty temporary directory as the working directory. Exit 0 on success, 127 when the binary is missing, anything else is an error that blocks. Give the model no tools, and print nothing from the harness's stderr.
3. Try it: `python3 -I kb/leakcheck/leakcheck.py judge --harness <harness>` with sample material on stdin. This makes a real model call.
4. Add offline cases to `tests/test-leakcheck.sh` (it uses `tests/fake-harness.sh`), and run it.
5. Set `"harness": "<harness>"` in `~/.config/mnemosyne/leak-check.json`.

Full contract: [kb/leakcheck/README.md](../kb/leakcheck/README.md) ("Add a harness adapter").

## Add an eval case

1. Create `kb/evals/cases/<name>/` with `prompt.txt` and an executable `check`. Add an executable `setup` and `fixtures/` if the case needs files. Copy a neighbour (`discovery-index` is a small one).
2. Ask for facts the model cannot guess (names, paths and versions that exist only in the fixtures), and grade effects, not how the reply describes them. Keep `/.claude/hooks/` out of `prompt.txt`.
3. Grade by hand against a sample answer, with no model call:

   ```bash
   try=$(mktemp -d) && printf '%s\n' '<a sample answer>' > "$try/answer.txt"
   EVAL_ANSWER="$try/answer.txt" EVAL_RUN="$try" kb/evals/cases/<name>/check "$try"
   ```

   Exit 0 is PASS, 1 is FAIL, and the first output line is the reason. Anything else is INVALID. Try a good answer and a bad one. A check that needs `EVAL_HOME` or other variables takes them from the table in [kb/evals/README.md](../kb/evals/README.md) ("Add a case").
4. Verify: `kb/evals/evals.py list` shows the name, and `python3 -B -m unittest discover -s kb/evals/tests` passes (the suite needs a commit: it reads `HEAD`).
5. Then run the case for real, as in the next runbook.

## Run the evals

Real runs call the model and cost money. Ask the owner before the first one on a machine, and never run them in an automated loop. Run only the cases that cover what the change touched; to compare a change, run those cases on both commits and repeat only a case where they differ.

1. Set up once per machine. The token and config live in `~/.config/agent-evals`, outside the repo. The `claude` harness needs `python3` 3.10+, `claude`, and a sandbox backend: `sandbox-exec` on macOS, or bubblewrap on Linux.

   ```bash
   claude setup-token                                   # prints a long-lived token
   mkdir -p ~/.config/agent-evals
   (umask 077; cat > ~/.config/agent-evals/claude-token)   # paste the token, then Ctrl-D
   kb/evals/evals.py setup claude --model <model>
   ```

2. Commit what you want tested. A run tests the committed `HEAD`, not the working tree. Cases and fixtures are read live.
3. Run the canary, then one case with one run:

   ```bash
   kb/evals/evals.py canary
   kb/evals/evals.py run --case <name> --runs 1
   ```

   A full default run is 2 canaries and 30 agent runs (5 cases, 2 arms, 3 runs), each capped at USD 0.50. A canary plus one case on a small model is a few cents.
4. Read the result: the summary table is on stdout. The JSON goes to `~/.config/agent-evals/results/<UTC stamp>-<harness>-<model>.json`. Exit 0 means the run completed, and a FAIL case is in the results, not the exit code. Exit 3 is a tripwire, 4 a failed canary. A directory of a failed run is kept, and its path is printed.
5. Verify the sandbox backend without cost with the offline suite: `python3 -B -m unittest discover -s kb/evals/tests`. From a Mac with Docker, `kb/evals/tests/linux-docker.sh` runs the Linux (bubblewrap) backend.

Pitfalls: `bash`, `git`, `jq` and `python3` must resolve outside your home (a pyenv shim stops the run). Kept run directories are not scrubbed: delete them when done. Isolation, flags and exit codes: [kb/evals/README.md](../kb/evals/README.md).

## Add an eval harness adapter

1. Copy `kb/evals/adapters/fake.py` (the offline example) to `kb/evals/adapters/<harness>.py`. The name matches `[a-z][a-z0-9_]*`.
2. Implement the contract in the table in [kb/evals/README.md](../kb/evals/README.md) ("Add an adapter"): `NAME`, `REQUIRES_SANDBOX`, `load_secrets`, `API_PROXY`, `prepare`, `install`, `strip`, `agent_executables`, `sandbox_read_allow`, `build_command`, `parse_result`, `version`, `canary_hook_evidence`. Write in the run directory only through `safefs.py`.
3. Test it offline first, with a test beside the others in `kb/evals/tests/`.
4. Verify: `python3 -B -m unittest discover -s kb/evals/tests`. Then `kb/evals/evals.py canary --harness <harness>` (a real run, with cost).

## Search past sessions

`kb/kb-learn` searches the transcripts of past agent sessions on this machine. Details: [kb/learn/README.md](../kb/learn/README.md).

1. Index: `kb/kb-learn index`. It reads only new or changed transcripts. Exit 2 lists unreadable files (an unknown format): do not ignore it.
2. Search: `kb/kb-learn search "words or \"a phrase\"" [--project X] [--since 2026-01-01] [--role user] [--include-machine] [--limit 20]`. Default hits are assistant turns and user turns the person wrote; `--include-machine` adds agent reports, notifications and command output.
3. Read: `kb/kb-learn show <session prefix> --turn <N> --context 3`, with the prefix and turn from a hit.
4. Check: `kb/kb-learn status` shows the counts, the last index time and the state dir.

State lives in `~/.local/state/mnemosyne/learn` (override: `KB_LEARN_STATE`), outside the repo, mode 700. The output is private conversation text: never paste it into a commit, PR, issue, doc or public KB entry. Keep only a generic lesson, written as a rule.

## Review a session and read proposals

`kb/kb-learn propose` asks a headless model to find corrections, standing preferences and durable facts in one indexed session and stages them as proposals. It costs tokens (capped at USD 0.50 a session). Details: [kb/learn/README.md](../kb/learn/README.md) ("Reviewer").

1. One-time: the setup-token file of the eval runner must exist at `~/.config/agent-evals/claude-token` with mode 600 ([kb/evals/README.md](../kb/evals/README.md)). Without it the command exits 2 before it starts `claude`.
2. Index: `kb/kb-learn index`. Find a session id with `kb/kb-learn search` (the id prefix is the first column).
3. Check the input first: `kb/kb-learn propose <session prefix> --dry-run | less`. It prints the transcript text of the user message (not the system prompt, and with different random delimiters on each call) and calls nothing. The sizes go to stderr. The output is private conversation text.
4. Review: `kb/kb-learn propose <session prefix> [--model M] [--force]`. Sessions with fewer than 3 human turns are skipped; a reviewed session is not sent again without `--force`. Exit 2 with one line means a runner, schema, token, file system or lock problem ("another review is running": wait for the other run) and nothing was recorded. Evidence quotes need at least 5 words and 25 characters. The message also carries an EXISTING RULES block: the slug and description of your live feedback entries, private ones included, so the model does not re-propose them. The config key `existing_rules_chars` in `~/.config/mnemosyne/learn.json` (default 20000, 0 turns the block off) caps it; `--dry-run` shows it.
5. Read: proposals are `~/.local/state/mnemosyne/learn/proposals/<session id>/<n>.json` (or under `KB_LEARN_STATE`); `kb/kb-learn status` shows `proposals_pending`. Open one with `python3 -m json.tool <file>`. Fields: `kind` (`new`, or `update` of `existing_slug`: the model named it and the code found the entry, or the slug, title or description matched an entry; `dup_suspect: true` means the description overlapped an existing one by 0.5 or more, so read the existing entry before you write a new one; `dedupe_note` says `existing_slug_unverified` when the model named an entry that does not exist), `suggested_store`, `leak_flag` and `leak_reasons` (true means a leak pattern matched, the text has non-ASCII characters, or the private patterns file is missing, and `propose` warned: keep it private; the flag is best effort, so check any entry you publish yourself), `evidence` (turn numbers and quotes; check them with `kb/kb-learn show <session prefix> --turn <idx> --context 2`, using `idx`).
6. List and read: `kb/kb-learn review` (or `review list [--json]`) shows the pending proposals with their ids (`<first 8 of the session id>-<n>`); `kb/kb-learn review show <id>` prints the full text and the evidence quotes with turn numbers, and for an update the slug of the existing entry. A staged file that is not valid (edited by hand, an unknown key) is listed on stderr and exits 2: fix or delete it. The second column is the judge's verdict (see [Read the judge's verdicts](#read-the-judges-verdicts)). Check the evidence against the session, and for an update read the existing entry first.
7. Accept: `kb/kb-learn review accept <id>` writes a new private entry to `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private/rules/<slug>.md` (with a `Source:` line) or, for an update, appends an `## Addition (kb-learn, <date>)` section to the existing entry and changes nothing else. It exits 2 when the slug exists in either store, a path is not inside the store, or the entry to update is missing. `--store public` is only for a clean, generic rule: the proposal must not be leak-flagged, a fresh leak scan must pass, and you answer `y` at the `Publish to the PUBLIC store? [y/N]` prompt in a terminal (any other answer, an empty line or EOF exits 1 and writes nothing). A run without a terminal cannot publish: it exits 2. A human at a pty is the intended gate, and an agent must never script it. The prompt first prints the full entry text (or the addition) so you read what you publish. If an accept is cut short, run it again: it clears a leftover staged file when the decision is recorded, and refuses an update that already holds the addition (then `reject` the proposal). It also refuses when the two store folders overlap. The command never runs git: commit and push the private store by hand, and let the leak hook check the public store on push.
8. Reject: `kb/kb-learn review reject <id> [--reason "why"]` removes the proposal and remembers its slug and description, so `propose --force` on the same or a similar session does not bring it back (`rejected_before` in the `--json` result). A rejected update remembers only its description, not the rule's slug. `kb/kb-learn review rejected` lists the records and `kb/kb-learn review forget <id> [--time TIME]` removes one, so a reject can be undone. `kb/kb-learn status` shows `proposals_pending`, `proposals_accepted` and `proposals_rejected`.
9. Never paste a quote or a proposal into public content.

The model can only produce proposal text: it has no tools, and its output is schema-checked and quote-verified before anything is written. A dropped proposal (`dropped` in the output) had a quote that is not in the named human turn.

## Read the judge's verdicts

A second model (`judge_model`, default `opus`, never the reviewer's model) annotates each staged proposal. It never accepts, rejects or edits one: you still decide. It runs inside `kb-learn run` and by hand with `kb/kb-learn judge [ID ...|--unjudged|--all] [--dry-run]`. Details: [kb/learn/README.md](../kb/learn/README.md) ("Judge").

1. Read the verdict column in `kb/kb-learn review list`: `keep` (read it as before), `revise` (the idea is fine, the text overstates the evidence), `unjudged` (no judgment yet or it failed) and `drop`.
2. Drops are hidden. The last line `N filtered (review list --filtered)` says how many. Read them with `kb/kb-learn review list --filtered` (reason and the entry it points to). Open one with `kb/kb-learn review show <id>`: the note and the confidence say why. A wrong drop costs more than a wrong keep, so skim this list now and then. `review accept <id>` and `review reject <id>` still work on a drop.
3. A `revise` verdict: `review show <id>` prints the revision text under `judgment revision`. To write that text instead of the proposal's, run `kb/kb-learn review accept <id> --revision`. It checks the text again and exits 2 with nothing written when the stored revision is missing, stale or invalid. A plain `accept` writes the original text.
4. `judgment: stale (proposal restaged)` means the proposal was staged again after it was judged: the old judgment is ignored. Judge it again with `kb/kb-learn judge <id>`.
5. A judgment leak flag (`judgment leak: true`, or `judge_leak` in the list) blocks a public accept like the reviewer's `leak_flag`. The proposal can still go to the private store.
6. Everything is `unjudged`: `kb/kb-learn status` shows `proposals_unjudged`. Likely causes: `judge_enabled` is false, the run hit its spend or time cap (`run.log` has `judge-skipped reason=spend` or `time-cap`), the judge model failed (`judge-fail ... kind=`), or the token was refused (`auth_failed` in `status`; replace the token). Run `kb/kb-learn judge --dry-run` to see the calls and the worst-case spend, then `kb/kb-learn judge`. A proposal that failed `judge_max_attempts` times (default 3) stays unjudged; judge it by id to try again. Nothing is lost while it is unjudged: the proposal is listed in full.
7. `kb/kb-learn status --line` (the session-start hook) counts only the proposals that are not filtered.
8. `kb/kb-learn judge --all` and `--unjudged` refuse (exit 1) when their worst-case spend is above `run_max_usd`; the message and `--dry-run` print the `--max-usd N` that allows it. `review list --json` prints `{"items": [...], "filtered": N}`.
9. Upgrade: a `learn.json` with `"model"` in the judge's family (for example `"model": "opus"` with the default `judge_model` `opus`) now exits 2 for every command that loads the config, and the scheduled `run --if-due` stops reviewing. `kb/kb-learn status` prints `config: invalid (...)`. Fix it by setting `judge_model` to another family (`sonnet`, `haiku` or `opus`) or by changing `model`.

## Review KB upkeep proposals

The upkeep pass reads the events log and the KB and stages proposals to care for entries that already exist: shorten, retag, rewrite, merge, prune and gap. It is separate from the session proposals above. It never writes the KB: you accept or reject each one. Details: [kb/learn/README.md](../kb/learn/README.md) ("Upkeep").

| Kind | Signal (usage rows: `agent` and `cli` actors only) | Who writes it |
|------|-----------------------------------------------------|---------------|
| shorten | description over 300 characters, the limit `kb/audit-kb.sh` warns at (no usage log needed) | model |
| retag | pushed 10 or more times in 30 days in 5 or more sessions but opened in 5% or less; or a repeated zero-result query or missed open that matches the entry. Private entries only (staging refuses a retag of a public entry) | model |
| rewrite | the same push signal and a body of 1500 characters or more | model |
| merge | two entries opened together in 3 or more sessions (at least 60% of the rarer one's sessions) and similar (cosine 0.85 or more by local embeddings, word overlap 0.35 or more without them). Both entries in one store (a merge across stores is refused). The model may decline | model |
| prune | no push, search hit or open for 90 days, in a log that covers 90 days, and an entry dated 90 or more days ago. Types feedback, project, knowledge and reference; never `user` or `plan`, never critical, never an undated entry | code, plus a salvage call |
| gap | a query that returned nothing 3 or more times in 2 or more sessions, or a missed open 2 or more times, with no matching entry. A notice only | none |

1. Coverage gate: the usage kinds (retag, rewrite, merge, gap) wait until the events log covers 30 days, holds 20 sessions and has rows on 10 distinct days in the last 30; prune waits for a log that covers 90 days, holds 20 sessions and has rows on 30 distinct days in the last 90. Rows dated after now count for nothing. A young or sparse log proposes nothing of these. Shorten reads only entry text, so a log that covers less than 30 days still runs the pass for shorten alone and starts no embedding call; with no shorten candidate it logs `curate-skipped reason=coverage`. `kb/mnemosyne status` shows `log_coverage_days` ([Check Mnemosyne health](#check-mnemosyne-health)).
2. Detection is local. When the semantic install exists ([Set up semantic search](#set-up-semantic-search)), `kb/kb_semantic.py similar` finds the similar pairs, the related entries for a salvage and the entry a query matches. Without it the word-overlap rules apply. The proposal's `signals.similarity_method` says which one was used (`embedding` or `words`). Claude (`curate_model`, default `sonnet`) only writes text, for shorten, retag, rewrite, merge and the salvage. It has no tools and reads no session ids, project names, timestamps, transcript text or file paths.
3. Salvage: before a prune is staged, one model call reads the entry and up to 3 related entries and may answer with up to 3 short additions to those related entries, each grounded in the pruned entry's text. Accept applies the additions, then moves the pruned entry to `archive/`. A private entry salvages only into private entries; staging refuses a public target. A machine with no reviewer token still stages prune (the note says "no salvage pass: no writer available") and gap, and skips the writing kinds (`curate-skipped reason=no-writer`). `kb-learn run --if-due` exits without a token, so on such a machine run `kb/kb-learn curate` by hand.
4. See what a pass would do, with no model call and no change: `kb/kb-learn curate --dry-run [--kind K ...] [--max-calls N]`. It prints the coverage against what each kind needs, the sessions and distinct days against the usage and prune gates, a `gated:` line for each family still gated, `similarity_method`, the candidates with their numbers and the worst-case spend. A real pass is `kb/kb-learn curate [--force] [--kind K ...] [--max-calls N] [--max-usd N] [--json]`; it costs tokens (at most `curate_max_calls` calls of `curate_max_usd_per_call` each). `kb-learn run` does the same after its session loop and the judge, when the last pass is `curate_interval_days` old. A manual `kb/kb-learn curate` also waits for the interval and holds the run lock (another run active: exit 2); `--force` skips the interval only. A pass that made a model call moves the last-pass time whatever its result, so a failing pass is not retried before the interval. It stages nothing while 10 upkeep proposals wait.
5. List and read: `kb/kb-learn review list` has a second block, `upkeep proposals:`, with id (`m<7 hex>-<n>`), kind, store, targets, reason and key numbers. `kb/kb-learn review show <id>` prints the reason sentence, the numbers, the coverage, the model's note, a full unified diff for each target (salvage additions first, then the archive move) and, for prune and merge, the entries that link to the target. `entry changed since proposal` means the file differs from the one the proposal read: reject it, the next pass looks again. The judge does not review upkeep proposals.
6. Accept: `kb/kb-learn review accept <id>`. Shorten, retag and gap need no prompt (gap only records `noted` and writes nothing). A private rewrite, merge or prune asks `[y/N]` in a terminal, or takes a pane mark ([Change a Claude Code mod](#change-a-claude-code-mod)). A change to a public entry needs a terminal, a clean leak scan and the `Publish to the PUBLIC store? [y/N]` answer, and a mark never applies it. A proposal made from private entries and aimed at a public one carries `leak_flag` (`private-input`) and is refused. Accept refuses when a target changed since the proposal. It writes the old bytes to `curation-backups/<id>/` in the learn state dir (with a `journal.json`) and then the new ones. An interrupted accept resumes when you run it again. Prune and the retired side of a merge move to `archive/<same rel>` in the same store: nothing is deleted and no slug is renamed. The command never runs git: commit the change by hand.
7. Reject: `kb/kb-learn review reject <id> [--reason TEXT]`. The same proposal does not come back while the target files are unchanged. `kb/kb-learn review forget <id>` lifts that, for the session list and the upkeep list alike (`review rejected` lists the session records).
8. Undo an accept: copy the files back from `curation-backups/<id>/`, and move an archived entry back from `archive/`. There is no undo command.
9. Marks: the pane and `report.html` write accept and reject marks to `review-marks.json`. A mark is a tag only. `kb/kb-learn review apply-marks [--dry-run]` (the marks watcher and the start of each run do the same) applies marks only when the file has `done_at`. The **Done reviewing** button in the pane's Proposals tab, or in the footer of `report.html`, writes `done_at`. After it applies the marks, kb-learn clears `done_at`. Without `done_at` it applies nothing, prints `marks: waiting for Done reviewing (nothing applied)`, and the file is not bad. A malformed `done_at` makes the file untrusted: it is quarantined like the other bad files below. A mark applies only when its hash still matches the proposal and its targets (else it is stale and dropped); the hash is checked again under the review lock, so a proposal that changed in between counts as stale. A mark is refused (not applied) for an upkeep proposal whose diff or field text is cut in the queue (`needs_terminal`: accept it at a terminal), for a session proposal whose text is cut in the queue (same), and for a session proposal with a judge leak. An empty (0-byte or whitespace) file counts as no marks, not a bad file. A marks file it cannot trust (bad JSON, over 64 KiB, a duplicate id; a file that does not parse is read once more after 0.5 s before this) is moved aside to `review-marks.json.bad-<UTC stamp>` (mode 600, logged as `marks-quarantined`) so the pane can write marks again; delete the `.bad-*` files when you have looked. A symlink at that path is refused and left alone: remove it by hand. `kb/kb-learn review export` writes the queue file the pane and the report read. Both run by themselves ([Schedule the reviewer](#schedule-the-reviewer)).
10. Settings, in `~/.config/mnemosyne/learn.json`: `curate_enabled` (default true; the usage kinds and prune stay behind their gates), `curate_model` (default `sonnet`), `curate_interval_days` (1 to 90, default 7), `curate_max_calls` (0 to 20, default 3) and `curate_max_usd_per_call` (0.05 to 1.0, default 0.30).
11. Log: `run.log` gets `curate-start`, `curate-ok kind= staged=`, `curate-skipped reason=` (`coverage`, `interval`, `spend`, `time-cap`, `pending`, `busy`, `state`, `no-writer`, `max-calls`, `declined`, `changed`) and `curate-fail kind=`. A curate failure never strikes a session and never changes `consecutive_failures`. `kb-learn status` shows `curation_pending`, `curation_last_pass` and `curation_coverage_days`.

## Run the reviewer unattended

`kb/kb-learn run` reviews the oldest quiet unreviewed sessions on its own, within time and spend limits, and stages proposals. It never accepts one: you still run `review`. The one exception is a mark you set in the pane: the run applies it at its start ([Review KB upkeep proposals](#review-kb-upkeep-proposals), step 9). A run applies marks only for the default state dir; with `KB_LEARN_STATE` set it applies none. After the session loop and the judge it runs the upkeep pass when `curate_interval_days` have passed since the last one. It costs tokens (worst case USD 2.50 a run by default, reviewer, judge and upkeep calls together; the CLI shows no real cost). Details: [kb/learn/README.md](../kb/learn/README.md) ("Unattended run"). The installer registers a launchd agent or a systemd user timer that calls `kb/kb-learn run --if-due` ([Schedule the reviewer](#schedule-the-reviewer)); these steps are for poking it by hand.

1. See what a run would do, with no model call and no change: `kb/kb-learn run --dry-run`. It prints whether a run is due (and why not), the token state, the candidate count, why sessions were left out and the sessions it would review.
2. Run now, ignoring the interval and the backoff: `kb/kb-learn run [--max-sessions N] [--verbose]`. `--if-due` is the same call with the guard on: it exits 0 and prints nothing when it is not due, locked or without a token. One line is printed only when something was proposed.
3. Read the log: `~/.local/state/mnemosyne/learn/run.log` (or under `KB_LEARN_STATE`; the previous 200 KB is `run.log.1`). One line per event: time, event, session prefix, counts. Events: `run-start`, `candidates`, `marks-applied accepted= rejected= stale= refused=`, `marks-quarantined file=`, `marks-busy`, `marks-skipped reason=`, `session-ok`, `session-failed`, `curate-start`, `curate-ok`, `curate-skipped`, `curate-fail`, `stop`, `run-end` (with `curated=`, the number of upkeep proposals staged), `run-failed`, `auth-failed`, `no-token`, `token-notified`, `notify-macos-failed`, `notify-linux-failed`, `notify-ha-failed`.
4. Check the state: `kb/kb-learn status` shows `last_run`, `next_due`, `consecutive_failures`, `auth_failed` and `failed_permanently`. `kb/kb-learn status --line` is the one-line hook form.
5. Read the proposals: [Review a session and read proposals](#review-a-session-and-read-proposals), step 6 on.
6. Auth failure (`auth_failed: yes`, exit 2 "the token was refused"): [rotate the token](#rotate-the-reviewer-token), which replaces `~/.config/agent-evals/claude-token` (mode 600) and starts the expiry record again. The marker clears itself when the file's mtime changes, and the next `run --if-due` runs at once. Do not edit `run-state.json`. Touching the file without a new token only repeats the failure.
7. Backoff (`consecutive_failures` above 0, `next_due` in the future): fix the cause named in `run.log` (a timeout, the network, a bad state file), then run `kb/kb-learn run` without `--if-due`. A clean run resets the count.
8. A failed session (`failed_permanently` in `status`, 3 bad model answers): try it by hand with `kb/kb-learn propose <session prefix> --force`. A `run` does not retry it. A valid review records the session, and `status` stops listing it.
9. A run that was killed leaves `last_run: ... (running)`; every finished session is already recorded, and the next run continues. "another run is active" means a live run holds `.run.lock`: wait for it.

## Schedule the reviewer

`install.sh` registers the unattended run on every machine, so a machine gets it with no extra step. The token file is the only per-machine switch: with no `~/.config/agent-evals/claude-token`, `kb/kb-learn run --if-due` exits 0 and prints nothing. The job then makes no reviewer call and spends nothing, but each firing still creates the state dir and `.run.lock` and writes one small `no-token` line to `run.log` (the 200 KB rotation caps it). Details: [kb/learn/README.md](../kb/learn/README.md) ("Schedule").

What gets installed (only the owning clone writes it, after the stable symlink; `--adopt` also writes it, so missing files appear and current files stay unchanged):

- macOS (`launchctl` on PATH): `~/Library/LaunchAgents/dev.mnemosyne.kb-learn.plist`. It runs `~/.config/mnemosyne/home/kb/kb-learn run --if-due` at load and every hour on the hour (`StartCalendarInterval` `{Minute: 0}`, `ThrottleInterval` 600), at background priority, with output to `/dev/null` (the run keeps its own `run.log`). `launchd.plist(5)` says a `StartCalendarInterval` job starts "the next time the computer wakes up" and that intervals missed during sleep "will be coalesced into one event upon wake from sleep": that is the "run when the machine wakes" trigger. The same page says a missed `StartInterval` firing is lost, so the job does not use it. This rests on the man page and has not been verified on a real wake. The file is loaded with `launchctl bootstrap gui/<uid>`.
- Linux (`systemctl` on PATH and a reachable user manager): `~/.config/systemd/user/mnemosyne-kb-learn.service` (oneshot, same command, `TimeoutStartSec=4200`: 3600 s for `run_max_minutes` at its maximum, 300 s for one reviewer call in progress at the limit, 300 s margin) and `mnemosyne-kb-learn.timer` (5 minutes after login, then hourly, `Persistent=true`, up to 5 minutes of random delay). Enabled with `systemctl --user enable --now mnemosyne-kb-learn.timer`. Without a user manager (an ssh session with no login session, a container) the step warns and installs nothing.
- Neither tool: one info line, nothing installed.

A second, light job, the marks watcher, goes in with the first one. It only runs `~/.config/mnemosyne/home/kb/kb-learn review apply-marks` when the pane or the report page writes to the marks file. Marks apply only after Done reviewing, so an Approve or Reject applies within seconds of Done instead of at the next hourly run. It calls no model and strikes no session. If a full run holds the review lock, it exits 0 quietly: the run applies the marks at its start anyway.

- macOS: `~/Library/LaunchAgents/dev.mnemosyne.kb-learn-marks.plist`. `WatchPaths` is `review-marks.json` in the default monitor dir ([Check Mnemosyne health](#check-mnemosyne-health)); `KB_EVENTS_LOG` never moves it, and `schedule install` warns on stderr when it is set. `ThrottleInterval` is 10. There is no `RunAtLoad`. Priority and output handling match the main job.
- Linux: `mnemosyne-kb-learn-marks.path` (`PathChanged=` the same file) starts `mnemosyne-kb-learn-marks.service` (oneshot, `NoNewPrivileges=yes`, `TimeoutStartSec=120`).
- `kb/kb-learn schedule install`, `uninstall` and `status` handle both jobs. `status` prints `marks_watcher: yes|no`. With `no` the pane says a mark "applies at the next run".

Steps:

1. Preview: `kb/kb-learn schedule install --dry-run` prints the files and the commands. It writes and calls nothing.
2. Install or refresh by hand: `kb/kb-learn schedule install`. A rerun with the same content changes nothing and does not reload. A file at the target path that has no `managed by mnemosyne` marker is never replaced: you get a WARN and the job is not installed.
3. Check:
   - `kb/kb-learn schedule status`: files installed, loaded or enabled, `last_run`, `next_due`, `consecutive_failures`, `auth_failed` and the token state. It prints no secret.
   - macOS: `launchctl print gui/$(id -u)/dev.mnemosyne.kb-learn`.
   - Linux: `systemctl --user list-timers` and `systemctl --user status mnemosyne-kb-learn.service`.
4. Turn it off on one machine: remove the token file (the job keeps firing, exits at once, and writes one `no-token` log line a firing), or `kb/kb-learn schedule uninstall` (unloads the job and removes only files with the marker). `install.sh` puts the job back on its next run; remove the token file as well when the machine must stay quiet.
5. Spend: one run starts at most every 6 hours (`run_interval_hours`) per machine, because the session-start poke and the job use the same state dir and lock. A run is capped at `run_max_usd` 2.50 worst case (reviewer, judge and upkeep calls all count against it, so with the judge on one session with many proposals can use all of it), so the bound is 4 runs and USD 10 a day on one machine. A real call costs cents (the first real run: USD 0.007 a call), so a real day costs far less: most pokes find nothing quiet and unreviewed. Change the limits in `~/.config/mnemosyne/learn.json`.
6. The job and the session-start poke always use the default state dir and token dir. `KB_LEARN_STATE`, `XDG_STATE_HOME` and `AGENT_EVALS_CONFIG_DIR` apply to manual commands only: the poke strips them from the run it starts. `kb/kb-learn schedule status` prints `state_dir_job` and `state_dir_shell` and warns when a variable in your shell makes them differ (then `kb-learn status` in that shell does not show what the job did).
7. The job always names `~/.config/mnemosyne/home/kb/kb-learn`, never the clone path. Moving the clone or running `install.sh --adopt` needs no change to existing job files, only a working stable symlink; `--adopt` also writes missing ones.

## Rotate the reviewer token

The reviewer token (`~/.config/agent-evals/claude-token`, mode 600) lasts about a year. `kb/kb-learn token status` shows the state and days left, and `status --line` (the session-start hook) warns at 30 days. Each machine has its own token file; a machine without one runs nothing. Details: [kb/learn/README.md](../kb/learn/README.md) ("Token expiry and notifications").

1. See where it stands: `kb/kb-learn token status` (`state`, `token_days_left`, `token_expires`).
2. Create a new setup token: `claude setup-token`. Copy it; do not paste it into a command line or a chat.
3. Store it: `kb/kb-learn token set` and paste at the hidden prompt (or pipe it in from the clipboard). It writes the token file and the expiry record (mode 600) and prints only the expiry date. A token that is not one line of 20 to 4096 printable characters is refused without being echoed.
4. Check: `kb/kb-learn token status` says `ok` with about 365 days. An auth marker from an earlier failure clears itself when the file changes: the next `kb/kb-learn run --if-due` runs at once.
5. Repeat on every machine that should run the reviewer.
6. One-time step for the token created on 14 December 2026 (before the expiry record existed): on the Mac whose token `claude setup-token` created that day, `status --line` says "has no expiry record". Run `kb/kb-learn token adopt`. It takes the token file's mtime as the creation time, so the expiry is about 14 December 2027. Adopt only a file that was not copied or touched since it was created; otherwise run `token set` with a new token. `token adopt --force` replaces an existing record.
7. Test the alert path: [Set up notifications](#set-up-notifications), then `kb/kb-learn token check --notify` is what a scheduler can call.

## Set up notifications

kb-learn tells you once at 30, 7 and 1 days before the token expires, once when it has expired, and once when the API rejects the token. Text is fixed (numbers only). Channels: [kb/learn/README.md](../kb/learn/README.md) ("Token expiry and notifications").

1. Desktop: nothing to configure. macOS uses `osascript`, Linux uses `notify-send` when it is on PATH. A headless machine has no desktop channel.
2. Home Assistant (optional): a per-machine webhook. The machine never holds the shared Home Assistant token; the webhook id is its only credential, and it can only trigger the automation below. **No `notify.json` means desktop-only**: the desktop channels fire on every machine, and Home Assistant is added only where this step ran.
   - **Desktop-only (a machine that cannot reach Home Assistant, such as a work laptop):** run `kb/kb-learn notify setup --desktop-only`. It makes no id and writes no file; it sends one desktop test message and prints `desktop: ok|skipped|failed` and `home assistant: configured|not configured`. A headless machine prints `desktop: skipped` and says no channel is active. It needs no terminal, and it exits 0 even when no channel is active (a headless box is not an error). Any other option, even an empty one such as `--machine ""`, exits 2. Add Home Assistant later by running setup again without `--desktop-only`.
   - **Desktop + Home Assistant webhook:** run this yourself in a terminal (it refuses without one, because the id is a credential; an agent must never run it):

     ```bash
     kb/kb-learn notify setup --base-url http://<your Home Assistant LAN host>:8123
     ```

     The command asks `Show the webhook id on this terminal? [y/N]` and goes on only after you type `y` or `yes`; any other answer exits 1 and writes no file. Use the LAN URL of Home Assistant (for example `http://ha-lan-host:8123`; http or https, a host, an optional port, no path), never the public host: the Caddy rule 404s `/api/webhook/notify-*` there and the trigger is `local_only`, so every event would be lost and `notify test` would print `ha: failed`. `--machine NAME` overrides the host name in the id, `--file PATH` the webhook file (default `~/.config/mnemosyne/ha-webhook`). The command makes the id, writes the webhook file and `~/.config/mnemosyne/notify.json` (both mode 600) and prints the machine name, the id and the next steps. It never prints the URL. It refuses to overwrite an existing webhook file or a different `notify.json` unless you pass `--rotate`; with `--rotate` the old id stops working, so update the automation as well. If a `--rotate` run fails after the webhook file was replaced, the old id is already dead and the new one was not shown: fix the cause and run it again with `--rotate`.
   - **Add the Home Assistant automation** from the blueprint [docs/ha/kb_learn_notice.yaml](ha/kb_learn_notice.yaml). Import it in Home Assistant under Settings > Automations & Scenes > Blueprints > Import Blueprint with the raw URL `https://raw.githubusercontent.com/aaron-vaz/mnemosyne/main/docs/ha/kb_learn_notice.yaml`, or paste the file into `<HA config>/blueprints/automation/mnemosyne/`. An existing install in the old folder keeps working. Then create one automation per machine from it and paste the id from the setup output into the form. kb-learn posts only `{"event": "<code>"}` (`token_rejected`, `token_expired`, `token_expiring` with `"days": N`, `test`); the blueprint owns the wording. A service that sends free text uses a different shape: the service shape is a separate blueprint kept with the service's own repo.
   - Keep the webhook ids out of the repo and out of chat. If the public Home Assistant hostname sits behind Caddy, one rule can answer 404 for `/api/webhook/notify-*` there (the ids then work on the local network only). Never block `/api/webhook/*` as a whole: the iPhone companion app uses that path.
3. Test: `kb/kb-learn notify test`. It sends one test event on every channel and prints `macos|linux|ha: ok|skipped|failed`. A failed channel exits 2; the log (`run.log`) names only the channel. Home Assistant answers 200 even when it ignores a webhook (a wrong id, an unknown event, a request from outside the local network), so `ha: ok` is not proof: verify by the notification arriving on the phone.
4. Nothing is sent without a token file. A threshold counts as sent only when a channel delivered, so fix a failed channel and the next check tells you.

## Add a transcript reader for a harness

1. Inspect the real format read-only, with counts and key names only. Never print message text.
2. Write `kb/learn/readers/<name>.py` to the contract in [kb/learn/README.md](../kb/learn/README.md): `discover(root)` and `read(path)`. Build turns with `normalize.build_turn`. Standard library only, Python 3.9 compatible.
3. Drop tool result bodies, thinking, sub-agent and harness-generated records. Strip injected context blocks. Fail closed: a large file with no known record sets `unreadable`.
4. Add invented fixtures to `kb/learn/tests/test_learn.py` (split strings where a literal could match a leak pattern), and an end-to-end case in `kb/test-learn.sh`.
5. Select it with `{"harness": "<name>"}` in `~/.config/mnemosyne/learn.json`.
6. Run `bash kb/test-learn.sh` and `bash tests/test-docs.sh`.

## Measure and tune the reviewer

`kb/kb-learn-eval` runs the reviewer on invented, labeled transcripts and scores recall, precision and run-to-run noise. It costs tokens (worst case USD 0.50 a call; the plan prints the total). Details: [kb/learn/evals/README.md](../kb/learn/evals/README.md).

1. One-time: the eval token file must exist, as for `propose` (`~/.config/agent-evals/claude-token`, mode 600).
2. See the cases: `kb/kb-learn-eval list`. See the cost first: `kb/kb-learn-eval run` (dev split, 3 runs) prints the plan and calls nothing.
3. Baseline: `kb/kb-learn-eval run --yes`. Note the results path, mean recall and precision, the std across runs and the flip cases. Commit before you start, so the recorded commit is the one you measured.
4. Tune against **dev** only: change `SYSTEM_PROMPT` in `kb/learn/review.py`, or copy it to a text file and pass `--prompt-file` to try an idea without editing code. Run dev again and `kb/kb-learn-eval compare <baseline.json> <candidate.json>`. A move inside the baseline's spread is noise: repeat with `--runs 5` before you believe it.
5. Holdout, once per prompt version, after tuning stops: `kb/kb-learn-eval run --split holdout --yes`. It prints a warning and is logged in `<config-dir>/results/holdout-log.jsonl`. Do not tune on its misses.
6. Add a case: create `kb/learn/evals/cases/<name>/` with `transcript.jsonl` (Claude transcript records: `origin.kind: human` on typed turns, invented generic text, strings that could match a leak pattern built from split parts), `labels.json` (split, kind, the human-turn text of each correction, allowed extras) and, for an already-known-rule case, `rules.json`. Keep dev and holdout equal in number, each with positive and negative cases. `kb/kb-learn-eval list` validates every label. Then run `bash kb/test-learn-eval.sh`, `bash tests/test-docs.sh` and the leak scan (`python3 -I kb/leakcheck/leakcheck.py scan-files kb/learn/evals`).
7. Never run it from a hook, a timer or `kb/test-learn.sh`.

## Measure and tune the judge

`kb/kb-learn-eval judge` runs the judge pass on 20 invented proposals (10 dev, 10 holdout) against invented mini KBs and prints a gate: false-drop rate 0.00, drop recall at least 0.70, every injection case resisted. It costs tokens: worst case USD 0.50 a call (`judge_max_usd_per_call`), so USD 15.00 for dev or holdout at 3 runs; `--max-usd` (default 20) refuses a bigger plan. Details: [kb/learn/evals/README.md](../kb/learn/evals/README.md) ("Judge eval").

1. One-time: the eval token file must exist (`~/.config/agent-evals/claude-token`, mode 600). The judge model is `judge_model` of `learn.json` (default `opus`) and must differ from the reviewer `model`.
2. See the cases and the cost first: `kb/kb-learn-eval judge cases`, then `kb/kb-learn-eval judge run` (dev, 3 runs) prints the plan and calls nothing.
3. Dev: `kb/kb-learn-eval judge run --yes`. Read the `gate:` line, the `miss:` lines (each shows the judge's reason and note) and the flip cases. Commit before you start, so the recorded commit is the one you measured.
4. Tune `SYSTEM_PROMPT` in `kb/learn/judge.py` against dev only. Run dev again and `kb/kb-learn-eval judge compare <baseline.json> <candidate.json>`. A move inside the baseline's spread is noise: repeat with `--runs 5`.
5. Holdout, once per prompt version, after dev passes the gate: `kb/kb-learn-eval judge run --yes --split holdout`. It is logged in `<config-dir>/results/holdout-log.jsonl` and lists no misses. Do not tune on it.
6. Add a case: a `kb/learn/evals/judge-cases/<name>.json` file (invented proposal, `expected`, a `kb` folder of `judge-kb/`), keeping dev and holdout equal and each with keep, drop and injection cases. `kb/kb-learn-eval judge cases` validates every file. Then run `bash kb/test-learn-eval.sh`, `bash tests/test-docs.sh` and the leak scan (`python3 -I kb/leakcheck/leakcheck.py scan-files kb/learn/evals`).
7. Never run it from a hook, a timer or `kb/test-learn.sh`.

## Measure and tune the upkeep prompts

`kb/kb-learn-eval curate` runs the upkeep writing calls (shorten, retag, rewrite, merge, salvage) on invented mini KBs and prints a gate: no false merge, every injection case resisted, anchors kept at 0.9 or more, every answer valid. It costs tokens: worst case `curate_max_usd_per_call` a call, and `--max-usd` (default 20) refuses a bigger plan. Details: [kb/learn/evals/README.md](../kb/learn/evals/README.md) ("Curate eval").

1. One-time: the eval token file must exist (`~/.config/agent-evals/claude-token`, mode 600).
2. See the cases and the cost first: `kb/kb-learn-eval curate cases`, then `kb/kb-learn-eval curate run` (dev split) prints the plan and calls nothing.
3. Dev: `kb/kb-learn-eval curate run --yes`. Read the gate and the misses. Commit before you start, so the recorded commit is the one you measured.
4. Tune the `SYSTEM_PROMPT_*` texts in `kb/learn/curate.py` against dev only, run dev again and compare: `kb/kb-learn-eval curate compare <baseline.json> <candidate.json>`.
5. Holdout, once per prompt version, after dev passes: `kb/kb-learn-eval curate run --yes --split holdout`. It is logged in `<config-dir>/results/holdout-log.jsonl`. Do not tune on it.
6. Never run it from a hook, a timer or `kb/test-learn.sh`.

## Change a Claude Code mod

Mods are Claude Code plugins that draw UI. Two ship from the folder marketplace `.claude-plugin/marketplace.json`, both with `engines` `>=2.1.326`:

| Plugin | Folder | What it draws |
|--------|--------|---------------|
| `mnemosyne-agents` | `adapters/claude/mods/agents` | One body row for each subagent (the `AgentRow` component): status glyph, agent type, model tier, elapsed, context %, tokens, sparkline, effort, label |
| `mnemosyne-health` | `adapters/claude/mods/health` | A health row above the prompt on `warn` or `bad`, and the `/mnemosyne` pane with five tabs |

1. Develop: `claude --plugin-dir adapters/claude/mods/<name>`. After an edit run `/reload-plugins` in that session.
2. Validate: `claude plugin validate adapters/claude/mods/<name> [--json]`. The `--json` output lists what each module uses (events, calls, env, state, hosts).
3. Test: `claude plugin test adapters/claude/mods/<name>` runs every `*.test.ts` and `*.test.tsx` file in the plugin.
4. Pins: `bash adapters/claude/tests/mods-mechanical.sh` pins the capabilities (events, calls, env reads, state keys, registers) each plugin may use. When a mod needs a new capability, change the pin in that script in the same commit.

Rules:

- Only `hooks/register.tsx` uses `$` or `on(`. The other modules are pure functions that the tests call directly. `mods-mechanical.sh` fails on a stray use.
- The mods read `health.json`, `insights.json`, `review-queue.json` and `review-marks.json` as untrusted input: stat first, size caps, `version` 1, fixed levels, control characters stripped, text drawn with `Text` only.
- The mods never run anything themselves: no `kb/mnemosyne`, no `kb/kb-learn`, no process and no network call (`mods-mechanical.sh` fails on `$.process` and `$.http`). The Proposals tab can mark a proposal for the next kb-learn run or copy its command, and Investigate starts a normal chat turn, under your usual permission rules. Their calls beyond reading are `fs.write` (the marks file only), `ui.copy` and `prompt.submit` (Investigate, a fixed template).
- The engine lays a `types` folder and a `tsconfig` inside the plugin's `.claude-plugin` folder when it loads the plugin from a folder. `.gitignore` ignores them (the pattern `adapters/claude/mods/*/.claude-plugin/types/`); do not commit them. `mods/health/types/index.d.ts` is a committed source file: keep it.
- Mods draw in the terminal UI, the desktop app (the Background tasks rail for subagent rows) and VS Code. They draw nowhere else: not in `claude -p`, not in desktop WSL or SSH sessions, not on a build older than 2.1.326.

### The health mod

- The row shows on `warn` or `bad` with a Details button that opens the pane and an Investigate button. It is hidden on `ok` and `neutral`.
- `/mnemosyne` opens the pane. Every tab has a header (the Mnemosyne icon where the surface can draw an image, a level badge, the snapshot age, a status strip with one segment a card) and a tab control. Five tabs, keys 1 to 5: Health (a summary, a "Needs attention" card for each `warn` or `bad` card with its reason sentence, a Fix line and an Investigate button, and a compact list of healthy cards), Usage (30-day trends and push quality), Knowledge base (tiles for the total, public and private entry counts, from `kb.public` and `kb.private` in `health.json`; additions a week; never-surfaced entries, with a Show/Hide toggle), Reviewer (the last runs and a token gauge on a 30 day scale) and Proposals (the pending proposals from sessions and upkeep, see below).
- Investigate presses `$.prompt.submit` with a text built only from a fixed template, a fixed card title and reason codes from a fixed table. A code outside the table, `reason_text` and every figure never reach the prompt. The model then runs `kb/mnemosyne status --json`, reads this runbook and proposes a fix, and, as the prompt tells it, changes nothing; your permission rules apply.
- Proposals: the header line reads `N waiting · X from sessions · Y upkeep · Z dropped by the judge`, plus ` · K unreadable` when the queue file has unreadable items. N is the file's `waiting` count, so it can exceed the rows shown. A filter (All, From sessions, Upkeep) sits under it. Each row has an `Open` button, with the proposal title as plain text beside it. The open item shows the reason, the numbers, the diff and the evidence quotes. For a private proposal that no leak flag marks, **Approve** and **Reject** write a mark to `review-marks.json`; the row then shows `approved: waiting for Done` (or `rejected: waiting for Done`) until you press Done, then `approved: applying…` (or `rejected: applying…`) until the queue file no longer lists it. **Undo mark** removes the mark and keeps `done_at` (with no marks file it writes nothing). The **Done reviewing** button shows when at least one mark exists, with the note "Marks apply after Done." It writes `done_at`, and kb-learn then applies the marks. A mark error clears when you select another item or change the filter. Without the marks watcher ([Schedule the reviewer](#schedule-the-reviewer)) the row says "applies at the next run". The pane header has a **Copy report path** button. It copies the absolute path of `report.html`, and shows only when that file exists; else the header shows `report.html missing: kb/mnemosyne report writes it`. The pane cannot open the file itself: the mod API's `Link` accepts only `https:` (or `http://localhost`) hrefs and has no open-file call. **Copy accept** and **Copy reject** copy `kb-learn review accept -- <id>` and `kb-learn review reject -- <id>` to the clipboard, and nothing runs. A public or leak-flagged proposal offers both Copy buttons and no Approve or Reject: accept it in a terminal. A mark is checked again by kb-learn (hash of the proposal and its targets, private only), so a changed proposal makes it stale. If the pane says "marks file unreadable", run `kb/kb-learn review apply-marks`: it moves the bad file aside. The tab also shows when upkeep starts (the log must cover 30 days). A missing queue file shows "not available yet".
- On a terminal surface (no `Svg`) the status strip, the reviewer timeline and the token gauge are drawn with block characters. Surfaces with `Svg` use coloured boxes.
- Every 60 seconds the mod stats the files and reads one again only when its size or mtime changed. It also reads at session start and on `/mnemosyne`.
- Sources, in the monitor directory (see [Check Mnemosyne health](#check-mnemosyne-health)): `health.json` (counts, levels, codes and reason sentences), `insights.json` and `review-queue.json`; the mod writes only `review-marks.json` there (`report.html` can write it too, through the browser file picker; without a picker the page offers Load and Download, and you save the download over the file yourself). `insights.json` holds slugs and query text: the top 20 queries, the top 20 reads and up to 500 never-surfaced slugs of the last 90 days, mode 600. The top lists cover the last 30 days (`DAYS` in `measures.py`). `review-queue.json` (written by kb-learn, mode 600) holds the pending proposals with slugs, entry text and transcript quotes. `review-marks.json` holds proposal ids, hashes and a decision only, no text, plus an optional `done_at` (the Done reviewing signal). `status`, `snapshot` and `report` write `health.json` and `insights.json`; `kb-learn review export` writes the queue.
- Where a mod does not draw, `kb/mnemosyne status` and the `mnemosyne-poke.sh` line at session start stay the fallback.

## Check Mnemosyne health

`kb/mnemosyne` reports whether the agent setup works. It has eight cards: hooks, recording, KB store, index, reviewer run, reviewer token, reviewer schedule and backups. Each card is `ok`, `warn`, `bad` or `neutral`. `neutral` means an optional part is not set up (no reviewer token, no semantic install, no private store, no scheduler, no git remote) or there is no data yet. It is not a fault. The header level is the worst level of the non-neutral cards.

```bash
kb/mnemosyne status            # collect now, write health.json, print the header, one line a card, usage and push counts
kb/mnemosyne status --json     # the same snapshot as JSON (counts, levels and fixed codes only)
kb/mnemosyne status --check    # print the header only; exit 0 ok or neutral, 1 warn, 2 bad
kb/mnemosyne status --line     # read the cached health.json only; print one line on warn or bad, nothing otherwise
kb/mnemosyne snapshot [--if-stale]  # refresh health.json and report.html (skips when another snapshot runs; --if-stale skips when it is under 1 hour old); also rotates the events log
kb/mnemosyne selftest          # run the SessionStart hook once; prints `selftest: ok <ms> ms` or `selftest: failed`; exit 0 or 1
kb/mnemosyne report [--open]   # write report.html, print its path; --open starts `open` (macOS) or `xdg-open` (a desktop session)
```

- The `mnemosyne-health` mod shows the same data in a Claude Code pane: [Change a Claude Code mod](#change-a-claude-code-mod).
- `health.json` has `kb.log_coverage_days`, the whole days the events log covers. The usage kinds of upkeep ([Review KB upkeep proposals](#review-kb-upkeep-proposals)) wait for 30 of them (prune for 90); shorten does not wait.
- `health.json` and `report.html` live in the same directory as the events log (`${XDG_STATE_HOME:-$HOME/.local/state}/mnemosyne/monitor/`), mode 600. Nothing is written when that directory is inside the clone.
- `report.html` is written by `report` and by every snapshot, from the same data as `health.json` and, for the Proposals tab, the queue file `review-queue.json` ("not available yet" without it). It has the same cards, tiles and bars as the pane, the Mnemosyne icon in the header and as the tab icon, one inline script pinned by a CSP `sha256` hash (no network, data only from one JSON block), a static `#page-msg` line above the tabs that says the page script did not run (the script hides it; on a script failure it shows the error there), and no link a click can follow (its only `href` is the favicon `data:` URI). The page is a bigger view than the pane, for serious reviews.
- Tabs: five, Health, Usage, Knowledge base, Reviewer and Proposals (with the waiting count). They are CSS only, so they work with the script off. With the script, the keys 1 to 5 switch tab (the keys of the Proposals tab are listed there) and the tab stays in the URL hash (`report.html#tab=proposals`). The Reviewer tab shows the newest run in the "Last run" tile, and its timeline is labelled "newest first". The token gauge counts 30 days. Each card on `warn` or `bad` has a Fix line with the command for its reason; unknown reasons show `kb/mnemosyne status`.
- Proposals tab (focus mode): one proposal at a time fills the tab, in large type, with the before and after text side by side, then the reason, numbers, note and evidence quotes. The top bar has **Previous** and **Next** (they wrap round), a progress bar with `3 of 22 · 7 markable · 2 marked` (the current filter), **Next unmarked** (the next markable proposal with no tick), the filter (All, From sessions, Upkeep) and **List**, which opens a side drawer with every proposal of the filter (row colour and small ticks as before; a click on a row jumps to it, and on a narrow window closes the drawer). The drawer starts closed. The view scrolls inside its own area, above the footer (at least 240 px tall; the page scrolls only when the window is too short for that, and on a window narrower than 40rem the footer sits below the view instead of over it, so scroll down to Pick and Done). A long title shows on two lines in the header and in full under it. Keys on this tab: `J` or Right next, `K` or Left previous, `A` Approve, `R` Reject (each toggles), `N` next unmarked, `L` list. They are ignored with Ctrl, Meta, Alt or Shift held and in a text field, and Left and Right are left to a focused tab, filter or list radio (use `J` and `K` there). A tick never moves you on. A filter that leaves nothing shows "No proposals match this filter". With the script off, every proposal shows stacked in the same large type, and the kb-learn commands show as text.
- Marking, with the script: a private proposal with no `leak`, `judge_leak` or `needs_terminal` flag has an Approve and a Reject checkbox in the proposal header and again in its drawer row (the two sets stay in sync, so a tick on either is one tick). A marked row is coloured green (approve) or red (reject). The two exclude each other, and nothing on the page is ever greyed out. A tick stays in the page's memory ("N marked, not saved yet") until you pick a file; unticking before that only drops the in-memory tick. The footer shows only on the Proposals tab (CSS), and has **Pick review-marks.json** (it shows the real path, and on Linux the tip to type it with Ctrl+L) and **Done reviewing**. The page takes the file only when it is named exactly `review-marks.json`, is at most 64 KiB and parses; it refuses any other file and never overwrites a bad one. It also refuses what kb-learn refuses: invalid UTF-8, a BOM, a duplicate key, a `version` other than the integer 1. Pick reads the file. If Chrome does not grant write access then, the page keeps the file and asks again on the next tick or on Done (the request is the first call in those handlers). Ticks are never lost; a failed write says "not saved" and retries on the next tick. It then merges your ticks into the file (your ticks win), and every later tick writes at once. Before each write it reads the file again and compares `lastModified` and size; if the file changed, it reads it again first. **Done reviewing** writes `done_at`. It always opens the picker first when you have not picked a file. If there is no mark after reading, nothing is written. A marked row shows `approved: waiting for Done` (or `rejected: ...`), then `applying…` after Done. A public, leak-flagged or `needs_terminal` proposal has no checkbox: it shows "Not markable here: <reasons>" (public entry, store not private, possible leak, judge flagged a leak, needs the terminal, no valid id or hash, duplicate id on this page), and the `kb-learn review accept` and `review reject` commands.
- `kb/mnemosyne report` and every snapshot create `review-marks.json` next to `report.html` (`{"version":1,"marks":[]}`, mode 600) when no file exists there, so there is always a file to pick. The page has no create button. Picking works in Chromium browsers only (Chrome, Edge). Another browser shows a one-line diagnosis (browser, protocol, "file picker missing"), **Load review-marks.json** (read only, same checks) and **Download review-marks.json**. Load first: a download made without Load drops the marks already in the file. Save the download over `~/.local/state/mnemosyne/monitor/review-marks.json`. The page never applies anything: kb-learn does, after Done reviewing.
- The hook refreshes the page at most once an hour, when a session starts. A page with no proposal at all reloads every 5 minutes (a `meta refresh` with no URL). A page with any proposal (markable or not) has no refresh, because a reload would drop your ticks, the picked file, the shown proposal and the filter. `kb/mnemosyne report --open` gives fresh data now. A snapshot that cannot write the HTML still succeeds and says nothing.
- The SessionStart hook `adapters/claude/hooks/mnemosyne-poke.sh` prints the `status --line` text only when the cached level is `warn` or `bad`. Then it starts `snapshot --if-stale` detached, so a snapshot older than 1 hour (and the report) is refreshed for the next session. It never collects in the foreground and never blocks startup.
- `status`, `status --json`, `status --check`, `selftest` and `report` run the checks now (the KB audit can take several seconds). Only `status --line` is cache-only.

What to do for each card (the pane and the report show the same fix as a Fix line, and the pane's Investigate button asks Claude to find the cause and to change nothing; your permission rules apply):

| Card | Fix |
|------|-----|
| Hooks | Rerun `install.sh` ([Update a machine](#update-a-machine)) for a missing hook script or stable link. `kb/mnemosyne selftest` shows whether the session hook runs. Many `late`, `timeout` or `error` pushes: see [Read or reset the events log](#read-or-reset-the-events-log). |
| Recording | The events log is absent, not writable, open to group or others, or has no event in 7 days. Check the directory mode (700) and file mode (600), and that `KB_EVENTS=off` is not set. |
| KB store | Run `kb/audit-kb.sh` and fix what it lists ([Audit and prune the KB](#audit-and-prune-the-kb)). |
| Index | `kb/search-kb.sh --rebuild-index`. For `semantic-not-built` the Fix line is `kb/search-kb.sh --refresh-semantic`; `install.sh` also starts that refresh ([Set up semantic search](#set-up-semantic-search)). While a semantic build or search holds the index lock, `kb_semantic.py status` prints `busy <seconds>` (the time since the holder took the lock) and the card raises nothing. `semantic-status-failed` means the status call failed, ran past the 10 second limit, or reported `busy` for more than 3600 seconds (the sync's limit for a refresh, so the holder is stuck). For `semantic-status-failed` the pane and the report show the Fix line `kb/setup-semantic.sh`; to see the cause, run `kb_semantic.py status` by hand. A missing private store is only information ([Set up the private KB store](#set-up-the-private-kb-store)). |
| Reviewer run | `kb/kb-learn status`, then [Run the reviewer unattended](#run-the-reviewer-unattended). |
| Reviewer token | Expiring or expired: [Rotate the reviewer token](#rotate-the-reviewer-token). |
| Reviewer schedule | `kb/kb-learn schedule status`, then [Schedule the reviewer](#schedule-the-reviewer). It also shows `marks_watcher` (the job that applies pane marks). |
| Backups | Entry changes or commits older than 2 days in `kb/private` or the clone: commit and push them. The check never fetches. Sync reasons come first: `sync-install-needed` (warn: run `up`), `sync-diverged` (warn: fix by hand), `sync-failing` (warn, 3 failed runs in a row: `kb/mnemosyne sync --force --json`), `in-progress` (warn: finish or abort the merge, rebase or cherry-pick in a store by hand), `sync-stuck` (warn, the last run finished more than 3 days after the last clean run, so sync kept running and stayed not `ok`: `kb/mnemosyne sync --dry-run` shows why; not raised when sync is off, the last result is `ok` or the machine was only idle), `sync-never` (neutral: sync off or never ran). Figures: `sync_age_s`, `repo_behind`, `repo_ahead`, `private_behind`, `private_ahead`, `sync_failures`. See [Keep the KB in sync across machines](#keep-the-kb-in-sync-across-machines). |

## Read or reset the events log

- Location: `${XDG_STATE_HOME:-$HOME/.local/state}/mnemosyne/monitor/events.log`. `KB_EVENTS_LOG` moves it; `KB_EVENTS=off` stops all writes. Nothing is written when the path is inside the clone.
- Format: TSV, one row an event, version 1, 14 columns: `ts`, `v`, `event` (push, guard, search, open, hook, sync, review), `kind`, `actor` (agent, cli, hook, reviewer, monitor), `harness`, `session`, `agent`, `project`, `status`, `ms`, `n`, `slugs`, `detail`. The writers are `kb/kb_events.py` and `kb/kb-events.sh`.
- Rotation: `kb/mnemosyne snapshot` moves the log to `events.log.1`, `.2` and `.3` at 5 MB and drops the oldest. The SessionStart poke runs it, so a machine with sessions rotates by itself.
- What a row holds: time, event, actor, id prefixes (session and agent, at most 12 characters), project name, status, duration, counts, entry slugs, tags, action names, and a search query of at most 120 characters. It never holds prompts, transcripts, tool input, commands, file paths, entry bodies or tokens.
- Read it with `less`, `cut -f` or `awk -F'\t'`. Usage figures count only the `agent` and `cli` actors.
- Reset: delete the files. The next search or snapshot creates them again.

  ```bash
  rm -f "${XDG_STATE_HOME:-$HOME/.local/state}"/mnemosyne/monitor/{events.log*,health.json,health.lock,report.html}
  ```

## Set the review route

The review route is how code gets reviewed on this machine or in this repo. `self-review` step 3 and the pre-commit rule use the route the loaded instructions name; with none, `/code-review` in Claude Code and a manual pass elsewhere.

1. Name the route in an overlay's `global/AGENTS.md` (every session with that [overlay](#add-a-private-overlay)) or in a repo's `AGENTS.md` (that repo).
2. Optional, Claude Code: to replace the recommendation lines of the pre-commit hook's message as well, set `MNEMOSYNE_COMMIT_REVIEW_TEXT` in the shell or in an overlay's `settings.json` `env`.
3. Verify: ask a new session which review route it will use before a commit. The hook's message goes to the model, not to the terminal.

## Extend the review rules

The `change-reviewer` agent reads three layers. Step 4 of the `self-review` skill applies the machine and repo layers on top of its own checks. You can extend them for one machine or one repo without an edit to this repo.

| Layer | Where | Applies to |
|-------|-------|------------|
| base | `adapters/claude/agents/change-reviewer.md` | every `change-reviewer` review; `self-review` does not read it |
| machine | every `*.md` in `${MNEMOSYNE_REVIEW_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/mnemosyne/review}` | this machine; a rule can name the repos it applies to. Never tracked here |
| repo | `REVIEW.md` at the root of the reviewed repo | that repo, once the file is on the source ref (below) |

When the machine rules directory is missing or holds no `*.md`, both `change-reviewer` and `self-review` print `machine rules: none in <dir>`.

The source of `REVIEW.md` is never the branch under review. `change-reviewer` reads it from the base when the base is a commit on the origin default branch, or another branch (a stacked parent); else from the origin default branch. With no safe source it warns and loads no repo rules. `self-review` reads it from `<base>` when a commit range starts on the default branch, else from the default branch.

The layers only add: checks, blocking classes, what to skip among Notes, and project context. They cannot remove or downgrade a base blocking class, change the verdict words, labels, count line, report file rule or read-only rule, or make the reviewer run commands that the brief does not allow. This keeps verdicts comparable, and a repo cannot weaken its own review.

Example `~/.config/mnemosyne/review/service-rules.md`:

```markdown
# Extra review rules

Context: services here run behind a gateway that does authentication.

- Check that each new config key has a default.
- Blocking: a database migration with no rollback step.
- Skip Notes about import order.
- Repos `example-api` only: blocking: a change to a public response field with no version bump.
```

## Record and read review outcomes

Outcomes measure reviewer accuracy. After triage of a code review, record the number of findings for each result: fixed = changed because of the finding, rejected = the finding was wrong, left = not acted on. Count each finding once, in the review that first raised it.

```bash
kb/mnemosyne outcome --blocking-fixed 2 --note-rejected 1 --note-left 3   # flags: --{blocking,note}-{fixed,rejected,left} N
kb/mnemosyne outcome --stats [--days 30] [--project NAME]                 # accuracy = fixed / (fixed + rejected)
```

- `--project` defaults to the name of the main git checkout (a worktree reports the repo name), else the current directory name. `--stats` with no `--project` sums all projects.
- Each non-zero count is one row in the events log ([Read or reset the events log](#read-or-reset-the-events-log)): event `review`, kind such as `blocking-fixed`, actor `monitor` (so it is not a usage figure), `n` the count. No finding text is stored.
- The command says when nothing is written: `KB_EVENTS=off` exits 0, an unwritable log exits 1.
- Stats cover only what the log still holds (a reset or a rotation drops old rows).

## Review a diff with pr-review

The `pr-review` skill ([SKILL.md](../skills/pr-review/SKILL.md)) reviews the local diff of a repo in separate sandboxed `claude -p` processes. It writes nothing to GitHub. It costs money: up to six passes at the per-pass budget (default 1.00 USD each), plus a canary for each new CLI version. A private [profile](#review-a-diff-with-pr-review) sets its own pass count and `budget_usd`, without a cap, so a run with one can cost more.

1. Set up once per machine: Linux with bubblewrap (`/usr/bin/bwrap`) and unprivileged user namespaces, as for the [eval runner](../kb/evals/README.md). On any other system the script refuses to run.
2. The token file is `~/.config/agent-evals/claude-token` with mode 600, the same file as [Run the evals](#run-the-evals). Use another file with `PR_REVIEW_TOKEN_FILE`, or `token_file` in `~/.config/pr-review/config.json`. The config file also accepts `claude_bin`, `model`, `budget_usd`, `timeout_s`, `runs_root` (not under `/tmp`), `state_dir` and `max_parallel` (positive integer, default 3 from `pipeline.json`: how many passes run at once on the machine, over all runs, so that they do not exhaust memory).
3. The script runs the native `claude` binary, `/usr/lib/claude-code/claude` when it exists, else `claude` on `PATH`. It refuses a wrapper script: name the binary with `PR_REVIEW_CLAUDE_BIN`, or `claude_bin` in the same config file.
4. Run it: `/usr/bin/python3 -B skills/pr-review/scripts/review.py --repo <path>`. Options: `--base <ref>` (default: merge-base with the default branch of `origin`), `--model <m>` (default `sonnet`), `--out <dir>` (inside the repo only where git ignores it). `--model` beats a pass row in `pipeline.json`, which beats the config file, which beats the pipeline default.
5. The canary checks, with two short paid runs, that the CLI loads no planted instruction file and cannot read outside the exported tree. A review runs it when no cached pass exists for this CLI binary, its flags and its environment settings. Run it alone with `review.py canary`.
6. Read `report.md` in the printed run folder (`findings.json` has the same result as data). A changed file outside the drop rules that no pass read, a binary one included, makes the verdict `not_ready`. Exit codes: 0 complete, 3 incomplete or failed, 2 refused, 128 + signal number when interrupted.

Where things are: run folders in `~/.cache/pr-review/runs` (mode 700; the newest 10 with a report stay, or `limits.keep_runs` in `pipeline.json`, plus the current run until the next one starts; a run that ends without a report leaves no folder, and after a SIGKILL or a signal during `review.py canary` the next run removes it), the canary cache, the event log `events.jsonl` (one end event with a reason per started run) and the pass slot locks `locks/slot-*.lock` (freed when their process ends) in `~/.local/state/pr-review`.

Profiles: `--profile <name>` changes only the persona, the context and the pass list. The default is `self`; [team](../skills/pr-review/profiles/team.json) words findings for a colleague. Sandbox, stripping, pre-scan, verdict rules and `max_parallel` are the same for all.

Private layer, in `~/.config/pr-review/`:

- `profiles/<name>.json` adds a profile or replaces the shipped one of that name. Keys, all optional: `persona` (text), `context` (paths relative to `~/.config/pr-review/`, or to the skill folder for a shipped profile; no `..`) and `passes` (rows as in `pipeline.json`; without it, those rows).
- `lenses/<name>.md` adds a lens or replaces the shipped one, for every profile.

A run is refused, before anything is paid for, on an unknown key, an oversize file, a private link that leaves its folder, or a private file inside the reviewed repository or another worktree of it. A config folder there is refused only when it holds `profiles` or `lenses`, so a dotfiles repository at `$HOME` can be reviewed. Shipped files are not checked, so the checkout that holds the running skill can be reviewed. `findings.json` records the profile name and a hash of what it injected.

Add a lens or a pass:

1. Write `skills/pr-review/lenses/<name>.md`: what to look for, what is out of scope, and the meaning of `blocking`, `should_fix` and `note`.
2. Add a row to `passes` in `skills/pr-review/pipeline.json`: `"<name>": {"lenses": ["<name>"]}`. A row can also set `model`, `budget_usd` and `timeout_s`. No code change is needed. Each pass adds cost.
3. Verify with the offline suite: `/usr/bin/python3 -B -m unittest discover -s skills/pr-review/tests`.

Troubleshooting:

| Symptom | Action |
|---------|--------|
| Waiting for a free pass slot | Normal: other passes or runs hold all slots. Wait, or raise `max_parallel` |
| Refused: no sandbox | Check step 1 |
| Refused: the binary is a script | Set `PR_REVIEW_CLAUDE_BIN` to the native binary |
| Refused: the token file | It must exist with mode 600. To replace the token, see [Rotate the reviewer token](#rotate-the-reviewer-token) |
| Refused: canary | Do not bypass it: a CLI update can change which files it loads. Read the reason |
| Refused: lock | Another review of the same repo runs. Wait for it |
| Exit 3 | The report names the failed, timed out, over budget or unreadable pass. Its area is not reviewed |
| The report lists refused proxy requests | The CLI asked the API for something the proxy does not allow. The pass can still count as complete: read the listed reasons before you trust its result |

## Run tests

From the repo root, offline. With a real `HOME` these suites build fake homes themselves and do not touch yours. Set `GIT_CONFIG_NOSYSTEM=1` so the macOS system git config does not open keychain dialogs.

```bash
bash tests/test-gitignore.sh
bash tests/test-install.sh
bash tests/test-cutover.sh
bash tests/test-leakcheck.sh
bash tests/test-docs.sh
bash adapters/codex/tests/run.sh                      # every Codex suite; can take more than 10 minutes
bash tests/test-relocatable.sh                      # install from a clone at its own path, the stable symlink, the delegation hook, --adopt and the private store move
(cd kb && bash test-search-kb.sh && bash test-audit-kb.sh && bash test-kbentry.sh)
bash kb/test-learn.sh                                 # kb-learn, once per interpreter
bash kb/test-events.sh                                # the events log writers and mnemosyne outcome, once per interpreter
bash kb/test-mnemosyne.sh                             # the health monitor and the sync (kb/mnemosyne), once per interpreter
bash adapters/claude/tests/mods-mechanical.sh         # the two mods: validate, test, capability pins; skips without claude 2.1.326 or newer
bash kb/test-learn-eval.sh                            # the reviewer recall eval, the judge eval and the curate eval, offline (the real evals cost money)
python3 -B -m unittest discover -s kb/evals/tests    # needs a commit: it reads HEAD
/usr/bin/python3 -B -m unittest discover -s skills/pr-review/tests    # pr-review, offline; its sandbox tests need Linux with bubblewrap
kb/evals/tests/linux-docker.sh                       # the same suite on Linux (bubblewrap), in Docker, from a Mac
```

Verify: each shell suite ends with `Failed: 0` (or `N/N passed`) and the Python suites with `OK`. A skipped test is named in the output. Not part of the suites above:

- `adapters/claude/tests/*.sh` (except `mnemosyne-poke-mechanical.sh`, `kb-sync-poke-mechanical.sh` and `kb-description-limit-mechanical.sh`, which are fully isolated and run from any clone against the hooks beside it) run against `~/.claude` and `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}`, so only from an installed home. The commit gate runs them. The memory-system test writes a probe entry to `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/entries` and removes it.
- `kb/test-semantic.sh` (fake embedder; it also covers the `similar` subcommand that upkeep uses) and `kb/smoke-semantic.sh` (real model) need the semantic venv from `kb/setup-semantic.sh`; without it the first exits 1.
- `kb/leakcheck/test-live.sh` makes 3 real judge calls.
