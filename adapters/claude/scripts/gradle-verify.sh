#!/usr/bin/env bash
# Run `./gradlew build` for the repo or worktree of the current directory, one
# build at a time on the machine, and record the content that passed so that
# hooks/gradle-push-gate.sh lets it be pushed.
set -uo pipefail

die() { echo "gradle-verify: $*" >&2; exit 2; }

[[ $# -eq 0 ]] || die "takes no arguments: only a full './gradlew build' is recorded"
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE

HERE="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../hooks/lib/gradle-verify-key.sh
source "$HERE/../hooks/lib/gradle-verify-key.sh"

ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || die "not in a git work tree"
[[ -f "$ROOT/gradlew" ]] || die "no gradlew in $ROOT"

STATE="$(gv_state_dir)"
mkdir -p "$STATE/keys" || die "cannot create $STATE"

# The lock is a kernel lock on fd 9, so it is freed however this process ends.
# Without flock(1) (macOS), perl takes the same lock on the inherited fd.
exec 9>>"$STATE/lock" || die "cannot open $STATE/lock"
if command -v "${GRADLE_VERIFY_FLOCK:-flock}" >/dev/null 2>&1; then
  if ! flock -n 9; then
    echo "gradle-verify: waiting for another verify run" >&2
    flock 9 || die "cannot lock $STATE/lock"
  fi
elif command -v perl >/dev/null 2>&1; then
  perl -MFcntl=:flock -e '
    open(my $lock, ">>&=", 9) or die "$!\n";
    exit 0 if flock($lock, LOCK_EX | LOCK_NB);
    print STDERR "gradle-verify: waiting for another verify run\n";
    flock($lock, LOCK_EX) or die "$!\n";
  ' || die "cannot lock $STATE/lock"
else
  die "needs flock or perl to lock"
fi

warn_if_not_head() {
  [[ "$(gv_key "$ROOT" HEAD)" != "$1" ]] || return 0
  echo "gradle-verify: the content to verify differs from HEAD, so a push of HEAD stays blocked. Commit, ignore or move away:" >&2
  git -C "$ROOT" status --porcelain --untracked-files=all -- . ':(exclude)*.md' ':(exclude,glob)**/graphify-out/**' >&2
}

BEFORE="$(gv_key "$ROOT")" || die "cannot hash the working tree of $ROOT"
warn_if_not_head "$BEFORE"

cd "$ROOT" || die "cannot enter $ROOT"
# 9>&- so that no Gradle daemon inherits the lock.
./gradlew build 9>&- &
BUILD=$!
trap 'kill "$BUILD" 2>/dev/null; wait "$BUILD"; exit 130' INT TERM HUP
wait "$BUILD"
STATUS=$?
trap - INT TERM HUP

if [[ "$STATUS" -ne 0 ]]; then
  echo "gradle-verify: build failed, nothing recorded" >&2
  exit "$STATUS"
fi

AFTER="$(gv_key "$ROOT")" || die "cannot hash the working tree of $ROOT"
[[ "$BEFORE" == "$AFTER" ]] || die "the content changed during the build, nothing recorded: run it again"

printf '%s\n' "$ROOT" > "$STATE/keys/$AFTER" || die "cannot record the result"
echo "gradle-verify: build passed, recorded $AFTER"

warn_if_not_head "$AFTER"
exit 0
