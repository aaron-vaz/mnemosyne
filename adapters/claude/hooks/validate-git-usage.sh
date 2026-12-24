#!/bin/bash
set +e

# Tool input arrives as JSON on stdin. CLAUDE_BASH_COMMAND is a stale contract
# from an older Claude Code version and is no longer set — verified 2026-08-22 by
# dumping the live hook environment: only CLAUDE_PROJECT_DIR, CLAUDE_PID,
# CLAUDE_CODE_SESSION_ID, CLAUDE_EFFORT and friends exist. Kept as a fallback in
# case that ever changes back. See tests/hook-stdin-contract-mechanical.sh.
CMD="$(jq -r '.tool_input.command // empty' 2>/dev/null)"
CMD="${CMD:-${CLAUDE_BASH_COMMAND:-}}"

# Check for cd && git pattern
if echo "$CMD" | grep -qE 'cd [^;]+(;|&&)[^;]*git'; then
  MSG="⚠️  Git Usage Pattern Detected

Found: cd <path> && git <command>
Better: git -C <path> <command>

Benefits: No shell state changes, more composable, cleaner for sequential operations
Reference: ~/.claude/rules/git.md (auto-loaded)"
  jq -n --arg msg "$MSG" '{hookSpecificOutput: {hookEventName: "PreToolUse", additionalContext: $msg}}'
fi

exit 0
