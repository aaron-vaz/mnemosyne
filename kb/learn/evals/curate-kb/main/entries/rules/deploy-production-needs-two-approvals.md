---
name: "deploy production needs two approvals"
description: "A production deploy needs two approvals in the change ticket before the release script runs"
type: feedback
tags: [deploy, production]
status: active
---

Get two approvals in the change ticket before you run the release script against production.

**Why:** One person can miss a risky change, and a production deploy is hard to undo.

**How to apply:** Link the change ticket in the deploy request. Wait until two different people approved it. The author does not count as an approver.
