---
name: "batch-slow-test-suites"
description: "When a test suite is slow, do not rerun it after each fix: fix workers run only the changed cases, batch all fixes, then run each slow suite once, one at a time. Put this in every delegation brief."
type: feedback
tags: [testing, delegation, cost, verification]
status: active
---

Run slow suites once, on the final batch of fixes, never in parallel with each other.

**Why:** A delegated build reran suites of many minutes after separate review-fix passes, sometimes two at once, and turned a long job into many hours. A brief that only says what must pass leaves the run schedule to chance.

**How to apply:** Before delegating work with a slow suite, state in the brief: workers run only the cases they changed; collect all review findings before a full run; one runner does the full suites sequentially at the end; rerun only a failed suite. Report to the user between large parts.

## Related

- [[no-brute-force-flake-rerun-loops]]
