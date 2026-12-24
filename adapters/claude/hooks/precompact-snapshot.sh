#!/usr/bin/env bash
# PreCompact: record live state to a per-session file for postcompact-reinject.sh.
# Never blocks: a block skips auto-compact, or fails the request at the context limit.
set +e
exec >/dev/null 2>&1

# Root: MNEMOSYNE_HOME when it names a clone, else the clone this script lives in.
MNEMOSYNE_ROOT="${MNEMOSYNE_HOME:-}"
[[ -f "$MNEMOSYNE_ROOT/kb/search-kb.sh" ]] || MNEMOSYNE_ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"

IN="$(cat)"
SID="$(printf '%s' "$IN" | jq -r '.session_id // empty')"
TRIGGER="$(printf '%s' "$IN" | jq -r '.trigger // "unknown"')"
CWD="$(printf '%s' "$IN" | jq -r '.cwd // empty')"
[[ "$SID" =~ ^[A-Za-z0-9_-]+$ ]] || exit 0
[[ -z "$CWD" ]] || cd "$CWD" || exit 0
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR

# The snapshot can hold private KB text.
umask 077
DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/state/compact"
mkdir -p "$DIR" || exit 0
find "$DIR" -name '*.md' -mtime +7 -exec rm -f {} +

BRANCH="$(git branch --show-current)"
# Whole alphanumeric runs only, so "abc-1" is never read out of "abc-12"; names like "utf-8" are not tickets.
TICKET="$(printf '%s' "$BRANCH" | tr 'A-Z' 'a-z' | grep -oE '[a-z0-9]+-[a-z0-9]+|[a-z0-9]+' |
  grep -E '^[a-z]+-[0-9]+$' | grep -vE '^(utf|sha|iso|rfc|md|base|http|tls|es|ecma|java|jdk|node|py|python|v)-' | head -1)"

# The first entry whose slug or block holds the exact ticket id, with its private banner: --resume matches substrings.
first_resume_block() {
  KB_EVENT_ACTOR=hook "$MNEMOSYNE_ROOT/kb/search-kb.sh" --resume "$TICKET" 2>/dev/null | KB_TICKET="$TICKET" awk '
    function flush(    line, n, i) {
      if (!done && block != "" && tolower(block) ~ ("(^|[^a-z0-9])" ENVIRON["KB_TICKET"] "([^a-z0-9]|$)")) {
        printf "%s", banner_of_block
        n = split(block, line, "\n")
        for (i = 1; i < n && i <= 25; i++) print line[i]
        done = 1
      }
      block = ""
    }
    /^<!-- PRIVATE KB ENTRY/ { banner = $0; next }
    /^=== / { flush(); banner_of_block = banner == "" ? "" : banner "\n"; banner = "" }
    block != "" || /^=== / { block = block $0 "\n" }
    END { flush() }'
}

{
  echo "## Pre-compaction snapshot ($TRIGGER, $(date '+%Y-%m-%d %H:%M'))"
  echo "cwd: $(pwd)"
  if [[ -n "$BRANCH" ]]; then
    echo "worktree: $(git rev-parse --show-toplevel)"
    echo "branch: $BRANCH"
    echo "head: $(git rev-parse --short HEAD)"
    echo "status:"
    git status --short | head -30 | sed 's/^/  /'
    echo "recent commits:"
    git log --oneline -5 | sed 's/^/  /'
  fi
  if [[ -n "$TICKET" ]]; then
    echo "ticket: $TICKET"
    first_resume_block
  fi
} >"$DIR/$SID.md"

exit 0
