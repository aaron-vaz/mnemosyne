---
name: "pin dependency versions"
description: "Pin every dependency to an exact version in the manifest so that a build today and a build next month use the same code"
type: feedback
tags: [dependencies, builds]
status: active
---

Pin every dependency to an exact version in the manifest. Do not use caret or tilde ranges.

**Why:** A range lets a new release change the build without any commit.

**How to apply:** Write the exact version number in the manifest when you add or upgrade a dependency.
