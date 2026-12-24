#!/usr/bin/env bash
# Mechanical test for run-claude-config-tests.sh: a command that stages and commits in one step
# (git add && git commit, commit -a, commit <paths>) has nothing staged when the gate runs.
# Isolated: a copy of the hook in a temp repo, and CLAUDE_CONFIG_TESTS_DIR points at a stub,
# so the real suite never runs from here.
set -uo pipefail
PASS=0; FAIL=0
ok()  { echo "PASS: $1"; PASS=$((PASS+1)); }
bad() { echo "FAIL: $1"; FAIL=$((FAIL+1)); }

SELF_DIR="$(cd -P "$(dirname "$0")" && pwd)"
HOOKS_DIR="${CLAUDE_HOOKS_DIR:-$SELF_DIR/../hooks}"

TMPROOT=$(mktemp -d)
cleanup() { rm -rf "$TMPROOT"; }
trap cleanup EXIT

REPO="$TMPROOT/config"
CONFIG="$REPO/adapters/claude"
mkdir -p "$CONFIG/hooks" "$TMPROOT/tests" "$TMPROOT/unrelated"
cp "$HOOKS_DIR/run-claude-config-tests.sh" "$CONFIG/hooks/"
echo base > "$CONFIG/tracked.md"
echo base > "$REPO/other.md"
git -C "$REPO" init -q
git -C "$REPO" add -A
git -C "$REPO" -c user.name=t -c user.email=t@example.com -c commit.gpgsign=false commit -qm base
git -C "$TMPROOT/unrelated" init -q
cd "$TMPROOT/unrelated" || exit 1

printf '#!/usr/bin/env bash\nexit 1\n' > "$TMPROOT/tests/always-fails.sh"

denies() {
  jq -n --arg c "$1" '{tool_input: {command: $c}}' \
    | CLAUDE_CONFIG_TESTS_DIR="$TMPROOT/tests" bash "$CONFIG/hooks/run-claude-config-tests.sh" 2>/dev/null \
    | jq -e '.hookSpecificOutput.permissionDecision == "deny"' >/dev/null 2>&1
}
fires()  { if denies "$1"; then ok "$2 fires: $1"; else bad "$2 did not fire: $1"; fi; }
silent() { if denies "$1"; then bad "$2 fired: $1"; else ok "$2 silent: $1"; fi; }

ONE_STEP=(
  'git add x && git commit -m y'
  'git commit -a'
  'git commit -am y'
  'git commit --all -m y'
  'git commit adapters/claude/tracked.md -m y'
  'git commit -m y adapters/claude/tracked.md'
  'git commit -m y -- adapters/claude/tracked.md'
  'git rm x && git commit -m y'
  'git mv x z && git commit -m y'
  'git -C /some/repo add x ; git -C /some/repo commit -m y'
  'git -C "/some/re po" commit -am y'
  'git -C "$REPO" commit -am y'
  'git -C $REPO commit -am y'
  'git -c core.editor=true commit -am y'
  'cd /some/repo && git commit -am y'
  '(git add x; git commit -m y)'
  'GIT_EDITOR=true git commit -am y'
  $'git add x\ngit commit -m y'
  $'git add x\ngit commit -m "$(cat <<\'EOF\'\nfix: words git add\nEOF\n)"'
  'git commit -m x&&git add y&&git commit -m z'
)

HD=$'git commit -m "$(cat <<\'EOF\'\nfix: it\'s "quoted"; git add x\n\n(body)\nEOF\n)"'
MORE_FIRES=(
  '{ git commit -am y; }'
  'if true; then git commit -am y; fi'
  'for f in x; do git commit -am y; done'
  'if false; then :; else git commit -am y; fi'
  'git add x & git commit -m y'
  'echo m | git commit -aF -'
  'GIT_AUTHOR_NAME="A B" git commit -am y'
  'env X=1 git commit -m y'
  'git -P commit -am y'
  'bash -c "git add x && git commit -m y"'
  $'cat > f <<\'EOF\'\ndon\'t\nEOF\ngit commit -am \'x\''
  $'# don\'t\ngit commit -am \'x\''
  "$HD"' && git add x && git commit -m z'
  "$HD"$' && git push\ngit commit -am y'
  $'git commit -m "$(cat <<EOF\n$(git add x)\nEOF\n)"'
  $'git commit -m "$(cat <<\'EOF\'\nx\nEOF\ngit add x\n)"'
  'git commit -m "$(git add x)"'
  $'echo hi\n# don\'t\ngit commit -am \'x\''
  'bash -c "git commit -am y"'
  'eval "git commit -am y"'
  'echo " # x"; git commit -am y'
  $'git add x && \\\n  git commit -m y'
)
MORE_SILENT=(
  'rg "(git commit|git add)" docs'
  "grep -E '(git commit)' docs"
  $'echo "a\ngit commit -am y\n"'
  "$HD"
  "$HD"' && git push'
  "$HD"' && git push -u origin main'
  'git commit -m y && git push'
)

echo "=== T1: clean config dir ==="
for cmd in "${ONE_STEP[@]}"; do silent "$cmd" "T1"; done
echo dirty > "$REPO/other.md"
echo new > "$REPO/new.md"
silent 'git add -A && git commit -m y' "T1 (only non-config files changed)"

echo "=== T2: unstaged config change ==="
echo dirty > "$CONFIG/tracked.md"
for cmd in "${ONE_STEP[@]}"; do fires "$cmd" "T2"; done
for cmd in 'git commit -m y' "git commit -m 'a b; git add'" 'git commit -q --amend --no-edit' \
           'cd /some/repo && git commit -m "a b"' 'git -C /some/repo commit -F /tmp/msg' \
           'git status' 'git add x' 'git log --grep commit'; do
  silent "$cmd" "T2"
done
for cmd in "${MORE_FIRES[@]}"; do fires "$cmd" "T2"; done
for cmd in "${MORE_SILENT[@]}"; do silent "$cmd" "T2"; done

echo "=== T3: untracked and deleted config files ==="
git -C "$REPO" checkout -q -- adapters/claude/tracked.md
echo new > "$CONFIG/untracked.md"
fires 'git add -A && git commit -m y' "T3 (untracked)"
rm "$CONFIG/untracked.md" "$CONFIG/tracked.md"
fires 'git commit -am y' "T3 (deleted)"

echo "=== T4: staged config change, plain commit ==="
git -C "$REPO" add -A adapters/claude
fires 'git commit -m y' "T4"
fires 'git -C "$REPO" commit -m y' "T4"
fires "$HD" "T4"
silent 'rg "(git commit|git add)" docs' "T4"
printf '#!/usr/bin/env bash\nexit 0\n' > "$TMPROOT/tests/always-fails.sh"
silent 'git commit -m y' "T4 (passing tests)"

echo "=== T5: the deny reason carries a bounded tail of the failing output ==="
printf '#!/usr/bin/env bash\nseq 1 5000\necho MARKER_WHY\nexit 1\n' > "$TMPROOT/tests/always-fails.sh"
REASON=$(jq -n '{tool_input: {command: "git commit -m y"}}' \
  | CLAUDE_CONFIG_TESTS_DIR="$TMPROOT/tests" bash "$CONFIG/hooks/run-claude-config-tests.sh" 2>/dev/null \
  | jq -r '.hookSpecificOutput.permissionDecisionReason')
if [[ "$REASON" == *MARKER_WHY* && "$REASON" == *always-fails.sh* && ${#REASON} -lt 4000 ]]; then
  ok "T5: reason has the output tail"
else
  bad "T5: reason (${#REASON} chars): ${REASON:0:300}"
fi

echo ""
echo "PASS=$PASS FAIL=$FAIL"
[[ "$FAIL" -eq 0 ]]
