---
name: "prove-each-change-with-the-smallest-check"
description: "Prove each change with the smallest check that covers it (one test, a class, a module suite, a link check). Run the full build once, at the end, before the last push. Never once per commit or per fix round; put this in every delegation brief."
type: feedback
tags: [testing, verification, gradle, build, delegation, cost, standing-rule]
critical: true
status: active
---

Run the smallest thing that proves the change. A full build belongs at the end of the work, one time.

**Why:** Aaron, 2026-12-29: a full build after every small change slows development. It happened because a rule said the full build passes before a commit, and the push gate needs a recorded build for each pushed commit, so every docs-only push started one.

**How to apply:**
- While you work: run the unit test, test class, module suite, linter or link check that covers the change. Documents need no Gradle run.
- Commit locally as often as you like. Do not push between fix rounds: each push of a Gradle repo needs `gradle-verify.sh`.
- When the work and its reviews are done: run `gradle-verify.sh` once, then push.
- Say this in every delegation brief: workers run scoped checks only, and one agent runs the full build at the end.

Related: [[batch-slow-test-suites]], [[gradle-keep-incremental-builds]]
