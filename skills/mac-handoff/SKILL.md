---
name: mac-handoff
description: Use for iOS or Xcode work, building or testing Swift, the iOS simulator or screenshots, and when briefing the agent on the remote Mac. Not for changes to the mac-env or remote-session tools themselves, and not for reading Swift on this machine.
---

# Mac handoff

The Linux machine is the iOS dev home: edit, commit and run agents here. The Mac is a build, test and simulator host. Two routes reach it. `mac-env` is the default. `remote-session` is for work that needs an agent or a person at Xcode. Both tools live in the dotfiles repo and their runbook is `docs/agents/runbooks.md`, with the sections "Use the remote Mac as an iOS build and test host" (`mac-env`: setup, verbs, exit codes) and "Hand a brief to an agent on the remote Mac" (`remote-session`, brief template). This skill adds the coordinator's rules and does not repeat that text. Machine and project facts (addresses, ports, repo layout, test accounts) are looked up in the KB and the project's docs, never guessed and never written here.

## Which route

- **`mac-env` (default):** edit here, then sync, build, test, run, screenshot and pull the results.
- **`remote-session` (Mac agent):** only when the work needs an agent or a person at Xcode: SwiftUI preview or UI iteration, signing or provisioning, an Xcode trust prompt (package macros or plugins), or a long exploratory session.
- **One writer per change.** The routes use different Mac directories (`mac-env`: its own synced workdir; `remote-session`: a git worktree on branch `session/<id>`), so a sync does not overwrite the Mac agent. But two writers on one change diverge: the Mac agent commits on its branch while you edit and sync here. Use one route per change.
- The default workdir id is `<top-level dir name of the checkout>-<branch>`, so two worktrees of one repo differ. With two client machines on the same repo and branch, pass `--id` with a host suffix, and pass the same `--id` to every verb including `clean`: a verb without it uses the default id, a different workdir and lock.

## Prerequisites

- **`mac-env`:** `mac-env status` answers. The dispatcher is installed (`mac-env install`, runbook "Set up"). `MAC_ENV_HOST` (or `REMOTE_SESSION_HOST`) is set in `~/.localrc`. Run `mac-env install` again after any change to `dispatch.sh` in the dotfiles repo. The repo has a committed `.mac-env` file. Origin is fetched and you work on the right branch.
- **`remote-session`:** `remote-session list` answers. "Permission denied" usually means a locked password manager has emptied the ssh agent: ask the user to unlock it. The target repo and every repo it depends on are fetched; brief against `origin/main` or a pushed branch and SHA. The user attaches once to answer the trust and MCP prompts of a new worktree: ask for it, never answer them.

## Steps: mac-env

1. **Sync** (`mac-env sync`) after every edit. The Mac workdir mirrors this tree. Never edit in the Mac workdir: the next sync overwrites it.
2. **Build, then test, long-polled.** Any build or test that may take over two minutes (always the first build of a branch) starts with `--detach`: `mac-env build --detach` or `mac-env test --detach` (put `--xcresult` on `wait`: with `--detach` it is refused, exit 2). Require exit 0 and the line `STARTED`, and keep the `STAMP:` value. Then run `mac-env wait --stamp <STAMP> --timeout 240` as a separate tool call each time. A `wait` without `--stamp` can print the previous job's result. A different `STAMP:` in the output of `wait` is an error. Keep `--timeout` at or below 480. The tool-call timeout must be at least the wait timeout plus 120 s (wait 240 needs 360000 ms). Exit 5 means still running (it prints RUNNING and the last log lines): call `wait` again. No sleep loops, no file polling, no `status` loops. Run foreground only for short work, such as one `--only <identifier>` suite after a warm build. Run the tests of the change, then the full suite before you call it done. Then `mac-env run` and `mac-env screenshot` when the change is visible.
3. **Check `RESULT:` and the exit code:** 0 pass; 1 failure (build or test FAIL, or a missing thing; from `wait`, read the `REASON:` line first: cancelled, job died or no job for the id is not a failed build); 2 usage or validation (bad flag, bad `.mac-env`); 3 sync prerequisite missing (the client resends a full bundle itself and returns that result; if you still see 3, treat it as a failure and report it); 4 locked; 5 still running (not a failure); 255 connection failed (see Real-Mac traps). After a 255 from any verb other than `wait`, run `mac-env status` before you retry: a 255 can also be a refused key. `wait` pulls the results like a foreground run. Read the `LOCAL:` paths (summary, then log) on this machine. Never read Mac files over ssh. Nothing on the Mac pushes to this machine: this machine pulls.
4. **Exit 4:** a job holds the lock. Run `mac-env status` (its `JOB:` line), then `wait --stamp <STAMP>` if it is your detached job. If it stays locked, report to the user. Never clear locks by hand.
5. **Cancel.** `wait` and `cancel` cover detached jobs only: a foreground run has no job record, so `cancel` prints "CANCEL: nothing running" and exits 0. Only a "CANCELLED:" line proves a cancel. `mac-env cancel` stops a detached job (it kills the job's whole process tree and frees the lock). Never kill the client to stop a Mac job: the job outlives the client by design.
6. **Backend** (only when the check needs a live API; else fixtures and unit tests): `mac-env tunnel up|down`. There is one tunnel per local user. Run `mac-env tunnel down` only when your own `tunnel up` printed "tunnel up (pid ...)". If it printed "tunnel already up", another session owns it: leave it running and say so.
   - Ask the user which session owns any shared local stack before you start it. Start it from the worktree of the change under test.
   - Stop the tunnel with `mac-env tunnel down` (only as above). Keep the pid of the stack you start and stop it by that pid at the end.
   - A billed step (paid provider calls) needs the user's go each time.
   - Base URL and test accounts come from the KB and the project's docs.
7. **Screenshots for UI changes:** view every file yourself. You do not accept "looked fine".
8. **Review.** Have a different model review a non-trivial diff (skill `adversarial-review`).
9. **Pass the rules on.** When iOS is the source of truth, the report's tables (state names, copy keys, test names, thresholds) become the brief for the other platform. A port to another platform waits for the iOS report.

## Steps: remote-session

1. **Reuse or start.** `remote-session list`. An open session for the same work gets the new brief through `remote-session send`. Otherwise `remote-session start ... --detach` (the `tui` adapter needs an agent command, see the runbook), then ask the user to attach once. One agent per worktree.
2. **Write the brief** from the runbook template, in a file outside any repo. Beyond the template it states: a turn budget (about 120 tool rounds, work sized to 60%), the handoff note path (written in the first 3 rounds), the report path (DONE or PARTIAL, by 85%), the git rule (commit yes; push and PR only on the user's go), that the session runs local commands and not ssh, the files to read first, what is decided and what is open, and what is out of scope. Name every dependency by branch and SHA.
3. **Backend.** Say "Backend: none" or name it. The Mac session starts no backend and asks when it misbehaves. Start it as in mac-env step 6; a simulator reaches only the Mac's own loopback, so the tunnel carries the ports the app's dev config reads. Put the base URL, the accounts and the server state of each check in the brief.
4. **Screenshots** for UI changes, as the template says. A repo whose AGENTS.md has no screenshot rule gets one through the same brief, as a separate docs commit.
5. **Coordinate.** Wait; do not poll files in a loop. Read the handoff note or the pane a few times at most. Answer questions with `send`.
6. **Verify yourself.** Read the report, the whole diff and the test log. View every screenshot. For a backend check, compare the server state to what the app showed. Different-model review as in mac-env step 8. Pass the tables on as in step 9.

## Cleanup at merge

- **mac-env:** `mac-env cancel` for any job you started detached and abandoned, `mac-env tunnel down` (only if you started the tunnel), `mac-env clean` for each id (refused while locked), stop the stack you started, remove merged worktrees and their branches here.
- **remote-session**, in this order:
  1. Send a cleanup brief for the Mac-local items: delete the simulators the session created, kill leftover `xcodebuild`, remove temporary credentials it was given.
  2. End the agent (`/exit` or kill its tmux session), then `remote-session clean <id>` from here.
  3. `remote-session list`: clean each other old session whose branch is merged. Ask the user about dirty or unpushed ones.
  4. Here: stop the tunnel and the stack you started (keep data volumes), remove merged worktrees and branches.

## Anti-patterns to avoid

Each one failed before or is cheap to get wrong. The reason is stated so you can judge the edge cases.

- **Bad:** a subagent drives the Mac with hand-written ssh instead of `mac-env` or the open session. **Good:** `mac-env`, or a brief to the open session. The ssh races the Mac session and leaves an orphan `xcodebuild`.
- **Bad:** editing code in the Mac workdir. **Good:** edit here and sync. The next sync overwrites the workdir.
- **Bad:** `mac-env` and a Mac agent in the same workdir. **Good:** one route per change. Two writers diverge: the Mac agent commits on its branch while you edit and sync here.
- **Bad:** ignoring exit 4, or clearing the lock by hand. **Good:** `mac-env status`, `wait` for your own job, else report. Another verb (build, test, sync, run, sim, clean) holds the lock.
- **Bad:** a foreground build or test for a cold or large build, or sleeping and polling loops. **Good:** `--detach`, then `wait`. The reasons: the tool-call limit, dropped connections and wasted turns.
- **Bad:** killing the client to stop a Mac job. **Good:** `mac-env cancel` for a detached job. The job outlives the client.
- **Bad:** a brief with no backend line. **Good:** "Backend: none" or the named backend. Without it the Mac session invents a backend or tests nothing.
- **Bad:** accepting "screenshots looked fine". **Good:** view the files. A report can claim a check that nobody made.
- **Bad:** answering the trust or MCP prompts, or starting a second agent in a worktree that has one. **Good:** ask the user to attach; one agent per worktree. The prompts are the user's decision.
- **Bad:** starting a shared local stack, or leaving a tunnel or stack running. **Good:** ask the owner first, stop the stack you started by pid and the tunnel only if you started it. Another session's data and ports depend on it.
- **Bad:** push, PR or merge on the Mac's report alone. **Good:** wait for the user's go. Nobody has reviewed the work yet.
- **Bad:** asking the Mac session to run `remote-session` or to delete its own worktree. **Good:** both run here, after the agent ends. The tool is not installed there, and `clean` refuses while the tmux session runs.

## Real-Mac traps

- **Package resolution (SwiftPM)** clones with the Mac's git. A burst of parallel ssh connections to one git host can be blocked for minutes by a gateway intrusion-prevention rule. Symptom: a build stuck in "Checking out ... of package", or connect timeouts. Fix, on the user's side: route that host's ssh over port 443 in the ssh config of the Mac and of this machine. Never work around it with ad-hoc ssh to the Mac: report it. The `~/.ssh` files are the user's: an agent does not read or edit them.
- **The Mac's `.local` name can flap** between "no route" and a connection that stalls. If `wait` itself returns 255, run it again. If it keeps failing, tell the user to set `MAC_ENV_HOST` to the Mac's stable address.
- **A cold first build takes about 5 minutes on a mid-size project and can run over 15 minutes:** that is why detach and wait is the default.

## Known limits

- Verified on a real Mac: install, sync, build, test, detach plus wait, cancel, run, screenshot. Not yet verified there: a forced-command key (`MAC_ENV_KEY`) and `tunnel`. On an unexpected failure read the summary and report to the user. Do not improvise ssh.
- A job outlives its client, so an abandoned job keeps the lock until it ends or you cancel it.
- A dropped ssh connection can leave a foreground build holding the lock until it ends. Run `mac-env status` and wait for the lock to clear before the next `sync`.
- Submodules arrive empty and LFS files as pointers.

## Completion Checklist

- [ ] The route was chosen by the rules above, and one writer used the workdir.
- [ ] mac-env: `RESULT: PASS` with exit 0 for build and the tests of the change, and the full suite passing, long jobs run with `--detach` and `wait`; the `LOCAL:` logs were read here.
- [ ] remote-session: the brief named its dependencies by SHA and its backend, and the report is DONE with its diff and test log read.
- [ ] Every screenshot of a UI change was viewed.
- [ ] Backend checks were compared with the server state.
- [ ] The other platform's brief carries the report's tables.
- [ ] Cleanup ran: mac-env (`cancel` of abandoned jobs, `tunnel down` if you started it, `clean` per id, stack, worktrees) or remote-session (Mac-local items, agent ended, `clean`, tunnel, stack, worktrees).
