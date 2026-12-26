## Delegation in Codex

Codex does not route work to agents by itself. Spawn them by name when the task fits:

- Implementation across more than 3 files or several modules: spawn `impl-orchestrator`. It splits the work and spawns `implementer`, `quick-editor` and `test-runner` itself.
- One small, clear change (up to about 5 files, no design decisions): one `implementer`. A mechanical 1-3 file edit: `quick-editor`.
- Run builds, tests or lint and report the real output: `test-runner`.
- Locate code or map a module: `scout`.
- Independent review of a finished change: `change-reviewer`, briefed with the worktree path, the diff range, a two-line intent and the known decisions it must not flag.
- Fan out N independent items in batches of 3-5 across parallel agents, then reconcile once yourself.

Briefs are self-contained, because agents do not see this conversation. Include the repo, worktree path, done criteria, no outward writes and no kill-by-pattern.

Read-only agents (`impl-orchestrator`, `change-reviewer`, `scout`, `test-runner`) are read-only by instruction only: Codex has no per-agent tool or sandbox limits, so they inherit this session's permissions.
