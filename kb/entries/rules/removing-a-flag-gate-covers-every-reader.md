---
name: removing-a-flag-gate-covers-every-reader
description: When a feature flag stops gating the server, find every reader (server, shared client, iOS, Android) in the same task; a row left off hides the screen in clients that still read it.
type: feedback
tags: [feature-flags, cleanup, clients, process, standing-rule]
status: active
---

Treat "clean up a feature flag" as work in every repo that reads it, not only the server. Before you call it done, search each repo for the flag name, and for each reader either remove the gate or make sure the row's value keeps that reader working.

**Why:** A server change removed the gates but kept the flag row, seeded off, for old app builds. The shared client and the iOS app still gated a screen on that flag and failed closed, so the screen disappeared. The user's reaction: "why did we only do half the work?". The row should have been forced on, and the client gates removed in the same effort or tracked as a named follow-up.

**How to apply:**
- When a PR removes or ignores a flag on the server, grep the shared client, iOS and Android for the flag name before you merge, and list each reader in the PR body.
- If an old build still reads the row, set the row to the value that keeps the feature on. Do not leave a default-off seed.
- Put the client removal and the later row drop in the task list or a checkpoint, not only in a sentence in the PR body.
- A seed that uses `ON CONFLICT DO NOTHING` never changes an existing row. To change a seeded value on existing databases, use a seed that updates it (an `afterMigrate` file), because a migration runs before the seed on a fresh database.

## Related

- [[surface-review-gaps-before-merge]]
