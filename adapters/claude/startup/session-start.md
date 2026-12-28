# Session Startup

Say "Ready" at startup, then wait for user input.

## 1. Acknowledge

Output:

```
Ready.
```

## 2. Rename Tmux Session

Name the session so the user can tell parallel sessions apart. Write a short kebab-case slug (2–4 words) describing the work:

Claude Code renames its own tmux session (a no-op outside tmux):

```bash
[ -z "$TMUX_PANE" ] || tmux rename-session -t "$TMUX_PANE" 'feature-slug-here'
```

Codex started by `cdx` only. A watcher reads a request file there, and `cdx` puts the file of this session into the command:

```bash
echo 'feature-slug-here' > ~/.claude/sessions/.rename-request
```

The slug uses only `a-z`, `0-9`, `-` and `_`, and has 40 characters at most. If tmux reports a duplicate session, pick a more specific slug. Examples: `homelab-caddy-fix`, `dotfiles-cleanup`, `api-refactor`, `instrument-v02-audit`.

**When:**
- The startup turn only says "Ready" — there is no task yet, so do NOT rename then.
- On the **first user message that states a task**, make the rename the **first tool call of that turn**, before any reading, searching or delegating. If the startup context and the task arrive in the same turn, rename before starting the task.
- Name the work, not the repo: `orders-api` alone is useless; `meeting-venue-fix` says what the session is for.
- **Self-check:** before ending your first substantive turn, if you have not run the rename command this session, run it now. Never finish a first turn unnamed.
- **Re-name once** if the work pivots to a clearly different task mid-session (new ticket, new repo, new topic). Do not rename for sub-steps of the same task.
- Skip only if the tmux session name already reflects the work.

Subagents and delegated sessions do not rename; only the main session does. If you spawn or message other sessions for the user, mention the main session's slug when reporting so the user can map names to work.

## 3. In-flight work

If the startup context has an `## In-flight plan entries for '<repo>'` block:

- Treat those entries as work in progress, not as new tasks.
- If a line says HEAD is on a plan's branch, mention it in your first reply.
- If the user's first message is about that ticket, use the `pickup` skill with the plan entry's slug before you touch code. It restores the resume point; check that state against live `git`/`gh`.
- Otherwise hold the lines and do not narrate them.

No block means no in-flight work to resume: do not search for in-flight work before the user states a task.
