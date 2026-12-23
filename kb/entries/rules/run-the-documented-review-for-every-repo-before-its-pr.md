---
name: run-the-documented-review-for-every-repo-before-its-pr
description: Run every step a repo's runbook documents (self-review, independent review by another model, live tests, docs pass) for each repo of a change before opening its PR, without being asked, and report what ran and what did not.
type: feedback
tags: [process, review, pull-requests, runbooks, standing-rule, quality]
status: active
---

For every repo a change touches (API, shared client, each app), run the review and checks the runbook documents before you open that repo's PR. Do not wait for the user to ask. A small diff does not skip the step: the review step exists for each repo, not only for the largest one.

**Why:** On 2026-12-21, after the API and Android work were reviewed, the shared-client change went to a PR with only the author's own tests. The user had to ask "have we done our review on shared at least so we can merge that?" and then said "do I need to keep asking you about that? It's a documented process." The shipping runbook lists the self-review, the live run against the API branch and the review passes as steps, per repo, before each PR.

**How to apply:**
- Before opening any PR, walk the runbook's step list for that repo (for a contract change: the repo's shipping runbook) and run each step. Review with a different model than the one that wrote the change (skill `adversarial-review`), and fix or report findings.
- Put the result in the PR body: which checks ran with counts, which did not run and why (for example a billed live test that needs the user's go).
- Never open a PR and say "the review is still to do". If a step cannot run, say so in the first message that mentions the PR.
- Merging still needs the user's go for each repo; the review is not that go.

## Related

- [[lead-a-plan-review-with-the-top-level-fix]]
- [[surface-review-gaps-before-merge]]
- [[review-against-base-branch]]
