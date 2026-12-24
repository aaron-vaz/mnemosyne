#!/usr/bin/env bash
# Mechanical test for what the PreToolUse commit hooks and notify.sh emit.
set -uo pipefail
unset MNEMOSYNE_HOME MNEMOSYNE_COMMIT_REVIEW_TEXT NOTIFY_SKIP CLAUDE_BASH_COMMAND
PASS=0; FAIL=0
ok()  { echo "PASS: $1"; PASS=$((PASS+1)); }
bad() { echo "FAIL: $1"; FAIL=$((FAIL+1)); }

HOOKS_DIR="${CLAUDE_HOOKS_DIR:-$HOME/.claude/hooks}"
NOTIFY="${CLAUDE_SCRIPTS_DIR:-$HOME/.claude/scripts}/notify.sh"

TMPROOT=$(mktemp -d)
cleanup() { rm -rf "$TMPROOT"; }
trap cleanup EXIT
export HOME="$TMPROOT/home" XDG_CONFIG_HOME="$TMPROOT/home/.config"
mkdir -p "$XDG_CONFIG_HOME"

PAYLOAD='{"tool_input":{"command":"git commit -m x"}}'

# run_hook <repo> <hook>; sets OUT and RC
run_hook() {
  OUT=$(cd "$1" && printf '%s' "$PAYLOAD" | bash "$HOOKS_DIR/$2" 2>/dev/null)
  RC=$?
}
is_context() { printf '%s' "$OUT" | jq -e '.hookSpecificOutput.hookEventName == "PreToolUse" and (.hookSpecificOutput.additionalContext | type == "string")' >/dev/null 2>&1; }
# Sets CTX, keeping trailing newlines.
read_context() {
  CTX=$(printf '%s' "$OUT" | jq -j '.hookSpecificOutput.additionalContext' 2>/dev/null; printf x)
  CTX="${CTX%x}"
}
new_repo() {
  REPO="$TMPROOT/$1"
  mkdir -p "$REPO"
  git -C "$REPO" init -q
}

HEADER='
⚠️  SUBSTANTIAL CHANGES DETECTED
────────────────────────────────
Files staged: 1
Lines changed: 200

'
DEFAULT_TEXT='💡 RECOMMENDATION: Review this change

  1. Before the commit: the review route the loaded instructions name, else /code-review
  2. After the commit, before the push: self-review skill

To skip review and commit anyway:
  - Continue with commit (review can happen later)

'

echo "=== T1: pre-commit-review.sh default text is unchanged, as additionalContext ==="
new_repo big
seq 1 200 > "$REPO/big.txt"
git -C "$REPO" add big.txt
run_hook "$REPO" pre-commit-review.sh
read_context
[[ "$RC" -eq 0 ]] && is_context && [[ "$CTX" == "$HEADER$DEFAULT_TEXT" ]] \
  && ok "T1a: exact default message" || bad "T1a: rc=$RC out: $OUT"
export MNEMOSYNE_COMMIT_REVIEW_TEXT=""
run_hook "$REPO" pre-commit-review.sh
read_context
[[ "$CTX" == "$HEADER$DEFAULT_TEXT" ]] && ok "T1b: empty env var keeps the default" || bad "T1b: $OUT"

echo "=== T2: MNEMOSYNE_COMMIT_REVIEW_TEXT replaces the recommendation ==="
CUSTOM='Run "the reviewer" on it, it'\''s $HOME `x` \n literal.
Second line: {"a":1}'
export MNEMOSYNE_COMMIT_REVIEW_TEXT="$CUSTOM"
run_hook "$REPO" pre-commit-review.sh
read_context
[[ "$RC" -eq 0 ]] && is_context && [[ "$CTX" == "$HEADER$CUSTOM" ]] \
  && ok "T2: header kept, custom text verbatim" || bad "T2: rc=$RC out: $OUT"
unset MNEMOSYNE_COMMIT_REVIEW_TEXT

echo "=== T3: block-planning-commits.sh matches anchored paths only ==="
new_repo near
mkdir -p "$REPO/myprojects" "$REPO/docs" "$REPO/x.claude"
echo x > "$REPO/myprojects/a"; echo x > "$REPO/docs/MYPLAN.md"; echo x > "$REPO/x.claude/a"; echo x > "$REPO/TODO.mdx"
git -C "$REPO" add -A
run_hook "$REPO" block-planning-commits.sh
[[ "$RC" -eq 0 && -z "$OUT" ]] && ok "T3a: near misses are silent" || bad "T3a: rc=$RC out: $OUT"
new_repo planning
mkdir -p "$REPO/sub/.planning" "$REPO/projects" "$REPO/docs" "$REPO/myprojects"
echo x > "$REPO/sub/.planning/a"; echo x > "$REPO/projects/b"; echo x > "$REPO/docs/PLAN.md"
echo x > "$REPO/TODO.md"; echo x > "$REPO/myprojects/c"
git -C "$REPO" add -A
run_hook "$REPO" block-planning-commits.sh
read_context
LISTED=$(printf '%s\n' "$CTX" | grep '^  - ' | LC_ALL=C sort | tr -d ' ' | tr '\n' ' ')
[[ "$RC" -eq 0 ]] && is_context && [[ "$LISTED" == "-TODO.md -docs/PLAN.md -projects/b -sub/.planning/a " ]] \
  && ok "T3b: lists exactly the planning files" || bad "T3b: rc=$RC listed: $LISTED out: $OUT"

echo "=== T4: deslop-staged-comments.sh reports as additionalContext ==="
new_repo slop
printf '# This is really a filler comment\n# quote "q" here is simply noise\n' > "$REPO/a.sh"
git -C "$REPO" add a.sh
run_hook "$REPO" deslop-staged-comments.sh
read_context
[[ "$RC" -eq 0 ]] && is_context && [[ "$CTX" == *"DESLOP — staged comment lines"* && "$CTX" == *'quote "q" here'* && "$CTX" == *"read the comments you added."* ]] \
  && ok "T4a: findings in additionalContext" || bad "T4a: rc=$RC out: $OUT"
new_repo clean
printf '# Retries once\n' > "$REPO/a.sh"
git -C "$REPO" add a.sh
run_hook "$REPO" deslop-staged-comments.sh
[[ "$RC" -eq 0 && -z "$OUT" ]] && ok "T4b: no findings, no output" || bad "T4b: rc=$RC out: $OUT"

echo "=== T5: notify.sh falls back and never fails ==="
STUB="$TMPROOT/stub"
mkdir -p "$STUB"
# stub <name> <exit code>
stub() {
  printf '#!/bin/sh\necho %s >> "%s/calls"\nexit %s\n' "$1" "$TMPROOT" "$2" > "$STUB/$1"
  chmod +x "$STUB/$1"
}
run_notify() {
  : > "$TMPROOT/calls"
  PATH="$STUB:/usr/bin:/bin" bash "$NOTIFY" title sub 'say "hi"' >/dev/null 2>&1
  RC=$?
  CALLS=$(tr '\n' ' ' < "$TMPROOT/calls")
}
stub terminal-notifier 0; stub osascript 0
run_notify
[[ "$RC" -eq 0 && "$CALLS" == "terminal-notifier " ]] && ok "T5a: success skips osascript" || bad "T5a: rc=$RC calls=$CALLS"
stub terminal-notifier 3
run_notify
[[ "$RC" -eq 0 && "$CALLS" == "terminal-notifier osascript " ]] && ok "T5b: failure falls back" || bad "T5b: rc=$RC calls=$CALLS"
stub osascript 1
run_notify
[[ "$RC" -eq 0 && "$CALLS" == "terminal-notifier osascript " ]] && ok "T5c: both failing still exits 0" || bad "T5c: rc=$RC calls=$CALLS"

echo ""
echo "RESULT: $PASS passed, $FAIL failed"
exit $FAIL
