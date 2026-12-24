#!/usr/bin/env bash
# write-resume-block.sh — replace (or insert) a plan entry's "## Resume point" block.
# Usage: write-resume-block.sh <entry-file> <<'EOF'
#          phase: implementation
#          updated: 2026-01-02
#        EOF
# The block body goes on stdin, without the heading. Quote the heredoc delimiter: a
# block often holds apostrophes, backticks and `$`.
# "phase:" is optional; when present it must be one of VALID_PHASES below.
# Every refusal exits 1 and leaves the file as it was. `search-kb.sh --resume` reads the block.

set -euo pipefail

FILE="${1:-}"
HEADING="## Resume point"
MAX_BLOCK_LINES=40
VALID_PHASES="plan-review worktree-setup implementation pre-commit verification commit pr done"

FENCE_FN='
# fenced(line): true on a fence marker or inside a fence; a fence closes only on its own
# character, at least as long. fc is non-empty while one is open.
function fenced(line,    n) {
  sub(/^ ? ? ?/, "", line)
  if (match(line, /^(```+|~~~+)/)) {
    n = RLENGTH
    if (fc == "") { fc = substr(line, 1, 1); fl = n; return 1 }
    if (substr(line, 1, 1) == fc && n >= fl && substr(line, n + 1) ~ /^[ \t\r]*$/) { fc = ""; return 1 }
  }
  return fc != ""
}
'

die() { echo "error: $1" >&2; exit 1; }

[[ -n "$FILE" ]] || { echo "usage: write-resume-block.sh <entry-file>   (block body on stdin)" >&2; exit 1; }
# The final mv would replace the link itself with a regular file.
[[ ! -L "$FILE" ]] || die "$FILE is a symlink — pass the file it points to"
[[ -f "$FILE" ]] || die "no such file: $FILE"

BLOCK=""
NEW=""
trap 'rm -f "$BLOCK" "$NEW"' EXIT
BLOCK=$(mktemp)
# awk, not cat: it ends the last line, which the line count below relies on.
awk '{ print }' > "$BLOCK"

grep -q '[^[:space:]]' "$BLOCK" || die "empty block on stdin — refusing to blank the resume point"
! grep -q '^## ' "$BLOCK" || die "block body contains a '## ' heading — pass the body only, this script writes the heading"
awk "$FENCE_FN"'{ fenced($0) } END { exit (fc != "") }' "$BLOCK" || die "block body has an unclosed code fence"

PHASE=$(awk -F': *' '/^phase:/ { print $2; exit }' "$BLOCK")
if [[ -n "$PHASE" ]]; then
  known=false
  for phase in $VALID_PHASES; do
    [[ "$PHASE" != "$phase" ]] || known=true
  done
  [[ "$known" == true ]] || die "phase: '$PHASE' is not one of: $VALID_PHASES"
fi

BLOCK_LINES=$(awk 'END { print NR }' "$BLOCK")
[[ "$BLOCK_LINES" -le "$MAX_BLOCK_LINES" ]] || die "block is $BLOCK_LINES lines, cap is $MAX_BLOCK_LINES — a resume point that long is a log"

OLD_TOTAL=$(awk 'END { print NR }' "$FILE")

# The old block runs from its heading (a suffix such as "(as of ...)" is allowed) to the
# next "## " heading outside a code fence.
span=$(awk "$FENCE_FN"'
  { inside = fenced($0) }
  inside { next }
  !start && /^## Resume point/ { start = NR; next }
  start && !end && /^## / { end = NR }
  END { printf "%d %d %d", start, end, (fc != "") }' "$FILE")
read -r START END OPEN_FENCE <<<"$span"
LEAD=0

if [[ "$START" -eq 0 ]]; then
  # No block yet: insert after the frontmatter's closing fence, the second "---" line.
  START=$(awk '/^---$/ && ++n == 2 { print NR; exit }' "$FILE")
  [[ -n "$START" ]] || die "$FILE has no closing frontmatter fence — cannot place the block"
  START=$((START + 1))
  END="$START"
  LEAD=1
elif [[ "$END" -eq 0 ]]; then
  # Running to EOF with a fence open would delete every section after the block.
  [[ "$OPEN_FENCE" -eq 0 ]] || die "$FILE has an unclosed code fence after '$HEADING' — close it first"
  END=$((OLD_TOTAL + 1))
fi

PRE=$((START - 1))
POST=$((OLD_TOTAL - END + 1))

# Same folder, so the mv is atomic; hidden, so search never reads it; cp -p keeps the mode.
NEW=$(mktemp "$(dirname "$FILE")/.${FILE##*/}.XXXXXX")
cp -p "$FILE" "$NEW"
{
  awk -v n="$PRE" 'NR <= n' "$FILE"
  [[ "$LEAD" -eq 0 ]] || echo ""
  echo "$HEADING"
  echo ""
  cat "$BLOCK"
  echo ""
  awk -v s="$END" 'NR >= s' "$FILE"
} > "$NEW"

# 3 = the heading, the blank line after it and the one after the block.
EXPECTED=$((PRE + LEAD + BLOCK_LINES + 3 + POST))
ACTUAL=$(awk 'END { print NR }' "$NEW")
[[ "$ACTUAL" -eq "$EXPECTED" ]] || die "splice produced $ACTUAL lines, expected $EXPECTED — refusing to write $FILE"

mv "$NEW" "$FILE"
echo "wrote $HEADING in $FILE ($BLOCK_LINES-line block, file $OLD_TOTAL -> $ACTUAL lines)"
