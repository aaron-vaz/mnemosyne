---
name: mac-handoff
description: Use when handing work that needs Xcode, an iOS simulator or the remote Mac to an agent on that Mac, or when writing its brief. Not for changes to the remote-session tool itself, and not for reading Swift on this machine.
---

# Mac handoff

Work that needs Xcode runs on the remote Mac, in an interactive agent session. This machine briefs it, runs anything it depends on, verifies the result and cleans up. The tool (`remote-session`: start, send, list, attach, clean, adapters) and the brief template are in the dotfiles repo, `docs/agents/runbooks.md`, section "Hand a brief to an agent on the remote Mac". This skill adds the coordinator's rules and does not repeat that text. Machine and project facts (addresses, ports, repo layout, test accounts) are looked up in the KB and the project's docs, never guessed and never written here.

## Prerequisites

- `remote-session list` answers. "Permission denied" usually means a locked password manager has emptied the ssh agent: ask the user to unlock it.
- The target repo and every repo it depends on are fetched. Brief against `origin/main` or a pushed branch and SHA, never a stale local checkout.
- The user attaches once to answer the trust and MCP prompts of a new worktree. Ask for it; never answer them.

## Steps

1. **Reuse or start.** `remote-session list`. An open session for the same work gets the new brief through `remote-session send`. Otherwise `remote-session start ... --detach` (the `tui` adapter needs an agent command, see the runbook), then ask the user to attach once. One agent per worktree. Never drive the Mac with ssh commands from a subagent; plain ssh is for read-only checks and copying files.
2. **Write the brief** from the runbook template, in a file outside any repo. Beyond the template it states: a turn budget (about 120 tool rounds, work sized to 60%), the handoff note path (written in the first 3 rounds), the report path (DONE or PARTIAL, by 85%), the git rule (commit yes; push and PR only on the user's go), that the session runs local commands and not ssh, the files to read first, what is decided and what is open, and what is out of scope. Name every dependency by branch and SHA.
3. **Decide the backend.** A task that needs only fixtures, previews or unit tests says "Backend: none". A task that needs a live API gets it from this machine:
   - Ask the user which session owns any shared local stack before you start it. Start it from the worktree of the change under test.
   - Make it reachable from the Mac. A simulator reaches only the Mac's own loopback, so open a reverse tunnel from here for the ports the app's dev config reads. Keep the process and stop it by its pid at the end.
   - Put the base URL, the test accounts and the exact server state of each check in the brief. The Mac session starts no backend and asks when it misbehaves.
   - A billed step (paid provider calls) needs the user's go each time.
4. **Require screenshots** for UI changes, as the template says. A repo whose AGENTS.md has no screenshot rule gets one through the same brief, as a separate docs commit. You do not accept "looked fine": you view the files.
5. **Coordinate while it runs.** Wait; do not poll files in a loop. Read the handoff note or the pane at most a few times. Answer questions with `send`. Work here that does not depend on the result can go on. A port to another platform waits for the iOS report when iOS is the source of truth.
6. **Verify the result yourself.** Read the report, the whole diff and the test log. View every screenshot. For a backend check, read the server state (the project's own state tools and logs) and compare it to what the app showed. Have a different model review a non-trivial diff (skill `adversarial-review`).
7. **Pass the rules on.** The report's tables (state names, copy keys, test names, thresholds) become the brief for the other platform.
8. **Clean up when the work merges**, in this order:
   1. Send a cleanup brief for the Mac-local items: delete the simulators the session created, kill leftover `xcodebuild`, remove temporary credentials it was given. The Mac has no `remote-session`: the session runs no `remote-session` command.
   2. End the agent (`/exit` or kill its tmux session), then run `remote-session clean <id>` from here (runbook step 7).
   3. Run `remote-session list` and clean each other old session whose branch is merged. Ask the user about dirty or unpushed ones.
   4. Here: stop the tunnel and the stack you started (keep data volumes), remove merged worktrees and their branches.

## Anti-patterns to avoid

Each one failed before or is cheap to get wrong. The reason is stated so you can judge the edge cases.

- **Bad:** a Linux subagent drives the Mac with hand-written ssh commands. **Good:** send the brief to the open session. The subagent races the Mac session in the same worktree and leaves an orphan `xcodebuild`.
- **Bad:** a brief with no backend line. **Good:** "Backend: none" or the named backend. Without it the Mac session invents a backend or tests nothing.
- **Bad:** accepting "screenshots looked fine". **Good:** view the files. A report can claim a check that nobody made.
- **Bad:** answering the trust or MCP prompts, or starting a second agent in a worktree that has one. **Good:** ask the user to attach; one agent per worktree. The prompts are the user's decision, and two agents corrupt each other's edits and builds.
- **Bad:** starting a shared local stack, or leaving a tunnel or stack running. **Good:** ask the owner first, stop by pid what you started. Another session's data and ports depend on it.
- **Bad:** push, PR or merge on the Mac's report alone. **Good:** wait for the user's go. Nobody has reviewed the work yet.
- **Bad:** asking the Mac session to run `remote-session` or to delete its own worktree. **Good:** both run here, after the agent ends. The tool is not installed there, and `clean` refuses while the tmux session runs.

## Completion Checklist

- [ ] The brief named its dependencies by SHA and said Backend: none or the backend.
- [ ] The report is DONE, and its diff, test log and every screenshot were read here.
- [ ] Backend checks were compared with the server state.
- [ ] The other platform's brief carries the report's tables.
- [ ] Cleanup ran in order on both machines: Mac-local items, agent ended, `remote-session clean`, tunnel, stack, worktrees.
