#!/usr/bin/env bash
# PreToolUse(Bash) gate: before any `git commit` while Claude-config changes are
# staged, run every mechanical test in ~/.claude/tests/*.sh. Blocks the commit
# (permissionDecision: deny) if any test script exits non-zero. A command that
# can stage and commit in one step (`git add x && git commit`, `commit -a`,
# `commit <path>`) has nothing staged yet, so anything but a plain index-only
# commit (optionally `&& git push`, message optionally a quoted-EOF heredoc)
# also counts unstaged and untracked config changes. Cheap no-op for
# non-commit commands and when no config file is changed.
#
# Two layout facts this has to work around:
#
# 1. ~/.claude is a directory of symlinks into the mnemosyne repo (the mnemosyne clone), not a git repo
#    of its own — so the config repo root is resolved from the hooks symlink,
#    never assumed to be $HOME/.claude.
# 2. Hooks run in the *session's* cwd, which is usually some other repo entirely
#    (verified 2026-08-22: the payload's "cwd" is the session cwd, not the cwd of
#    a `cd X && git commit ...` compound command). A bare `git diff --cached`
#    here reads the wrong index and the gate silently never fires — the same
#    class of bug as the stale env-var contract. Always `git -C "$CONFIG_ROOT"`.
set +e

CMD="$(jq -r '.tool_input.command // empty' 2>/dev/null)"
[[ -z "$CMD" ]] && exit 0
VALUE=$'("[^"$`\\\\]*"|\'[^\']*\'|[^[:space:]"\'$`;&|()<>\\\\]+)'
GLOBAL_OPTS="([[:space:]]+(-[Cc][[:space:]]+${VALUE}|-[pP]|--[a-z-]+(=[^[:space:]]+)?))*"

# Detection reads the command with quoted strings and comments blanked, so a
# pattern such as rg "(git commit|git add)" is not a commit. Where blanking could
# hide a real one (heredoc, nested shell, $(...) in quotes), the raw text counts too.
mask() {
  printf '%s' "$1" | tr '\n' '\001' \
    | sed -E $'s/\\\\\001/ /g; s/(^|[[:space:]\001;&|()])#[^\001]*|\\\\.|"([^"\\\\]|\\\\.)*"|\'[^\']*\'/\\1Q/g' \
    | tr '\001' '\n'
}
OPTS='([[:space:]]+(-[Cc][[:space:]]+[^[:space:]]+|-[pP]|--[a-z-]+(=[^[:space:]]+)?))*'
PREFIX='((env([[:space:]]+-[^[:space:]]+)*|[A-Za-z_][A-Za-z0-9_]*=[^[:space:]]*)[[:space:]]+)*'
COMMIT_RE="(^|[;&|({)\"'\`]|(^|[[:space:];&|])(then|do|else))[[:space:]]*${PREFIX}git${OPTS}[[:space:]]+commit"
RAW_NEEDED='<<|(^|[[:space:];&|(])(eval|(ba|z)?sh[[:space:]]+-[a-z]*c)[[:space:]]|\$\(|`'

# A message passed as "$(cat <<'EOF' ... EOF)" is literal text: collapse it, so
# the command is judged by what surrounds it.
collapse() {
  local cmd="$1" open=$'"$(cat <<\'EOF\'\n' close=$'\nEOF\n)"' rest body
  while [[ "$cmd" == *"$open"* ]]; do
    rest="${cmd#*"$open"}"
    [[ "$rest" == *"$close"* ]] || break
    body="${rest%%"$close"*}"
    # An earlier EOF line ends the heredoc there, and what follows it runs.
    [[ $'\n'"$body"$'\n' == *$'\nEOF\n'* ]] && break
    cmd="${cmd%%"$open"*}\"MSG\"${rest#*"$close"}"
  done
  printf '%s' "$cmd"
}
COLLAPSED="$(collapse "$CMD")"

detected() { printf '%s\n' "$1" | grep -qE "$COMMIT_RE"; }
MASKED="$(mask "$COLLAPSED")"
if ! detected "$MASKED"; then
  # A quote left over after blanking means the pairing is off.
  [[ "$MASKED" == *[\"\']* ]] || printf '%s\n' "$COLLAPSED" | grep -qE "$RAW_NEEDED" || exit 0
  detected "$COLLAPSED" || exit 0
fi

# Resolve the repo holding the Claude config, via the hooks/ symlink.
HOOKS_REAL="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
CONFIG_ROOT="$(git -C "$HOOKS_REAL" rev-parse --show-toplevel 2>/dev/null)"
[[ -z "$CONFIG_ROOT" ]] && exit 0

# Path of the config dir relative to that repo root (e.g. adapters/claude).
CONFIG_PREFIX="$(git -C "$HOOKS_REAL" rev-parse --show-prefix 2>/dev/null)"
CONFIG_PREFIX="${CONFIG_PREFIX%/}"          # strip trailing slash
CONFIG_PREFIX="${CONFIG_PREFIX%/hooks}"     # .../adapters/claude/hooks -> .../adapters/claude
[[ -z "$CONFIG_PREFIX" ]] && CONFIG_PREFIX="."

# Whitelist of commands that commit the index as it is. Matched against the whole
# command, so every other form (and every doubtful one) checks the worktree too.
COMMIT_ARG="(-(m|F)[[:space:]]*${VALUE}|--(message|file)[=[:space:]]${VALUE}|--amend|--no-edit|--no-verify|--quiet|--signoff|--verbose|-[qsv])"
PUSH="([[:blank:]]*&&[[:blank:]]*git${GLOBAL_OPTS}[[:blank:]]+push([[:blank:]]+${VALUE})*)?"
PLAIN_COMMIT="^(cd[[:space:]]+${VALUE}[[:space:]]*&&[[:space:]]*)?git${GLOBAL_OPTS}[[:space:]]+commit([[:space:]]+${COMMIT_ARG})*${PUSH}[[:space:]]*$"

config_staged() {
  git -C "$CONFIG_ROOT" diff --cached --name-only 2>/dev/null | grep -q "^${CONFIG_PREFIX}/"
}
config_dirty() {
  [[ -n "$(git -C "$CONFIG_ROOT" status --porcelain --untracked-files=normal -- "$CONFIG_PREFIX" 2>/dev/null)" ]]
}

if ! config_staged; then
  [[ "$COLLAPSED" =~ $PLAIN_COMMIT ]] && exit 0
  config_dirty || exit 0
fi

TESTS_DIR="${CLAUDE_CONFIG_TESTS_DIR:-$HOME/.claude/tests}"
[[ -d "$TESTS_DIR" ]] || exit 0

FAILURES=()
TAILS=""
OUTPUT_FILE="$(mktemp)"
for test_script in "$TESTS_DIR"/*.sh; do
  [[ -f "$test_script" ]] || continue
  if ! bash "$test_script" >"$OUTPUT_FILE" 2>&1; then
    FAILURES+=("$(basename "$test_script")")
    echo "=== FAILED: $test_script ===" >&2
    cat "$OUTPUT_FILE" >&2
    TAILS+=$'\n'"--- $(basename "$test_script")"$'\n'"$(tail -n 15 "$OUTPUT_FILE" | tail -c 1000)"
  fi
done
rm -f "$OUTPUT_FILE"

if [[ ${#FAILURES[@]} -gt 0 ]]; then
  REASON="Claude config tests failed before commit: ${FAILURES[*]}. Fix or investigate before committing.${TAILS:0:3000}"
  jq -n --arg reason "$REASON" '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny", permissionDecisionReason: $reason}}'
  exit 0
fi

exit 0
