#!/usr/bin/env bash
# Mechanical tests for kb-description-limit.sh (PostToolUse). Fully isolated: KB_ROOT
# is a temp KB holding copies of the parser and the audit, so the real KB is never read.
set -uo pipefail
unset MNEMOSYNE_HOME KB_ROOT KB_PRIVATE_DIR KB_HOOK_PYTHON
PASS=0; FAIL=0
ok()  { echo "PASS: $1"; PASS=$((PASS+1)); }
bad() { echo "FAIL: $1"; FAIL=$((FAIL+1)); }

SELF_DIR="$(cd -P "$(dirname "$0")" && pwd)"
HOOKS_DIR="${CLAUDE_HOOKS_DIR:-$SELF_DIR/../hooks}"
HOOK="$(cd "$HOOKS_DIR" && pwd)/kb-description-limit.sh"
SOURCE_KB="$SELF_DIR/../../../kb"

TMPROOT="$(cd "$(mktemp -d)" && pwd -P)"
cleanup() { rm -rf "$TMPROOT"; }
trap cleanup EXIT

KB="$TMPROOT/clone/kb"
mkdir -p "$KB/entries/rules" "$KB/entries/projects/demo" "$KB/entries/archive/rules" "$TMPROOT/private-repo/rules" "$TMPROOT/other"
cp "$SOURCE_KB/kbentry.py" "$SOURCE_KB/paths.py" "$SOURCE_KB/audit-kb.sh" "$KB/"
ln -s "$TMPROOT/private-repo" "$KB/private"
ln -s "$TMPROOT/clone" "$TMPROOT/home-link"
export KB_ROOT="$KB"

chars() { local out; printf -v out '%*s' "$1" ''; printf '%s' "${out// /$2}"; }
entry() {  # path description-line
  printf -- '---\nname: x\n%s\ntype: feedback\n---\nbody\n' "$2" > "$1"
}
payload() {  # tool file
  jq -n --arg t "$1" --arg f "$2" '{hook_event_name:"PostToolUse",tool_name:$t,tool_input:{file_path:$f}}'
}
expect() {  # label rc file [tool]
  local out err rc
  err="$TMPROOT/err"
  out=$(payload "${4:-Write}" "$3" | bash "$HOOK" 2>"$err"); rc=$?
  if [[ $rc -eq $2 && -z "$out" ]] && { [[ $2 -eq 2 ]] || [[ ! -s "$err" ]]; }; then
    ok "$1"
  else
    bad "$1: rc=$rc out=$out err=$(cat "$err")"
  fi
}

LONG=$(chars 301 a)
RULE="$KB/entries/rules/x.md"

echo "=== Limit ==="
entry "$RULE" "description: $LONG"
expect "301 characters block" 2 "$RULE"
[[ "$(cat "$TMPROOT/err")" == "$RULE: description is 301 characters, the limit is 300. Shorten the description now." ]] \
  && ok "message names file, length and limit" || bad "message: $(cat "$TMPROOT/err")"
expect "Edit blocks too" 2 "$RULE" Edit
expect "another tool passes" 0 "$RULE" Read
entry "$RULE" "description: $(chars 300 a)"
expect "300 characters pass" 0 "$RULE"
entry "$RULE" "description: $(chars 300 —)"
expect "300 multibyte characters pass" 0 "$RULE"
for q in '"' "'"; do
  entry "$RULE" "description: $q$(chars 300 a)$q"
  expect "300 characters quoted with $q pass" 0 "$RULE"
  entry "$RULE" "description: $q$LONG$q"
  expect "301 characters quoted with $q block" 2 "$RULE"
done

echo "=== Scope ==="
for f in "$KB/entries/x.md" "$KB/entries/projects/demo/x.md" "$KB/private/rules/x.md" \
         "$TMPROOT/private-repo/rules/x.md" "$TMPROOT/home-link/kb/entries/rules/x.md"; do
  entry "$f" "description: $LONG"
  expect "blocks ${f#"$TMPROOT"/}" 2 "$f"
done
for f in "$TMPROOT/other/x.md" "$KB/x.md" "$KB/entries/archive/rules/x.md" "$KB/entries/AGENTS.md" \
         "$KB/entries/README.md" "$KB/entries/TEMPLATE-feedback.md" "$KB/entries/rules/x.txt"; do
  entry "$f" "description: $LONG"
  expect "passes ${f#"$TMPROOT"/}" 0 "$f"
done

echo "=== Root resolution ==="
# The paths a live session takes: no KB_ROOT.
unset KB_ROOT
: > "$KB/search-kb.sh"
entry "$RULE" "description: $LONG"
MNEMOSYNE_HOME="$TMPROOT/home-link" expect "root from MNEMOSYNE_HOME" 2 "$RULE"
mkdir -p "$TMPROOT/clone/adapters/claude/hooks"
cp "$HOOK" "$TMPROOT/clone/adapters/claude/hooks/"
INSTALLED="$HOOK"
HOOK="$TMPROOT/clone/adapters/claude/hooks/kb-description-limit.sh"
expect "root from the hook's own clone" 2 "$RULE"
HOOK="$INSTALLED"
export KB_ROOT="$KB"

echo "=== Fail open ==="
entry "$RULE" "description: $LONG"
KB_HOOK_PYTHON=false expect "broken Python" 0 "$RULE"
KB_ROOT="$TMPROOT/other" expect "no parser or audit" 0 "$RULE"
expect "missing file" 0 "$KB/entries/rules/gone.md"
printf 'no frontmatter\n' > "$RULE"
expect "unparsable entry" 0 "$RULE"
for input in 'not json' '' '{}'; do
  out=$(printf '%s' "$input" | bash "$HOOK" 2>&1); rc=$?
  [[ $rc -eq 0 && -z "$out" ]] && ok "stdin '$input'" || bad "stdin '$input': rc=$rc out=$out"
done

echo
echo "Passed: $PASS  Failed: $FAIL"
[[ $FAIL -eq 0 ]]
