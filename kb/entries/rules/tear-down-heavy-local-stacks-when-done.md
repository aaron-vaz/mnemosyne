---
name: "tear-down-heavy-local-stacks-when-done"
description: "When a task starts a memory-heavy local stack (database, emulators, app servers, a mobile emulator), stop all of it when the task ends, keeping data volumes: parallel jobs conflict on it or get OOM-killed."
type: feedback
tags: [testing, local-env, memory, teardown, multi-session, docker]
status: active
---

Tear down a local test stack at the end of the task that started it.

**Why:** A full local stack (database, cloud emulators, app servers, a device emulator, the build daemons) uses a lot of RAM. Left running, it makes later parallel jobs conflict on ports and data, or get killed by the OOM killer.

**How to apply:** At the end of a live test, walkthrough or merge routine, stop the app servers and the device emulator by pid or task id, then stop the containers (`docker compose stop`, never `down -v`: the volumes keep the local data) and the build daemons (`./gradlew --stop`). Do it without being asked and report that the environment is down. Stop only what the task started; when another session shares the stack, agree with it first. A repo's runbook states its exact commands.

## Related

- [[coordinate-shared-local-stack-with-other-sessions]]
- [[gradle-daemons-fill-ram-with-parallel-agent-builds]]
- [[follow-documented-flow-dont-ask]]
