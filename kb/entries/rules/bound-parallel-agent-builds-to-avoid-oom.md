---
name: "bound-parallel-agent-builds-to-avoid-oom"
description: "This machine can OOM-kill agent sessions: run one Gradle build at a time, at most 2 reviewer agents at once, and check that no other session is building before you start a build."
type: feedback
tags: [gradle, build, oom, memory, subagents, multi-session, linux]
status: active
---

Run one Gradle build at a time across all sessions on the machine, and at most 2 reviewer agents at once. Before a build, check that no other session builds (`pgrep -af 'gradlew|GradleWrapperMain'`).

**Why:** Parallel agent builds filled 32 GB and systemd-oomd killed a whole tmux pane with its session. Gradle settings cap one build; they do not cap the number of builds.

**How to apply:** Edits can run in parallel; put verification in one serial queue. State the limit in every subagent brief that can start a build. If another session builds, wait; do not stop its processes.

## Related

- [[gradle-daemons-fill-ram-with-parallel-agent-builds]]
- [[tear-down-heavy-local-stacks-when-done]]
