---
name: "bound-parallel-agent-builds-to-avoid-oom"
description: "This machine can OOM-kill agent sessions: run one Gradle build at a time, at most 2 reviewer agents at once, and check that no other session is building before you start a build."
type: feedback
tags: [gradle, build, oom, memory, subagents, multi-session, linux]
status: active
critical: true
---

Run one Gradle build at a time across all sessions on the machine, and at most 2 reviewer agents at once. Before a build, check that no other session builds (`pgrep -af 'gradlew|GradleWrapperMain'`).

**Why:** Parallel agent builds filled 32 GB and systemd-oomd killed a whole tmux pane with its session. Gradle settings cap one build; they do not cap the number of builds.

**How to apply:** Edits can run in parallel; put verification in one serial queue. State the limit in every subagent brief that can start a build. If another session builds, wait; do not stop its processes.

## Hook-started builds

A post-edit hook that runs tests is a build too. `run-tests.sh` used to start `./gradlew <module>:test` in the background for every source edit, without a lock. Parallel edit subagents stacked these runs on 2026-12-28: about 160 JVMs, a global OOM kill, and the whole tmux pane lost four minutes after the dispatch. A "one build at a time" line in a brief did not stop it.

The hook now runs nothing in a Gradle repo. Verify a change with `adapters/claude/scripts/gradle-verify.sh`: it runs `./gradlew build` behind a machine-wide lock and records the result, which the push gate (`gradle-push-gate.sh`) requires. A direct `./gradlew` run takes no lock, so the rule above still applies to it.

After an OOM, read `journalctl -k` for the process table before you start a build again.

## Related

- [[gradle-daemons-fill-ram-with-parallel-agent-builds]]
- [[tear-down-heavy-local-stacks-when-done]]
