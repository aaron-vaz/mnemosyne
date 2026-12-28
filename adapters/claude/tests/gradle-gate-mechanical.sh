#!/usr/bin/env bash
# Mechanical test for scripts/gradle-verify.sh, hooks/gradle-push-gate.sh and the
# Gradle branch of hooks/run-tests.sh. Temp repos with a fake gradlew, temp HOME
# and state: no real build runs and the real cache is never written.
set -uo pipefail
PASS=0; FAIL=0
ok()  { echo "PASS: $1"; PASS=$((PASS+1)); }
bad() { echo "FAIL: $1"; FAIL=$((FAIL+1)); }
check() { if [[ "$2" == "$3" ]]; then ok "$1"; else bad "$1 (want $2, got $3)"; fi; }

SELF_DIR="$(cd -P "$(dirname "$0")" && pwd)"
HOOKS_DIR="${CLAUDE_HOOKS_DIR:-$SELF_DIR/../hooks}"
HOOKS_DIR="$(cd -P "$HOOKS_DIR" && pwd)"
VERIFY="${HOOKS_DIR%/hooks}/scripts/gradle-verify.sh"
GATE="$HOOKS_DIR/gradle-push-gate.sh"

TMPROOT="$(cd -P "$(mktemp -d)" && pwd)"
trap 'rm -rf "$TMPROOT"' EXIT
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GRADLE_VERIFY_FLOCK
export HOME="$TMPROOT/home" XDG_STATE_HOME="$TMPROOT/state" GIT_CONFIG_NOSYSTEM=1 LOG="$TMPROOT/gradle.log"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com
mkdir -p "$HOME" "$TMPROOT/unrelated"
: > "$LOG"
KEYS="$XDG_STATE_HOME/mnemosyne/gradle-verify/keys"

# new_repo <name> [plain]: a repo with a pushed main and a feature branch checked out.
new_repo() {
  local repo="$TMPROOT/$1"
  git init -q --bare -b main "$repo.git"
  git init -q -b main "$repo"
  mkdir -p "$repo/src" "$repo/graphify-out"
  echo base > "$repo/src/A.kt"
  echo base > "$repo/README.md"
  echo '*.log' > "$repo/.gitignore"
  if [[ "${2:-}" != plain ]]; then
    cat > "$repo/gradlew" <<'SH'
#!/usr/bin/env bash
echo "start $* $PWD" >> "$LOG"
eval "${FAKE_BUILD:-true}"
status=$?
echo end >> "$LOG"
exit $status
SH
    chmod +x "$repo/gradlew"
  fi
  git -C "$repo" add -A
  git -C "$repo" commit -qm base
  git -C "$repo" remote add origin "$repo.git"
  git -C "$repo" push -q origin main
  git -C "$repo" remote set-head origin main
  git -C "$repo" checkout -qb feature
}
commit() { # repo, path, content
  mkdir -p "$(dirname "$1/$2")"
  echo "$3" > "$1/$2"
  git -C "$1" add -A
  git -C "$1" commit -qm "$2"
}
verify() { (cd "$1" && "$VERIFY" >"$TMPROOT/verify.out" 2>&1); }
keys() { ls "$KEYS" 2>/dev/null | wc -l | tr -d ' '; }

decide() { # command, cwd
  local out
  out="$(jq -n --arg c "$1" --arg d "${2:-$TMPROOT/unrelated}" '{tool_input: {command: $c}, cwd: $d}' | bash "$GATE" 2>"$TMPROOT/gate.err")"
  [[ ! -s "$TMPROOT/gate.err" ]] || { echo error; cat "$TMPROOT/gate.err" >&2; return; }
  if [[ "$(printf '%s' "$out" | jq -r '.hookSpecificOutput.permissionDecision // empty' 2>/dev/null)" == deny ]]; then
    echo deny
  else
    echo pass
  fi
}
denies() { check "denied: $1" deny "$(decide "$1" "${2:-}")"; }
passes() { check "passes: $1" pass "$(decide "$1" "${2:-}")"; }

echo "=== T1: unverified Gradle change is denied in every push form ==="
new_repo app
APP="$TMPROOT/app"
commit "$APP" src/A.kt change
passes 'git status' "$APP"
denies 'git push' "$APP"
denies 'git push -u origin feature' "$APP"
denies 'git push origin HEAD:refs/heads/other' "$APP"
denies 'git push --force-with-lease origin +feature' "$APP"
denies "git -C $APP push"
denies "git -C \"$APP\" push origin feature"
denies "cd $APP && git push"
denies "(cd $APP && git push 2>&1 | tail -3)"
denies "cd $TMPROOT && git -C app push"
denies "echo \"\$(git -C $APP push)\""
denies "bash -c 'cd $APP && git push'"
denies "FOO=1 timeout 60 git -C $APP push"
denies 'git -C "$REPO" push' "$APP"
denies 'git push origin "$BRANCH"' "$APP"
denies 'git push origin nosuchref' "$APP"
denies 'git push --all' "$APP"
denies 'git fetch; git push' "$APP"
reason="$(jq -n --arg d "$APP" '{tool_input: {command: "git push"}, cwd: $d}' | bash "$GATE" | jq -r '.hookSpecificOutput.permissionDecisionReason')"
case "$reason" in *"$VERIFY"*) ok "deny reason names the verify script" ;; *) bad "deny reason: $reason" ;; esac

echo "=== T2: deletes, dry runs, quoted text ==="
passes 'git push origin :feature' "$APP"
passes 'git push --delete origin feature' "$APP"
passes 'git push -d origin feature' "$APP"
passes 'git push -n' "$APP"
passes 'echo "git push"; grep -E "(git push)" README.md' "$APP"
passes "git commit -m 'then git push'" "$APP"
passes $'git commit -m "$(cat <<\'EOF\'\nfix: it\'s\ngit push\nEOF\n)"' "$APP"
passes $'cat > notes <<EOF\ngit push\nEOF' "$APP"
passes '# git push' "$APP"
passes 'git stash push' "$APP"

echo "=== T3: docs only, non-Gradle, main ==="
new_repo docs
DOCS="$TMPROOT/docs"
commit "$DOCS" docs/guide.md text
commit "$DOCS" graphify-out/graph.json '{}'
passes 'git push -u origin feature' "$DOCS"
passes 'git push origin main' "$DOCS"
git -C "$DOCS" mv src/A.kt src/A.md
git -C "$DOCS" commit -qm rename
denies 'git push' "$DOCS"
new_repo plain plain
commit "$TMPROOT/plain" src/A.kt change
passes 'git push' "$TMPROOT/plain"
passes 'git add -A && git commit -m y && git push' "$TMPROOT/plain"
passes 'git push "$REMOTE"' "$TMPROOT/plain"

echo "=== T4: verify records the content, then the push passes ==="
echo doc >> "$APP/README.md"
cp "$APP/.git/index" "$TMPROOT/index.before"
verify "$APP"; check "verify succeeds" 0 $?
cmp -s "$APP/.git/index" "$TMPROOT/index.before" && ok "real index untouched" || bad "real index changed"
check "one key" 1 "$(keys)"
grep -q "^start build $APP\$" "$LOG" && ok "runs gradlew build at the root" || bad "log: $(cat "$LOG")"
git -C "$APP" commit -qam docs
passes 'git push' "$APP"
passes 'git push origin feature:other' "$APP"
denies 'git commit -am y && git push' "$APP"
denies "git -C $APP merge main && git -C $APP push" 
passes "git -C $DOCS commit -m y; git push" "$APP"

echo "=== T5: nothing recorded for a failed, partial or changed run ==="
commit "$APP" src/A.kt second
FAKE_BUILD='exit 3' verify "$APP"; check "build failure code" 3 $?
(cd "$APP" && "$VERIFY" -x test >/dev/null 2>&1); check "arguments refused" 2 $?
FAKE_BUILD='echo gen >> src/A.kt' verify "$APP"; check "changed content fails" 2 $?
git -C "$APP" checkout -q src/A.kt
check "still one key" 1 "$(keys)"
denies 'git push' "$APP"

echo "=== T6: untracked files are part of the verified content ==="
echo x > "$APP/src/New.kt"
echo x > "$APP/build.log"
verify "$APP"; check "verify with untracked succeeds" 0 $?
grep -q 'src/New.kt' "$TMPROOT/verify.out" && ok "names the untracked file" || bad "output: $(cat "$TMPROOT/verify.out")"
denies 'git push' "$APP"
rm "$APP/src/New.kt"
verify "$APP"
passes 'git push' "$APP"

echo "=== T7: linked worktree, subdirectory, other branch ==="
git -C "$APP" worktree add -q "$TMPROOT/wt" -b wt main
commit "$TMPROOT/wt" src/B.kt wt
denies 'git push origin wt' "$APP"
verify "$TMPROOT/wt/src"; check "verify from a worktree subdirectory" 0 $?
passes 'git push origin wt' "$APP"
passes "git -C $TMPROOT/wt push"

echo "=== T8: one build at a time, with flock and with perl ==="
for backend in flock no-such-flock; do
  : > "$LOG"
  for repo in "$APP" "$TMPROOT/wt"; do
    (cd "$repo" && GRADLE_VERIFY_FLOCK="$backend" FAKE_BUILD='sleep 0.5' "$VERIFY" >/dev/null 2>&1) &
  done
  wait
  check "$backend: builds do not overlap" "start end start end" "$(cut -d' ' -f1 "$LOG" | tr '\n' ' ' | sed 's/ $//')"
  : > "$LOG"
  (cd "$APP" && GRADLE_VERIFY_FLOCK="$backend" FAKE_BUILD="sleep 3 >/dev/null 2>&1 & echo \$! > '$TMPROOT/daemon'" "$VERIFY" >/dev/null 2>&1)
  GRADLE_VERIFY_FLOCK="$backend" verify "$TMPROOT/wt"
  if grep -q waiting "$TMPROOT/verify.out"; then bad "$backend: a child of the build keeps the lock"; else ok "$backend: a child of the build does not keep the lock"; fi
  kill "$(cat "$TMPROOT/daemon")" 2>/dev/null
  (cd "$APP" && GRADLE_VERIFY_FLOCK="$backend" FAKE_BUILD='sleep 5' exec "$VERIFY" >/dev/null 2>&1) &
  holder=$!
  sleep 0.5
  kill -9 "$holder"; wait "$holder" 2>/dev/null
  GRADLE_VERIFY_FLOCK="$backend" verify "$TMPROOT/wt"
  if grep -q waiting "$TMPROOT/verify.out"; then bad "$backend: a killed run keeps the lock"; else ok "$backend: a killed run frees the lock"; fi
done

echo "=== T9: run-tests.sh runs no Gradle ==="
for marker in build.gradle.kts settings.gradle.kts gradlew; do
  repo="$TMPROOT/rt-$marker"
  git init -q "$repo"
  touch "$repo/$marker"
  printf '#!/usr/bin/env bash\necho ran >> "$LOG"\n' > "$repo/gradlew"
  chmod +x "$repo/gradlew"
  echo '{"scripts":{"test":"echo ran >> \\"$LOG\\""}}' > "$repo/package.json"
  : > "$LOG"
  (cd "$repo" && jq -n --arg f "$repo/src/A.kt" '{tool_input: {file_path: $f}}' | bash "$HOOKS_DIR/run-tests.sh")
  check "$marker: exit" 0 $?
  check "$marker: nothing ran" "" "$(cat "$LOG")"
done

echo "=== T10: variables, nested shells, odd input, ref listings ==="
new_repo home/app
HAPP="$HOME/app"
# Content no earlier case verified: a key covers content, whichever repo holds it.
commit "$HAPP" src/Home.kt home
denies 'cd ~/app && git push'
denies 'git -C "$HOME/app" push'
denies 'git -C "${HOME}/app" push'
denies "WT=$HAPP; git -C \"\$WT\" push"
denies "export WT=$HAPP && cd \"\${WT}\" && git push"
denies "D=$HOME; WT=\"\$D/app\"; git -C \$WT push"
denies "bash -c 'cd $TMPROOT/unrelated'; git push" "$HAPP"
denies "eval 'cd $HAPP'; git push"
passes "bash -c 'cd $HAPP'; git push"
check "a trailing -C ends" 0 "$(jq -n '{tool_input: {command: "echo push; git -C"}}' | timeout 10 bash "$GATE" >/dev/null 2>&1; echo $?)"
verify "$HAPP"
for cmd in 'git branch --show-current && git push' 'git branch -vv; git push' 'git tag -l; git push'; do
  passes "$cmd" "$HAPP"
done
denies 'git branch -f feature main && git push' "$HAPP"
denies 'git tag v1 && git push origin v1' "$HAPP"

echo "=== T11: termination, shell syntax, wrappers, docs-only forms ==="
new_repo odd
ODD="$TMPROOT/odd"
commit "$ODD" src/Odd.kt odd
quick() { jq -n --arg c "$1" --arg d "$2" '{tool_input: {command: $c}, cwd: $d}' | timeout 20 bash "$GATE" | jq -r '.hookSpecificOutput.permissionDecision // "pass"'; }
check "& in a value ends and denies" deny "$(quick 'STEP="lint && test"; MSG="run $STEP"; git push' "$ODD")"
check "& in a value ends outside Gradle" "" "$(quick 'STEP="lint && test"; MSG="run $STEP"; echo push' "$TMPROOT/unrelated")"
check "a doubling value ends" deny "$(quick "A=xxxxxxxx; $(printf 'A="$A$A"; %.0s' {1..40})git push" "$ODD")"
denies $'x=$((1<<2))\ngit push' "$ODD"
denies $'((x = 1<<2))\ngit push' "$ODD"
denies $'echo "$((1<<2))"\ngit push' "$ODD"
denies '((cd /; true) ); git push' "$ODD"
denies "git log --format=\$'it\\'s'; git push" "$ODD"
denies 'env -u FOO git push' "$ODD"
denies "env -C $ODD git push"
denies 'sudo -u nobody git push' "$ODD"
denies 'timeout -s KILL 5 git push' "$ODD"
denies 'nice -n 5 git push' "$ODD"
denies 'B=main; for B in feature; do git push origin "$B"; done' "$ODD"
passes 'git checkout main && git push origin :old' "$ODD"
denies 'git checkout main && git push origin :old feature' "$ODD"
new_repo notes
NOTES="$TMPROOT/notes"
commit "$NOTES" NOTES.md text
passes 'B=feature; git push origin "$B"' "$NOTES"
passes 'B=feature; git push -u origin "${B}"' "$NOTES"
for cmd in 'git commit -m y && git push' 'git push origin "$(git branch --show-current)"'; do
  reason="$(jq -n --arg c "$cmd" --arg d "$NOTES" '{tool_input: {command: $c}, cwd: $d}' | bash "$GATE" | jq -r '.hookSpecificOutput.permissionDecisionReason')"
  case "$reason" in *"command of its own"*"docs-only"*"is enough"*"$VERIFY"*) ok "reason offers the separate push first: $cmd" ;; *) bad "reason: $reason" ;; esac
done

echo "=== T12: verify warns before the build, and shows git's error ==="
echo x > "$ODD/stray.kt"
FAKE_BUILD='echo BUILDING' verify "$ODD"
check "warning precedes the build" differs "$(grep -oE 'differs|BUILDING' "$TMPROOT/verify.out" | head -1)"
rm "$ODD/stray.kt"
git init -q "$ODD/nested"
verify "$ODD"; check "unhashable tree fails" 2 $?
grep -q "nested" "$TMPROOT/verify.out" && ok "shows git's error" || bad "output: $(cat "$TMPROOT/verify.out")"
rm -rf "$ODD/nested"

echo ""
echo "PASS=$PASS FAIL=$FAIL"
[[ "$FAIL" -eq 0 ]]
