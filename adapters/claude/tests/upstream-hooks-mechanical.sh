#!/usr/bin/env bash
# Mechanical tests for resume-banner.sh, precompact-snapshot.sh, postcompact-reinject.sh and comment-budget.sh.
# Fully isolated: HOME, the KB root and every repo are temp; the hooks run under /bin/bash (3.2 on macOS).
set -uo pipefail
PASS=0; FAIL=0
ok()  { echo "PASS: $1"; PASS=$((PASS+1)); }
bad() { echo "FAIL: $1"; FAIL=$((FAIL+1)); }
has()  { case "$2" in *"$3"*) ok "$1" ;; *) bad "$1: missing '$3' in: $2" ;; esac; }
hasnt() { case "$2" in *"$3"*) bad "$1: unexpected '$3' in: $2" ;; *) ok "$1" ;; esac; }
silent() { [[ "$RC" -eq 0 && -z "$OUT" ]] && ok "$1" || bad "$1: rc=$RC out=$OUT"; }

SELF_DIR="$(cd -P "$(dirname "$0")" && pwd)"
HOOKS_DIR="$(cd -P "${CLAUDE_HOOKS_DIR:-$SELF_DIR/../hooks}" && pwd)"
SCRIPTS_DIR="$(cd -P "$SELF_DIR/../scripts" && pwd)"
REPO_ROOT="$(cd -P "$SELF_DIR/../../.." && pwd)"

TMPROOT="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$TMPROOT"' EXIT

unset MNEMOSYNE_HOME KB_PRIVATE_DIR KB_ROOT KB_ENTRIES_DIR CLAUDE_CONFIG_DIR XDG_CONFIG_HOME KB_EVENT_ACTOR KB_SESSION_ID COMMENT_BUDGET
export HOME="$TMPROOT/home" XDG_STATE_HOME="$TMPROOT/xdg" KB_EVENTS_LOG="$TMPROOT/events.log"
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com
mkdir -p "$HOME"

ROOT="$TMPROOT/root"
mkdir -p "$ROOT/kb/entries" "$ROOT/kb/private"
cp "$REPO_ROOT"/kb/*.sh "$REPO_ROOT"/kb/*.py "$ROOT/kb/"

APP="$TMPROOT/sample-app"
git init -q -b main "$APP"
git -C "$APP" commit -q --allow-empty -m init
git -C "$APP" worktree add -q -b feat/abc-123-thing "$TMPROOT/wt" 2>/dev/null
OTHER="$TMPROOT/unrelated"
git init -q -b main "$OTHER"
git -C "$OTHER" commit -q --allow-empty -m init

# plan FILE STATUS PROJECT TAGS BLOCK-LINES...
plan() {
  local file="$1" status="$2" project="$3" tags="$4"
  shift 4
  mkdir -p "$(dirname "$file")"
  {
    printf -- '---\nname: n\ndescription: d\ntype: plan\nstatus: %s\ndate: 2026-01-01\nproject: %s\ntags: [%s]\n---\n\n' "$status" "$project" "$tags"
    if [[ $# -gt 0 ]]; then
      printf '## Resume point\n\n'
      printf '%s\n' "$@"
      printf '\n## Log\n\nnoise\n'
    fi
  } > "$file"
}

payload() { jq -cn --arg c "$1" --arg s "${2:-s1}" '{session_id:$s, cwd:$c, trigger:"manual"}'; }
# run HOOK STDIN [CWD]: sets OUT and RC
run() {
  OUT="$(cd "${3:-$OTHER}" && printf '%s' "$2" | MNEMOSYNE_HOME="$ROOT" /bin/bash "$HOOKS_DIR/$1" 2>"$TMPROOT/err")"
  RC=$?
}

echo "=== resume-banner.sh ==="
run resume-banner.sh "$(payload "$APP")"
silent "silent with an empty KB"

E="$ROOT/kb/entries"; P="$ROOT/kb/private"
plan "$E/2026-01-01-old.md" active sample-app x "phase: implementation" "next:" "1. oldest step"
plan "$E/rules/2026-01-02-rules.md" active sample-app x "phase: commit" "blocked-on: review"
plan "$P/projects/sample-app/2026-01-03-nested.md" active elsewhere "sample-app" "phase: pr" "next:" "1. private step"
plan "$E/projects/p/2026-01-04-byblock.md" active elsewhere x "branch: feat/abc-123-thing" "repo: sample-app" '```' "## not a heading" '```' "next:" "- after the fence"
plan "$E/2026-02-01-done.md" active sample-app x "phase: done"
plan "$E/2026-02-02-closed.md" done sample-app x "phase: implementation"
plan "$E/2026-02-03-noblock.md" active sample-app x
plan "$E/2026-02-04-elsewhere.md" active elsewhere x "phase: implementation"
plan "$E/AGENTS.md" active sample-app x "phase: implementation"
plan "$P/README.md" active sample-app x "phase: implementation"

run resume-banner.sh "$(payload "$APP")"
[[ $RC -eq 0 ]] && ok "exits 0" || bad "rc=$RC"
has "names the repo" "$OUT" "'sample-app'"
has "hint uses the resolved root" "$OUT" "$ROOT/kb/search-kb.sh --resume <ticket>"
has "block match, public projects/ layout" "$OUT" "2026-01-04-byblock"
has "branch match" "$OUT" "\`feat/abc-123-thing\` is checked out in worktree $TMPROOT/wt"
has "fenced heading does not end the block" "$OUT" "after the fence"
has "tag match, private projects/ layout" "$OUT" "2026-01-03-nested"
has "private entry is marked" "$OUT" "2026-01-03-nested\` (private)"
has "rules/ layout" "$OUT" "2026-01-02-rules"
has "blocked-on shown" "$OUT" "blocked-on: review"
hasnt "cap of 3 drops the oldest" "$OUT" "2026-01-01-old"
for s in done closed noblock elsewhere; do hasnt "skips $s" "$OUT" "-$s\`"; done
hasnt "skips AGENTS.md" "$OUT" "\`AGENTS\`"
hasnt "skips README.md" "$OUT" "\`README\`"
first="$(printf '%s\n' "$OUT" | grep -m1 '^- ')"
has "newest first across stores" "$first" "2026-01-04"

run resume-banner.sh "$(payload "$TMPROOT/wt")"
has "linked worktree resolves the main repo name" "$OUT" "'sample-app'"
has "HEAD is on inside that worktree" "$OUT" "HEAD is on \`feat/abc-123-thing\`"
run resume-banner.sh "$(payload "$TMPROOT")"
silent "silent outside a git repo"
run resume-banner.sh 'not json' "$APP"
[[ $RC -eq 0 ]] && ok "malformed stdin: exit 0" || bad "malformed stdin rc=$RC"
OUT="$(cd "$APP" && KB_PRIVATE_DIR="$TMPROOT/nowhere" MNEMOSYNE_HOME="$ROOT" /bin/bash "$HOOKS_DIR/resume-banner.sh" </dev/null)"
hasnt "KB_PRIVATE_DIR overrides the private store" "$OUT" "nested"
mkdir -p "$ROOT/adapters/claude/hooks"
cp "$HOOKS_DIR/resume-banner.sh" "$ROOT/adapters/claude/hooks/" 2>/dev/null
OUT="$(cd "$APP" && /bin/bash "$ROOT/adapters/claude/hooks/resume-banner.sh" </dev/null)"
has "root falls back to the script location" "$OUT" "$ROOT/kb/search-kb.sh --resume"

# HEAD wording: only the current worktree's branch, taken from the block's "branch:" line.
git init -q -b main "$TMPROOT/heads"
git -C "$TMPROOT/heads" commit -q --allow-empty -m init
git -C "$TMPROOT/heads" worktree add -q -b feat/side "$TMPROOT/heads-side" 2>/dev/null
H1="$ROOT/kb/entries/2026-09-01-mention.md"
H2="$ROOT/kb/entries/2026-09-02-side.md"
H3="$ROOT/kb/entries/2026-09-03-inline.md"
plan "$H1" active heads x "branch: feat/main-work" "note: rebase on main later"
plan "$H2" active heads x "branch: feat/side" "next: do the side step"
plan "$H3" active heads x "branch: \`main\` (code), feat/other" "next: do X"
run resume-banner.sh "$(payload "$TMPROOT/heads")"
line_of() { printf '%s\n' "$OUT" | grep -F -- "$1"; }
has "HEAD is on the current branch" "$(line_of 2026-09-03-inline)" 'HEAD is on `main`'
hasnt "a mention of the branch is not HEAD" "$(line_of 2026-09-01-mention)" "HEAD is on"
hasnt "another worktree's branch is not HEAD" "$(line_of 2026-09-02-side)" "HEAD is on"
has "another worktree is named" "$(line_of 2026-09-02-side)" "checked out in worktree $TMPROOT/heads-side"
has "inline next: is shown" "$OUT" "next: do X"
has "inline next: of a second entry" "$OUT" "next: do the side step"
rm "$H1" "$H2" "$H3"

git init -q -b main "$TMPROOT/bulk"
git -C "$TMPROOT/bulk" commit -q --allow-empty -m init
for i in $(seq 10 69); do plan "$ROOT/kb/entries/2025-01-$i-bulk.md" active elsewhere x "phase: commit"; done
plan "$ROOT/kb/entries/2024-01-01-bulkhit.md" active bulk x "phase: commit"
mkdir -p "$TMPROOT/shim"
printf '#!/bin/sh\necho x >> "%s"\nexec "%s" "$@"\n' "$TMPROOT/awk.calls" "$(command -v awk)" > "$TMPROOT/shim/awk"
chmod +x "$TMPROOT/shim/awk"
OUT="$(cd "$TMPROOT/bulk" && PATH="$TMPROOT/shim:$PATH" MNEMOSYNE_HOME="$ROOT" /bin/bash "$HOOKS_DIR/resume-banner.sh" </dev/null)"
has "finds the oldest of 60+ plans" "$OUT" "2024-01-01-bulkhit"
calls=$(wc -l < "$TMPROOT/awk.calls" | tr -d ' ')
[[ "$calls" -le 3 ]] && ok "one awk over all candidates ($calls awk calls)" || bad "$calls awk calls"
rm "$ROOT"/kb/entries/*bulk*.md

echo "=== precompact-snapshot.sh / postcompact-reinject.sh ==="
SNAP="$HOME/.claude/state/compact"
run precompact-snapshot.sh "$(payload "$TMPROOT/wt" s1)"
silent "precompact prints nothing"
body="$(cat "$SNAP/s1.md" 2>/dev/null)"
has "branch recorded" "$body" "branch: feat/abc-123-thing"
has "ticket recorded" "$body" "ticket: abc-123"
hasnt "no-match resume text is dropped" "$body" "entry matched"

plan "$P/2026-03-01-abc-123-a.md" active sample-app x "phase: implementation" "next:" "1. resume-alpha"
plan "$P/2026-02-01-abc-123-b.md" active sample-app x "phase: implementation" "next:" "1. resume-beta"
run precompact-snapshot.sh "$(payload "$TMPROOT/wt" s2)"
body="$(cat "$SNAP/s2.md" 2>/dev/null)"
has "private resume block recorded" "$body" "resume-alpha"
hasnt "only the first matching entry" "$body" "resume-beta"
[[ "$(grep -c 'PRIVATE KB ENTRY' "$SNAP/s2.md" 2>/dev/null)" == 1 ]] && ok "one private banner" || bad "banner count: $body"

# The exact ticket id only, never a longer one or a word that looks like one.
# snap BRANCH -> body of a snapshot taken on that branch.
git init -q -b main "$TMPROOT/tk"
git -C "$TMPROOT/tk" commit -q --allow-empty -m init
snap() {
  git -C "$TMPROOT/tk" checkout -q -B "$1"
  run precompact-snapshot.sh "$(payload "$TMPROOT/tk" tk)"
  body="$(cat "$SNAP/tk.md" 2>/dev/null)"
}
plan "$ROOT/kb/entries/2026-04-02-xyz-12-long.md" active tk x "phase: pr" "next: longer-ticket"
snap feat/xyz-1-short
hasnt "xyz-1 does not take xyz-12's block" "$body" "longer-ticket"
plan "$ROOT/kb/entries/2026-04-01-xyz-1-short.md" active tk x "phase: pr" "next: exact-ticket"
snap feat/xyz-1-short
has "exact slug match behind a newer near match" "$body" "exact-ticket"
hasnt "near match is not included" "$body" "longer-ticket"
plan "$ROOT/kb/entries/2026-04-03-unnamed.md" active tk x "ticket: QRS-7" "next: in-block"
snap feat/qrs-7-x
has "exact match in the block" "$body" "in-block"
plan "$ROOT/kb/entries/2026-04-04-utf-8-notes.md" active tk x "next: encoding-plan"
snap fix/utf-8-names
hasnt "utf-8 is not a ticket" "$body" "ticket:"
hasnt "utf-8 takes no block" "$body" "encoding-plan"
rm "$ROOT"/kb/entries/2026-04-*.md

run postcompact-reinject.sh "$(payload "$APP" s2)"
has "reinjects the snapshot" "$OUT" "resume-alpha"
has "says compacted" "$OUT" "Context was just compacted."
run postcompact-reinject.sh "$(payload "$APP" unknown)"
has "unknown session still reports compaction" "$OUT" "Context was just compacted."
hasnt "unknown session has no snapshot" "$OUT" "snapshot ("

OUT="$(printf '%s' "$(payload "$APP" cfg)" | CLAUDE_CONFIG_DIR="$TMPROOT/cfg" MNEMOSYNE_HOME="$ROOT" /bin/bash "$HOOKS_DIR/precompact-snapshot.sh")"
[[ -f "$TMPROOT/cfg/state/compact/cfg.md" ]] && ok "honours CLAUDE_CONFIG_DIR" || bad "no snapshot under CLAUDE_CONFIG_DIR"
run precompact-snapshot.sh "$(payload "$APP" '../evil')"
[[ $RC -eq 0 && -z "$OUT" && ! -e "$HOME/.claude/state/evil.md" ]] && ok "rejects a path session id" || bad "path session id rc=$RC"
: > "$TMPROOT/notadir"
OUT="$(printf '%s' "$(payload "$APP" s3)" | CLAUDE_CONFIG_DIR="$TMPROOT/notadir" /bin/bash "$HOOKS_DIR/precompact-snapshot.sh" 2>/dev/null)"; RC=$?
silent "unwritable state dir: exit 0, silent"
run precompact-snapshot.sh 'not json'
silent "precompact survives malformed stdin"
run postcompact-reinject.sh 'not json'
[[ $RC -eq 0 ]] && ok "postcompact survives malformed stdin" || bad "rc=$RC"

echo "=== scripts/comment-budget.sh ==="
SCRIPT="$SCRIPTS_DIR/comment-budget.sh"
new_repo() {
  D="$TMPROOT/$1"
  git init -q -b main "$D"
  git -C "$D" commit -q --allow-empty -m init
}
check() { OUT="$(cd "$D" && /bin/bash "$SCRIPT" "$@" 2>&1)"; RC=$?; }

new_repo long
printf '%s\n' 'class A {' '    /**' '     * The first line of a long explanation' '     * the second line' '     * the third line' '     *' '     * the fourth line' '     * the fifth line' '     */' '    fun a() = 1' '}' > "$D/A.kt"
git -C "$D" add -A
check
[[ $RC -eq 1 ]] && ok "over budget exits 1" || bad "rc=$RC out=$OUT"
has "names file and line, counting across a blank line" "$OUT" "A.kt:3 — 5 lines"
git -C "$D" config diff.noprefix true
check
has "diff.noprefix does not disable the check" "$OUT" "A.kt:3"
OUT="$(cd "$D" && COMMENT_BUDGET=9 /bin/bash "$SCRIPT" 2>&1)"; RC=$?
silent "COMMENT_BUDGET raises the limit"

new_repo fine
mkdir -p "$D/build"
printf '%s\n' '# one' '# two' '# three' '# four' 'x=1' '# Given' '# When' '# Then' '# - a' '# - b' > "$D/a.sh"
printf '%s\n' 'Feature: x' '* def a = 1' '* def b = 1' '* def c = 1' '* def d = 1' '* def e = 1' '* def f = 1' > "$D/x.feature"
printf '%s\n' '# a' '# b' '# c' '# d' '# e' '# f' > "$D/build/g.py"
printf '%s\n' '// Copyright 2026 Example' '// Licensed under the Example License' '// All rights reserved' '// Copyright more' '// Copyright again' > "$D/L.java"
git -C "$D" add -A
check
silent "short, scaffolding, steps, generated and licence lines are clean"

new_repo big
awk 'BEGIN { for (f = 0; f < 4; f++) for (i = 0; i < 5000; i++) print (i % 3 == 0 ? "x" i "=1" : "# note " i) > ("'"$D"'/f" f ".sh") }'
printf '%s\n' '# p | q' '# two' '# three' '# four' '# five' > "$D/z.sh"
git -C "$D" add -A
SECONDS=0
check
[[ $SECONDS -lt 10 ]] && ok "20k-line commit finishes quickly (${SECONDS}s)" || bad "20k-line commit took ${SECONDS}s"
has "large diff still reports" "$OUT" "z.sh:1 — 5 lines"
has "a pipe in the prose is kept" "$OUT" "p | q"

echo "=== hooks/comment-budget.sh ==="
dirty() {
  new_repo "$1"
  printf '# line %s of text\n' 1 2 3 4 5 6 > "$D/a.sh"
  git -C "$D" add -A
}
dirty "dirty repo"
SPACED="$D"
dirty target
# hook CMD CWD: run from an unrelated directory
hook() {
  run comment-budget.sh "$(jq -cn --arg c "$1" --arg d "$2" '{tool_name:"Bash", tool_input:{command:$c}, cwd:$d}')"
}
fires() {
  hook "$2" "$3"
  if [[ $RC -eq 0 ]] && jq -e '.hookSpecificOutput.hookEventName == "PreToolUse" and (.hookSpecificOutput.additionalContext | contains("a.sh:1"))' <<<"$OUT" >/dev/null 2>&1; then
    ok "$1"
  else
    bad "$1: rc=$RC out=$OUT"
  fi
}
fires "payload cwd" "git commit -m x" "$D"
fires "cd X &&" "cd $D && git commit -m x" "$OTHER"
fires "relative cd" "cd target && git commit -m x" "$TMPROOT"
fires "git -C" "git -C $D commit -m x" "$OTHER"
fires "relative git -C" "git -C target commit" "$TMPROOT"
fires "quoted path with spaces" "git -C \"$SPACED\" commit -m x" "$OTHER"
fires "quoted cd" "cd '$SPACED' && git commit" "$OTHER"
fires "the -C of the commit wins" "git -C $OTHER status && git -C $D commit -m x" "$OTHER"
fires "-c option before commit" "git -c core.x=y commit -m x" "$D"
fires "heredoc message" "$(printf 'git commit -m "$(cat <<%s\nit%ss fine\nEOF\n)"' "'EOF'" "'")" "$D"
fires "subshell cd does not leak" "(cd $OTHER && ls) && git commit -m x" "$D"
for c in "git status" "git commit-tree HEAD" "git commit-graph write" "echo 'git commit'" "git log --grep commit" "echo git commit; FOO=1"; do
  hook "$c" "$D"
  silent "silent on: $c"
done
hook "git commit -m x" "$OTHER"
silent "silent on a clean target"
hasnt "message names no config-home path" "$(cd "$D" && /bin/bash "$SCRIPT")" ".claude"
run comment-budget.sh 'not json'
silent "malformed stdin"
FILTER="$(jq -r '[.hooks.PreToolUse[].hooks[] | select(.command | test("hooks/comment-budget.sh")) | .if // "none"] | join(",")' "$SELF_DIR/../plugin/hooks/hooks.json")"
[[ "$FILTER" == "none" ]] && ok "registered without an if filter" || bad "comment-budget registration filter: '$FILTER'"

echo "=================================="
echo "RESULT: $PASS passed, $FAIL failed"
echo "=================================="
[[ "$FAIL" -eq 0 ]]
