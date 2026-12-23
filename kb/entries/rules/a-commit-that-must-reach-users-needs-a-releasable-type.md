---
name: a-commit-that-must-reach-users-needs-a-releasable-type
description: Release-please opens a release PR only for feat, fix (or a breaking mark). A merged change that must reach testers, such as removing a client gate, needs one of these types, or no release PR opens and no build starts.
type: feedback
tags: [release-please, conventional-commits, releases, mobile, process, standing-rule]
status: active
---

A change that testers or users must receive in a build gets a releasable commit type (`feat`, `fix`, or `!` / `BREAKING CHANGE`). Types such as `refactor`, `docs`, `chore` and `test` open no release PR under the default release-please config.

**Why:** A client gate removal was merged as `refactor`, so no release PR opened and the clients kept the old build while the server removed the data the old build depended on. Nothing failed; the release simply never happened. The gap showed only when the user asked why no release existed.

**How to apply:**
- Before merging a client change that the server side will later depend on, ask: does a release PR open for this type? If not, use `fix` (or `feat`) in the squash subject, or push an empty `fix` commit after the merge.
- Do the irreversible server step (dropping a row, an endpoint, a flag) only after the client release carrying the change is built and installed. Read the release PR and the build, not the merge.
- A release workflow that starts on a tag depends on the build service seeing that tag. If no build starts, check the service's repository link before re-pushing tags: re-creating a tag turns its GitHub release into a draft, and deleting a tag so release-please re-runs can make it rebuild a release from old commits and repeat changelog entries.
- Related: when the changelog repeats entries, dedupe by commit hash in a `docs` commit (no release).

## Related

- [[removing-a-flag-gate-covers-every-reader]]
