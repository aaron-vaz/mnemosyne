---
name: pre-merge-due-diligence
description: The standard checks before a PR merges - spec archived, claims match code, full build, real run, regression guard proven red, independent re-review after every blocking fix, gaps surfaced, merge side effects read. Run it in full; a conditional merge stops on any gap.
type: feedback
tags: [pull-requests, merge, review, testing, verification, process, standing-rule]
status: active
---

Merging is the last step of a fixed routine, not a judgement call made from green unit tests. Run every step, in order, and write the result of each down. Skipping one is a gap.

**Why:** A fix passed its module tests, then a different-model review and a run on a real local stack found three smaller flaws, an overclaim in the PR text (the PR said the fix covered the only path; a second path had the same bug), and cases never exercised. None showed in the first green run. The repo had no PR CI, so the checks the agent ran were the only gate. The user called this standard due diligence that belongs in writing.

**How to apply:** Before any `gh pr merge` (and before telling the user a PR is ready):
1. **Scope and spec.** The change's spec exists, its tasks are all done, and it is archived in the PR branch when the repo requires that. Every claim in the PR text ("only", "every", "never") is checked against the code; fix the text or the code.
2. **Base.** Fetch, and review against the current base. The branch is not behind, or is rebased.
3. **Build and tests.** Lint, then module tests, then the full build (no PR CI means yours is the only full gate). Read the whole output and the exit status; no skips; the right modules shown ([[verify-before-claiming-pass]]).
4. **Regression guards proven red.** Put the bug back and see each new guard fail ([[prove-a-regression-guard-red]]).
5. **Run it for real.** Start the app and exercise the touched path end to end on a local stack, after agreeing the stack with any other session ([[coordinate-shared-local-stack-with-other-sessions]]). Say which rows or inputs were seeded by hand and which came through the product path. Do the same run before a handover to the user, not only before a merge.
6. **Independent review, then re-review.** A different model reviews the full diff against the base. Fix every blocking finding: a correctness bug; a confirmed risk with a named trigger (data loss, security, concurrency/race, contract break, reachable error path), even if rare; a violation of a stated constraint, acceptance criterion or repo rule (style-only rules excepted, see below); a gap in what the change claims to do or fix; a false statement in docs or PR text that would mislead; a missing or ineffective test for changed behaviour (a bug fix with no regression guard, or a test that cannot fail) where the repo has a practical way to test it; or a behaviour change that the brief or user did not ask for (this class goes to the user and is not auto-fixed). Review the fixes again and re-run the affected checks; repeat until no blocking finding remains. Everything else, including extra test cases beyond that, is a note. A written rule that is only about style, naming, layout or wording is a note, unless a lint or build check that enforces it fails (then blocking). List each note, unfixed by default, because a notes-only round costs a fix and a re-review without changing whether the change can merge. End with one table of findings. Record the outcomes once, unless the orchestrator already did: `"${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/mnemosyne" outcome` ([docs/runbooks.md](../../../docs/runbooks.md#record-and-read-review-outcomes)).
7. **Gaps.** List every case not exercised and every path the PR does not cover. A gap in what the PR claims to fix, on a conditional merge, means stop and ask ([[surface-review-gaps-before-merge]]).
8. **Text.** PR body and commits describe the change, not the decision history, with an AI-slop pass and no session URLs.
9. **Merge side effects.** Read what a merge to the base triggers (deploy workflows and their path filters) and tell the user.
10. **Handover and cleanup.** Claude's own non-trivial work gets the junior walkthrough first. After the merge, stop what you started and remove the clean merged worktree.

The agent may not be allowed to run the merge: if a permission check refuses it, report the state and hand over the command; do not route around it.

## Related

- [[verify-before-claiming-pass]]
- [[surface-review-gaps-before-merge]]
- [[review-against-base-branch]]
- [[prove-a-regression-guard-red]]
