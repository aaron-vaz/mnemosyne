---
name: "deploy staging with the release script"
description: "Deploy to staging only with the release script, never by copying files by hand"
type: feedback
tags: [deploy, staging]
status: active
---

Deploy to staging only with the release script.

**Why:** A hand copy skips the migration step and the staging environment drifts from production.

**How to apply:** Run the release script with the staging target and read its summary. Never copy files by hand.
