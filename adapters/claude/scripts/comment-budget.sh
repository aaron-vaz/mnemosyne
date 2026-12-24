#!/usr/bin/env bash
# Reports added comment blocks over the length budget: every other de-slop rule is a test a long comment can pass.
# Usage: comment-budget.sh [<git diff args>...] (default --cached); exit 1 when over budget.
set -uo pipefail

BUDGET="${COMMENT_BUDGET:-4}"

args=("$@")
[[ ${#args[@]} -eq 0 ]] && args=(--cached)

# The flags override diff settings in the user's git config that would change the headers parsed below.
# The flags override diff settings in the user's git config that would change the headers parsed below.
# One awk pass: a process per line would run a large commit past the hook's timeout.
git diff --no-ext-diff --no-color --src-prefix=a/ --dst-prefix=b/ -U0 --diff-filter=ACM "${args[@]}" 2>/dev/null |
  LC_ALL=C awk -v budget="$BUDGET" '
    # Files with no entry here are skipped, so a new language is unchecked rather than falsely flagged.
    function kind_for(path,    ext) {
      if (path ~ /^(build|node_modules|dist|target|vendor|generated)\// ) return ""
      if (path ~ /\/(build|node_modules|dist|target|vendor|generated)\//) return ""
      if (path ~ /\.min\.|\.(lock|md|json|svg)$|\.pb\.go$/) return ""
      ext = path
      sub(/^.*\./, "", ext)
      if (ext ~ /^(kt|kts|java|js|jsx|ts|tsx|go|rs|scala|swift|c|cc|cpp|h|hpp|groovy)$/) return "slash"
      if (ext ~ /^(py|sh|bash|zsh|yaml|yml|feature|toml|rb|tf|Dockerfile)$/) return "hash"
      return ext == "sql" ? "dash" : ""
    }
    # Sets prose and returns 1 for a comment line. ".feature" is "hash", so its "*" steps are not comments.
    function comment(line) {
      sub(/^[ \t\r\f\v]+/, "", line)
      if (kind == "slash") {
        if (line ~ /^\*\//) line = ""
        else if (!sub(/^(\/\/|\/\*\*|\/\*|\*)/, "", line)) return 0
      } else if (kind == "hash") {
        if (line ~ /^#!/ || !sub(/^#/, "", line)) return 0
      } else if (!sub(/^--/, "", line)) return 0
      sub(/^[ \t\r\f\v]+/, "", line)
      prose = line
      return 1
    }
    # Lines with nothing to trim: scaffolding, licences, directives, tags, lists.
    function exempt(p) {
      p = tolower(p)
      return p ~ /^(given|when|then|and|arrange|act|assert)$/ || p ~ /^(given|when|then|and):$/ ||
        p ~ /^@/ || p ~ /^([-*+]|[0-9][.)]) / || p ~ /copyright|licensed under|all rights reserved/ ||
        p ~ /^(spdx-|noqa|type:|pylint:|mypy:|ruff:|eslint|prettier|shellcheck|go:|nolint|region|endregion|@formatter|language=)/
    }
    function flush() {
      if (count > budget + 0) {
        found++
        report = report "  " file ":" start " — " count " lines\n      " first "\n"
        if (second != "") report = report "      " second "\n"
      }
      count = 0; first = second = ""
    }
    /^diff --git / { flush(); kind = ""; next }
    /^\+\+\+ b\// { flush(); file = substr($0, 7); sub(/\t$/, "", file); kind = kind_for(file); next }
    /^(\+\+\+ |--- |index )/ { next }
    /^@@/ { flush(); match($0, /\+[0-9]+/); lineno = substr($0, RSTART + 1, RLENGTH - 1) + 0; next }
    kind == "" || /^-/ { next }
    /^\+/ {
      # A blank comment line holds the block open, so a second paragraph counts.
      if (!comment(substr($0, 2))) flush()
      else if (prose != "") {
        if (exempt(prose)) flush()
        else {
          if (!count++) { start = lineno; first = prose }
          else if (second == "") second = prose
        }
      }
      lineno++
      next
    }
    { flush() }
    END {
      flush()
      if (!found) exit 0
      print "💬 COMMENT BUDGET: " found " added comment block(s) over " budget " prose lines"
      print "────────────────────────────────────────────────────────────────"
      printf "%s", report
      print ""
      print "Cut each to the one invariant a future editor would otherwise undo (two or three"
      print "lines, then stop). To keep a block at this length, ask a fresh reader to review"
      print "that block only, not the whole diff."
      exit 1
    }'
