#!/bin/bash
set +e

# Tool input arrives as JSON on stdin — see validate-git-usage.sh for the
# contract note. CLAUDE_BASH_COMMAND kept only as a fallback.
CMD="$(jq -r '.tool_input.command // empty' 2>/dev/null)"
CMD="${CMD:-${CLAUDE_BASH_COMMAND:-}}"

# Check for test commands
if echo "$CMD" | grep -qE '(mvn|./gradlew).*test'; then
  MSG="⚠️  Test Execution Checklist

Before running tests, verify:
  ✓ Running from correct module scope (not root if multi-module)
  ✓ Using exact enum casing from production code
  ✓ Field types match (string vs int for IDs)
  ✓ Loading expected data from JSON fixtures (not calculating)

Reference: ~/.claude/rules/testing.md (auto-loaded)"
  jq -n --arg msg "$MSG" '{hookSpecificOutput: {hookEventName: "PreToolUse", additionalContext: $msg}}'
fi

exit 0
