---
name: "keep the lock file committed"
description: "Commit the lock file and read its diff in the pull request, so that every dependency version in a build is the pinned one"
type: feedback
tags: [dependencies, review]
status: active
---

Commit the lock file with the manifest, and read the lock file diff before you approve a pull request.

**Why:** The lock file diff shows which packages changed, including packages that nobody meant to upgrade. The pinned exact versions only help when the lock file agrees with them.

**How to apply:** In a review, open the lock file diff and check that each changed package belongs to the intended upgrade.
