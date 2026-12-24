#!/usr/bin/env bash
# PreToolUse(Bash): before a `git commit`, report staged comment blocks over the length budget.
# Advisory only: always exits 0.
set -uo pipefail

SCRIPT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../scripts" 2>/dev/null && pwd)/comment-budget.sh"

PAYLOAD="$(cat 2>/dev/null || true)"
CMD="$(printf '%s' "$PAYLOAD" | jq -r '.tool_input.command // empty' 2>/dev/null || true)"
[[ "$CMD" == *git*commit* ]] || exit 0
PAYLOAD_CWD="$(printf '%s' "$PAYLOAD" | jq -r '.cwd // empty' 2>/dev/null || true)"

# Prints "commit" and then each cd / -C path leading to the first `git commit`, or nothing.
commit_path() {
  printf '%s\n' "$CMD" | awk '
    # Heredoc bodies are data: an apostrophe in one would swallow the rest of the command.
    end != "" { line = $0; sub(/^\t+/, "", line); if (line == end) end = ""; next }
    {
      text = text $0 "\n"
      if (match($0, /(^|[^<])<<-?[ \t]*["\047]?[A-Za-z_][A-Za-z0-9_]*/)) {
        end = substr($0, RSTART, RLENGTH); sub(/^.*<<-?[ \t]*["\047]?/, "", end)
      }
    }
    function push() { if (started) word[++count] = current; current = ""; started = 0 }
    function segment(    i, dirs) {
      push()
      if (!count) return
      i = 1
      while (i <= count && word[i] ~ /^([A-Za-z_][A-Za-z0-9_]*=.*|env|command|time|nohup|then|do|[{!])$/) i++
      if (word[i] == "cd" && word[i + 1] != "-") {
        chain = chain "\n" (i < count ? word[i + 1] : "~")
      } else if (word[i] == "git") {
        for (i++; i <= count && word[i] ~ /^-/; i++) {
          if (word[i] == "-C") dirs = dirs "\n" word[++i]
          else if (word[i] == "-c") i++
        }
        if (word[i] == "commit") { printf "commit%s%s\n", chain, dirs; found = 1; exit }
      }
      count = 0
      split("", word)
    }
    END {
      if (found) exit
      length_ = length(text)
      for (p = 1; p <= length_; p++) {
        c = substr(text, p, 1)
        if (quote != "") {
          if (c == quote) quote = ""
          else if (c == "\\" && quote == "\"") current = current substr(text, ++p, 1)
          else current = current c
        } else if (c == "\"" || c == "\047") { quote = c; started = 1 }
        else if (c == "\\") { c = substr(text, ++p, 1); if (c != "\n") { current = current c; started = 1 } }
        else if (c == " " || c == "\t") push()
        else if (c ~ /[;&|\n]/) segment()
        else if (c == "(") { segment(); saved[++depth] = chain }
        else if (c == ")") { segment(); if (depth > 0) chain = saved[depth--] }
        else { current = current c; started = 1 }
      }
      segment()
    }'
}

FOUND="$(commit_path || true)"
[[ -n "$FOUND" ]] || exit 0

START="${PAYLOAD_CWD:-$PWD}"
REPO_PATH="$START"
while IFS= read -r step; do
  case "$step" in
    '') continue ;;
    '~') step="$HOME" ;;
    '~/'*) step="$HOME/${step#??}" ;;
  esac
  if [[ "$step" == /* ]]; then REPO_PATH="$step"; else REPO_PATH="$REPO_PATH/$step"; fi
done <<<"${FOUND#commit}"
[[ -d "$REPO_PATH" ]] || REPO_PATH="$START"

unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR
MSG="$(cd "$REPO_PATH" 2>/dev/null && "$SCRIPT" --cached || true)"
[[ -n "$MSG" ]] || exit 0
jq -n --arg msg "$MSG" '{hookSpecificOutput: {hookEventName: "PreToolUse", additionalContext: $msg}}'
exit 0
