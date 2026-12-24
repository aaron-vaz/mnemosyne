#!/usr/bin/env bash
# SessionStart: list in-flight plan entries for this repo, which keyword listings hide by default.
# Matches by repo, not branch: a session often starts in the main checkout while the work is in a worktree.
set -uo pipefail

# Root: MNEMOSYNE_HOME when it names a clone, else the clone this script lives in.
MNEMOSYNE_ROOT="${MNEMOSYNE_HOME:-}"
[[ -f "$MNEMOSYNE_ROOT/kb/search-kb.sh" ]] || MNEMOSYNE_ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
PRIVATE_DIR="${KB_PRIVATE_DIR:-$MNEMOSYNE_ROOT/kb/private}"
PUBLIC_DIR="$MNEMOSYNE_ROOT/kb/entries"
MAX_LINES=3

INPUT=""
[[ -t 0 ]] || INPUT="$(cat 2>/dev/null)"
CWD="$(printf '%s' "$INPUT" | jq -r '.cwd // empty' 2>/dev/null)"
[[ -n "$CWD" && -d "$CWD" ]] || CWD="$PWD"

# An inherited GIT_DIR would override -C.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR
COMMON="$(git -C "$CWD" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"
[[ "$COMMON" == /* && "$COMMON" != *$'\n'* ]] || exit 0
REPO="${COMMON##*/}"
if [[ "$REPO" == ".git" ]]; then
  REPO="${COMMON%/.git}"
  REPO="${REPO##*/}"
else
  REPO="${REPO%.git}"
fi
[[ -n "$REPO" ]] || exit 0

CURRENT="$(git -C "$CWD" branch --show-current 2>/dev/null)"
WORKTREES="$(git -C "$CWD" worktree list --porcelain 2>/dev/null |
  awk '/^worktree /{path = substr($0, 10)} /^branch /{print substr($0, 19) "\t" path}')"

# Entry files of both stores, newest first: entry names start with their date.
candidates() {
  local dir f
  for dir in "$PUBLIC_DIR" "$PRIVATE_DIR"; do
    for f in "$dir"/*.md "$dir"/rules/*.md "$dir"/projects/*/*.md; do
      [[ -f "$f" && -r "$f" ]] || continue
      case "${f##*/}" in AGENTS.md|README.md) continue ;; esac
      printf '%s\t%s\n' "${f##*/}" "$f"
    done
  done | LC_ALL=C sort -r | cut -f2-
}

FILES=()
while IFS= read -r f; do
  [[ -z "$f" ]] || FILES+=("$f")
done <<<"$(candidates)"
[[ ${#FILES[@]} -gt 0 ]] || exit 0

# One awk for all files: a process per entry is too slow for a session start.
OUT="$(KB_REPO="$REPO" KB_CURRENT="$CURRENT" KB_WORKTREES="$WORKTREES" KB_PRIV="$PRIVATE_DIR/" awk -v max="$MAX_LINES" '
  function scalar(line) {
    sub(/^[^:]*:[ \t]*/, "", line); sub(/[ \t\r]+$/, "", line)
    gsub(/^["\047]|["\047]$/, "", line)
    return line
  }
  function has_word(text, word,    at, before, after) {
    while ((at = index(text, word)) > 0) {
      before = at == 1 ? "" : substr(text, at - 1, 1)
      after = substr(text, at + length(word), 1)
      if (before !~ /[A-Za-z0-9_]/ && after !~ /[A-Za-z0-9_]/) return 1
      text = substr(text, at + 1)
    }
    return 0
  }
  function fenced(line,    n) {
    sub(/^ ? ? ?/, "", line)
    if (match(line, /^(```+|~~~+)/)) {
      n = RLENGTH
      if (fc == "") { fc = substr(line, 1, 1); fl = n; return 1 }
      if (substr(line, 1, 1) == fc && n >= fl && substr(line, n + 1) ~ /^[ \t\r]*$/) { fc = ""; return 1 }
    }
    return fc != ""
  }
  # Where the block\047s "branch:" line is checked out: this worktree wins over another.
  function location(    name, n, i, other) {
    n = split(branches, name, /[ \t,()`]+/)
    for (i = 1; i <= n; i++) {
      if (name[i] == "") continue
      if (name[i] == ENVIRON["KB_CURRENT"]) return " — HEAD is on `" name[i] "`"
      if (other == "" && name[i] in tree) other = " — `" name[i] "` is checked out in worktree " tree[name[i]]
    }
    return other
  }
  function finish(    repo, slug, mark) {
    repo = ENVIRON["KB_REPO"]
    if (shown < max && type == "plan" && status == "active" && block != "" && phase != "done" &&
        (project == repo || has_word(tags, repo) || has_word(block, repo))) {
      slug = path; sub(/^.*\//, "", slug); sub(/\.md$/, "", slug)
      mark = index(path, ENVIRON["KB_PRIV"]) == 1 ? " (private)" : ""
      print "- `" slug "`" mark " — phase: " (phase == "" ? "unset" : phase) location()
      if (blocked != "") print "  blocked-on: " blocked
      if (step != "") print "  next: " step
      shown++
    }
    type = status = project = tags = block = phase = blocked = step = branches = fc = ""
    fm = printing = want_next = 0
  }
  BEGIN {
    n = split(ENVIRON["KB_WORKTREES"], line, "\n")
    for (i = 1; i <= n; i++) if (split(line[i], part, "\t") == 2) tree[part[1]] = part[2]
  }
  FNR == 1 { finish(); path = FILENAME; if (shown >= max) exit }
  fm < 2 && /^---[ \t\r]*$/ { fm++; next }
  fm == 1 {
    if (/^type:/) type = scalar($0)
    if (/^status:/) status = scalar($0)
    if (/^project:/) project = scalar($0)
    if (/^tags:/) tags = scalar($0)
    next
  }
  fm < 2 { next }
  type != "plan" || status != "active" { nextfile }
  {
    inside = fenced($0)
    if (!inside && /^## /) {
      if (printing) nextfile
      printing = ($0 ~ /^## Resume point/)
      next
    }
    if (!printing || $0 !~ /[^ \t\r]/) next
    sub(/\r$/, "")
    block = block $0 "\n"
    if (phase == "" && /^phase:/) phase = $2
    if (blocked == "" && /^blocked-on:/) blocked = scalar($0)
    if (branches == "" && /^branch:/) branches = scalar($0)
    if (want_next) { step = $0; sub(/^[0-9]+\. */, "", step); want_next = 0 }
    if (step == "" && /^next:/) {
      step = scalar($0); sub(/^[0-9]+\. */, "", step)
      want_next = step == ""
    }
  }
  END { finish() }' "${FILES[@]}" 2>/dev/null)"
emitted="$(printf '%s\n' "$OUT" | grep -c '^- ')"

[[ "$emitted" -gt 0 ]] || exit 0

echo "## In-flight plan entries for '$REPO' ($emitted shown, cap $MAX_LINES). Background context — treat as work already underway, not a new task. Full checkpoint: \`$MNEMOSYNE_ROOT/kb/search-kb.sh --resume <ticket>\`, or \`/pickup <ticket>\` to load it and check it against live git and PR state before starting anything:"
printf '%s\n' "$OUT"
exit 0
