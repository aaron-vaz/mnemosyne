---
name: "clear build cache after toolchain upgrade"
description: "Clear the build cache after a toolchain upgrade"
type: feedback
tags: [build, tooling]
status: active
---

After you upgrade the compiler or the build tool, clear the build cache before the first build.

**Why:** Stale cache entries hide errors that the new compiler would report.

**How to apply:** Run the clean task, then build.
