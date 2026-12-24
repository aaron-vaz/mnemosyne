#!/usr/bin/env bash
# SessionStart (matcher: compact): stdout lands in the model's context.
set +e

SID="$(jq -r '.session_id // empty' 2>/dev/null)"
F="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/state/compact/$SID.md"

echo "Context was just compacted."
[[ "$SID" =~ ^[A-Za-z0-9_-]+$ && -f "$F" ]] && cat "$F"
echo "First action: run /checkpoint for the active ticket (skip if none), then continue."

exit 0
