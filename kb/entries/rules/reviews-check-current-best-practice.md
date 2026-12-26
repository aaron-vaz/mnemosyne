---
name: "reviews-check-current-best-practice"
description: "Code and design reviews judge the work against current best practice for its stack (framework, language, database), checked in up-to-date official docs for the versions the project resolves, not from model memory."
type: feedback
tags: [review, research, best-practices, spring, kotlin, coroutines, sql, postgres]
status: active
---

A review checks the project against the current best practice of every technology in its stack, not only for bugs.

**Why:** Model knowledge is older than the versions in use, so a review from memory misses changed guidance and recommends dated patterns.

**How to apply:** In every review or audit brief (and in your own review), name the stack and its resolved versions from the manifest, require a check against official documentation with a source link per finding, and mark what no source confirmed.

## Related

- [[split-big-reviews-and-audits-across-agents-by-area]]
- [[never-assume-library-versions]]
