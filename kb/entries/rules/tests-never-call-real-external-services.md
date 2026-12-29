---
name: "tests-never-call-real-external-services"
description: "Automated tests must never call a real external or cloud service, even with dummy credentials that are rejected. Fake the client in every full-context test harness."
type: feedback
tags: [testing, cloud, safety, standing-rule]
status: active
---

A test run must send no request to a real external service.

**Why:** A full application context builds real SDK clients, and a scheduled sweep can use one at startup. Dummy credentials only get the request rejected; it still leaves the machine. An emulator setting does not cover a service the emulator lacks.

**How to apply:** In a harness that boots the whole application, replace each external client with a fake, including clients used only by background jobs. Check the test logs for provider errors and real host names.

## Related

- [[network-scripts-need-offline-guards-in-tests]]
