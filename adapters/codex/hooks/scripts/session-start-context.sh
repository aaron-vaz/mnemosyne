#!/usr/bin/env bash
# SessionStart: the passive-context part of adapters/claude/startup/session-start.md, which Codex
# has no other way to load.
set -uo pipefail

ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd -P)"
cat <<MSG
## Session startup context (hold it, no reply needed)
- Hold the KB one-liners printed by the other SessionStart hooks. Load one with \`$ROOT/kb/search-kb.sh <slug> --full\` only when a task touches its topic. Never ask which to load.
- An "In-flight plan entries" block means work is already underway, not new tasks. If a line says HEAD is on a plan's branch, mention it in your first reply.
- If the first message concerns that ticket, use the \`pickup\` skill with the plan entry's slug (or \`$ROOT/kb/search-kb.sh --resume <ticket>\`) before you touch code, and check the resume point against live git and gh.
- Otherwise hold those lines without narrating them. No block means no in-flight work: do not search for it before the user states a task.
MSG
exit 0
