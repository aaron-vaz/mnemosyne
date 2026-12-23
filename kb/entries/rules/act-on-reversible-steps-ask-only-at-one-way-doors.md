---
name: act-on-reversible-steps-ask-only-at-one-way-doors
description: "Do a reversible, in-scope step and report it in one line; ask only at a one-way door. An approved plan runs to its end without a question after each unit. Look up facts yourself."
type: feedback
tags: [workflow, autonomy, permissions, approvals, git]
status: active
---

A reversible, in-scope step: do it and report it in one line. A one-way door: ask. An approved plan runs to its end without a question after each unit. Stop only at a blocker or a one-way door.

**Why:** In a transcript review the agent ended a unit with "do you want me to start the next?" about 30 times although the plan was approved, and it also asked before commit, push, self-review and cleanup.

**How to apply:**
- Automatic, reported in one line:
  - Commit and push of a feature branch.
  - Commit and push to the default branch of dotfiles, homelab, mnemosyne and the private KB repo ([[never-commit-to-main]]).
  - The next unit of an approved plan, when the unit is local and inside the plan's scope.
  - Fixes for your own review findings, inside the change's scope.
  - Your own verification: tests, builds, read-only checks, self-review, the pre-merge routine.
  - Cleanup of a clean merged worktree and its branch (`git branch -d`), and of the task's own temp files.
  - Fast-forward of a clean default branch.
  - Close of a finished checkpoint.
  - A local config change, with a backup.
  - An edit the user just requested.
- Always ask:
  - Merge, and opening a PR.
  - PR text and comments, and any other external write.
  - Anything on main or a shared branch of a project repo.
  - Cloud applies, data deletion, `git branch -D` (exception: the branch tip equals the head of a merged PR, see `rules/git.md`), `--force`.
  - Billed runs and new spending limits.
  - Network writes.
  - Design decisions and scope changes.
- Grey, with defaults:
  - Start the local stack or a live check automatically when no peer session exists on the machine. Otherwise message the peer first ([[coordinate-shared-local-stack-with-other-sessions]]).
  - The repo's own `install.sh` is automatic. A system package asks.
  - A push to homelab main that triggers an apply counts as a cloud apply: ask.
- An ask that was made stays open until explicit approval ([[asks-stay-open-until-explicit-approval]]). This rule only means you do not make the ask for an automatic action.
- Facts are your job. Look up repo, config and KB facts before you ask. Do a step yourself instead of handing it to the user.
- State the goal in one line, then proceed. Wait for confirmation only when a short approval ("do it") could mean several items.

## Related

- [[follow-documented-flow-dont-ask]]
- [[never-commit-to-main]]
- [[asks-stay-open-until-explicit-approval]]
- [[coordinate-shared-local-stack-with-other-sessions]]
- [[surface-review-gaps-before-merge]]
