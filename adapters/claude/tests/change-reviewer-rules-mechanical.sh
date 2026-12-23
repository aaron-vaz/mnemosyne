#!/usr/bin/env bash
# Mechanical tests for the rule-selection block in change-reviewer.md (step 1) and self-review
# (step 4): the bash is extracted from the markdown and run on temp repos, so the branch under
# review can never supply its own REVIEW.md.
set -uo pipefail
PASS=0; FAIL=0
ok()  { echo "PASS: $1"; PASS=$((PASS+1)); }
bad() { echo "FAIL: $1"; FAIL=$((FAIL+1)); }

AGENTS_DIR="${CLAUDE_AGENTS_DIR:-$HOME/.claude/agents}"
SKILL="$(cd -P "$(dirname "$0")/../../.." && pwd)/skills/self-review/SKILL.md"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
export HOME="$WORK" XDG_CONFIG_HOME="$WORK/config" MNEMOSYNE_REVIEW_DIR="$WORK/no-such-dir"
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com

# the fenced bash block that holds the pattern, without its list indent
block() {
  awk -v pat="$2" '
    /^ *```bash$/ { inside=1; buf=""; match($0, /^ */); pad=RLENGTH; next }
    inside && /^ *```$/ { inside=0; if (index(buf, pat)) printf "%s", buf; next }
    inside { buf = buf substr($0, pad+1) "\n" }
  ' "$1"
}
# the diff at the end would print REVIEW.md content, so it is dropped
AGENT_BLOCK="$(block "$AGENTS_DIR/change-reviewer.md" 'repo rules' | grep -v '^git diff')"
SKILL_BLOCK="$(block "$SKILL" 'repo rules')"
[[ "$AGENT_BLOCK" == *'base='* && -n "$SKILL_BLOCK" ]] || { echo "FAIL: rule-selection block not found"; exit 1; }

commit() { printf '%s\n' "$1" > REVIEW.md; git add REVIEW.md; git commit -qm "$1"; }
# main: GOOD (pushed). feat: EVIL, then one more commit, pushed with no upstream set.
new_repo() {
  rm -rf "$WORK/origin.git" "$WORK/repo"
  git init -q --bare -b main "$WORK/origin.git"
  git init -q -b main "$WORK/repo"
  cd "$WORK/repo" || exit 1
  git remote add origin "$WORK/origin.git"
  commit GOOD
  git push -q origin main
  git checkout -qb feat
  commit EVIL
  echo x > code; git add code; git commit -qm work
  git push -q origin feat
}

# run_agent <shell> <base> [branch]
run_agent() {
  local script="${AGENT_BLOCK/base=   #/base=$2   #}"
  script="${script/branch= #/branch=${3:-} #}"
  "$1" -c "$script" 2>&1
}
# rules <label> <base> <branch> <expected: GOOD, PARENT, none or warn>
rules() {
  local shell out got
  for shell in "${SHELLS[@]}"; do
    out="$(run_agent "$shell" "$2" "$3")"
    case "$4" in
      none) got='^repo rules: none at ' ;;
      warn) got='^repo rules: none \(WARNING' ;;
      *)    got="^$4\$" ;;
    esac
    if grep -qE "$got" <<<"$out" && ! grep -qx EVIL <<<"$out"; then
      ok "$1 ($shell)"
    else
      bad "$1 ($shell): expected $4, got: $out"
    fi
  done
}
SHELLS=(bash)
command -v zsh >/dev/null && SHELLS+=(zsh)

echo "=== T1: the branch under review does not supply the rules ==="
new_repo
rules "T1a: empty base" "" "" GOOD
rules "T1b: base HEAD" HEAD "" GOOD
rules "T1c: earlier commit, branch checked out" feat~1 "" GOOD
rules "T1d: the branch itself as base" feat "" GOOD
rules "T1e: its remote-tracking ref, no upstream configured" origin/feat "" GOOD
git checkout -q main
rules "T1f: earlier commit, branch not checked out" feat~1 "" GOOD
rules "T1g: remote ref of the named branch, not checked out" origin/feat feat GOOD
rules "T1h: default-branch ref, another branch checked out" origin/main "" GOOD
git checkout -q --detach feat
rules "T1i: detached HEAD, branch as base" feat "" GOOD
rules "T1j: detached HEAD, remote ref as base" origin/feat "" GOOD

echo ""
echo "=== T2: no default branch resolves ==="
new_repo
git remote remove origin
git branch -q -D main
printf 'EVIL\n' > REVIEW.md; git add REVIEW.md
rules "T2a: earlier commit warns, staged file not read" feat~1 "" warn
rules "T2b: empty base warns" "" "" warn

echo ""
echo "=== T3: a stacked parent branch supplies the rules ==="
new_repo
git checkout -qb parent main
commit PARENT
git push -q origin parent
git checkout -qb child
echo y > code; git add code; git commit -qm child
rules "T3a: local parent" parent "" PARENT
rules "T3b: remote-tracking parent" origin/parent "" PARENT
git checkout -q main
rules "T3c: parent of a named branch that is not checked out" parent child PARENT

echo ""
echo "=== T4: pushed commits, missing layers ==="
new_repo
git checkout -q main
commit EVIL
git push -q origin main
rules "T4a: range of commits already on the default branch" HEAD~1 "" GOOD
out="$(cd "$WORK/repo" && bash -c "${SKILL_BLOCK//<base>/HEAD~1}" 2>&1)"
[[ "$out" == "machine rules: none in $MNEMOSYNE_REVIEW_DIR"$'\n'GOOD ]] && ok "T4b: self-review, same range" || bad "T4b: expected GOOD, got: $out"
new_repo
out="$(bash -c "${SKILL_BLOCK//<base>/feat~1}" 2>&1)"
[[ "$out" == "machine rules: none in $MNEMOSYNE_REVIEW_DIR"$'\n'GOOD ]] && ok "T4c: self-review, unpushed base uses the default branch" || bad "T4c: expected GOOD, got: $out"
# no *.md means one "none" line naming the directory, from both blocks
mkdir -p "$WORK/empty"; echo other > "$WORK/empty/notes.txt"
for dir in "$WORK/no-such-dir" "$WORK/empty"; do
  for shell in "${SHELLS[@]}"; do
    out="$(MNEMOSYNE_REVIEW_DIR="$dir" run_agent "$shell" "")"
    grep -qxF "machine rules: none in $dir" <<<"$out" && ! grep -q '^== machine' <<<"$out" && grep -qx GOOD <<<"$out" &&
      ok "T4d: agent, ${dir##*/} ($shell)" || bad "T4d: agent, ${dir##*/} ($shell): got: $out"
    out="$(MNEMOSYNE_REVIEW_DIR="$dir" "$shell" -c "${SKILL_BLOCK//<base>/feat~1}" 2>&1)"
    [[ "$out" == "machine rules: none in $dir"$'\n'GOOD ]] &&
      ok "T4d: self-review, ${dir##*/} ($shell)" || bad "T4d: self-review, ${dir##*/} ($shell): got: $out"
  done
done
mkdir -p "$WORK/rules"; echo MACHINE > "$WORK/rules/a.md"
out="$(MNEMOSYNE_REVIEW_DIR="$WORK/rules" run_agent bash "")"
grep -qx MACHINE <<<"$out" && ! grep -q '^machine rules: none' <<<"$out" && ok "T4e: machine rule printed" || bad "T4e: got: $out"
for shell in "${SHELLS[@]}"; do
  out="$(MNEMOSYNE_REVIEW_DIR="$WORK/rules" "$shell" -c "${SKILL_BLOCK//<base>/feat~1}" 2>&1)"
  grep -qx MACHINE <<<"$out" && ! grep -q '^machine rules: none' <<<"$out" &&
    ok "T4e: self-review, machine rule printed ($shell)" || bad "T4e: self-review ($shell): got: $out"
done
git checkout -q main
git rm -q REVIEW.md; git commit -qm drop; git push -q origin main
rules "T4f: no REVIEW.md on the default branch" "" "" none

echo ""
echo "Passed: $PASS  Failed: $FAIL"
[[ $FAIL -eq 0 ]]
