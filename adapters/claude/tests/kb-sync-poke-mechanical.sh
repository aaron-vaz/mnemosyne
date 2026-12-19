#!/usr/bin/env bash
# Mechanical tests for kb-sync-poke.sh (SessionStart). Fully isolated: MNEMOSYNE_HOME is a temp root with a fake
# kb/mnemosyne, HOME, XDG_STATE_HOME and KB_EVENTS_LOG are temp too. The real kb/mnemosyne is never run.
set -uo pipefail
PASS=0; FAIL=0
ok()  { echo "PASS: $1"; PASS=$((PASS+1)); }
bad() { echo "FAIL: $1"; FAIL=$((FAIL+1)); }

SELF_DIR="$(cd -P "$(dirname "$0")" && pwd)"
HOOKS_DIR="${CLAUDE_HOOKS_DIR:-$SELF_DIR/../hooks}"
HOOK="$(cd "$HOOKS_DIR" && pwd)/kb-sync-poke.sh"

TMPROOT="$(cd "$(mktemp -d)" && pwd -P)"
STARTED_PIDS=()
cleanup() {
  local pid
  for pid in "${STARTED_PIDS[@]:-}"; do [[ -n "$pid" ]] && kill "$pid" 2>/dev/null; done
  rm -rf "$TMPROOT"
}
trap cleanup EXIT

export HOME="$TMPROOT/home" XDG_STATE_HOME="$TMPROOT/xdg" KB_EVENTS_LOG="$TMPROOT/events.log" FAKE_LOG="$TMPROOT/fake.log"
mkdir -p "$HOME"
unset KB_EVENT_ACTOR KB_SESSION_ID KB_LEARN_CHILD CLAUDECODE KB_EVENTS_TS MNEMOSYNE_SYNC

# new_root NAME BODY: a fake mnemosyne root; the fake wrapper logs its pid and argv, then runs BODY.
new_root() {
  local root="$TMPROOT/$1"
  mkdir -p "$root/kb"
  {
    echo '#!/bin/sh'
    echo 'echo "$$ argv=[$*]" >> "$FAKE_LOG"'
    echo "$2"
  } > "$root/kb/mnemosyne"
  chmod 755 "$root/kb/mnemosyne"
  echo "$root"
}

now_ms() { python3 -c 'import time; print(int(time.time()*1000))'; }
log_has() { [[ -f "$FAKE_LOG" ]] && grep -q "$1" "$FAKE_LOG"; }
wait_for_log() {  # PATTERN SECONDS
  local i
  for ((i = 0; i < $2 * 10; i++)); do
    log_has "$1" && return 0
    sleep 0.1
  done
  return 1
}

# ---- starts sync once, detached, silent, fast
ROOT="$(new_root fast 'sleep 5')"
: > "$FAKE_LOG"
start=$(now_ms)
OUT="$(MNEMOSYNE_HOME="$ROOT" bash "$HOOK" </dev/null 2>"$TMPROOT/err")"
RC=$?
elapsed=$(( $(now_ms) - start ))
echo "measured hook wall time: ${elapsed} ms"
[[ $RC -eq 0 ]] && ok "hook exits 0" || bad "hook exits 0 (rc=$RC)"
[[ $elapsed -lt 1000 ]] && ok "hook returns at once although sync sleeps 5 s (${elapsed} ms)" || bad "hook waited for sync (${elapsed} ms)"
[[ -z "$OUT" ]] && ok "hook prints nothing on stdout" || bad "stdout: $OUT"
[[ ! -s "$TMPROOT/err" ]] && ok "hook writes nothing to stderr" || bad "stderr: $(cat "$TMPROOT/err")"
if wait_for_log "argv=\[sync\]$" 3; then ok "sync started with argv exactly 'sync'"; else bad "sync did not start: $(cat "$FAKE_LOG")"; fi
sync_pid="$(sed -n 's/^\([0-9][0-9]*\) argv=.*/\1/p' "$FAKE_LOG" | head -1)"
STARTED_PIDS+=("$sync_pid")
if [[ -n "$sync_pid" ]] && kill -0 "$sync_pid" 2>/dev/null; then ok "sync outlives the hook"; else bad "sync did not survive the hook"; fi
sleep 0.3
[[ "$(wc -l < "$FAKE_LOG" | tr -d ' ')" -eq 1 ]] && ok "exactly one sync started" || bad "start count: $(cat "$FAKE_LOG")"

# ---- MNEMOSYNE_SYNC=off
: > "$FAKE_LOG"
OUT="$(MNEMOSYNE_SYNC=off MNEMOSYNE_HOME="$ROOT" bash "$HOOK" </dev/null 2>&1)"; RC=$?
sleep 0.5
[[ $RC -eq 0 && -z "$OUT" ]] && ok "MNEMOSYNE_SYNC=off: silent, exit 0" || bad "off: rc=$RC out=$OUT"
[[ ! -s "$FAKE_LOG" ]] && ok "MNEMOSYNE_SYNC=off: nothing started" || bad "off still started: $(cat "$FAKE_LOG")"

# ---- recursion guard
: > "$FAKE_LOG"
OUT="$(KB_LEARN_CHILD=1 MNEMOSYNE_HOME="$ROOT" bash "$HOOK" </dev/null 2>&1)"; RC=$?
sleep 0.5
[[ $RC -eq 0 && -z "$OUT" ]] && ok "KB_LEARN_CHILD set: silent, exit 0" || bad "child guard: rc=$RC out=$OUT"
[[ ! -s "$FAKE_LOG" ]] && ok "KB_LEARN_CHILD set: nothing started" || bad "guard still started: $(cat "$FAKE_LOG")"
OUT="$(KB_LEARN_CHILD= MNEMOSYNE_HOME="$ROOT" bash "$HOOK" </dev/null 2>&1)"; RC=$?
sleep 0.5
[[ $RC -eq 0 && -z "$OUT" && ! -s "$FAKE_LOG" ]] && ok "KB_LEARN_CHILD set but empty counts as set" || bad "empty child variable was ignored"

# ---- missing or unusable wrapper. The hook runs from a copy in a tree without kb/mnemosyne, so the fallback to the
# clone it lives in can never reach the real wrapper.
ORPHAN="$TMPROOT/orphan"
mkdir -p "$ORPHAN/adapters/claude/hooks" "$ORPHAN/kb"
cp "$HOOK" "$ORPHAN/adapters/claude/hooks/kb-sync-poke.sh"
ORPHAN_HOOK="$ORPHAN/adapters/claude/hooks/kb-sync-poke.sh"
EMPTY="$TMPROOT/nowrapper"
mkdir -p "$EMPTY/kb"
: > "$FAKE_LOG"
OUT="$(MNEMOSYNE_HOME="$EMPTY" bash "$ORPHAN_HOOK" </dev/null 2>&1)"; RC=$?
[[ $RC -eq 0 && -z "$OUT" ]] && ok "missing wrapper in MNEMOSYNE_HOME: silent, exit 0" || bad "missing wrapper: rc=$RC out=$OUT"
printf '#!/bin/sh\necho x >> "$FAKE_LOG"\n' > "$EMPTY/kb/mnemosyne"; chmod 644 "$EMPTY/kb/mnemosyne"
OUT="$(MNEMOSYNE_HOME="$EMPTY" bash "$ORPHAN_HOOK" </dev/null 2>&1)"; RC=$?
sleep 0.3
[[ $RC -eq 0 && -z "$OUT" ]] && ! log_has "x" && ok "non-executable wrapper: exit 0, never run" || bad "non-executable wrapper was used"
OUT="$(MNEMOSYNE_HOME= bash "$ORPHAN_HOOK" </dev/null 2>&1)"; RC=$?
[[ $RC -eq 0 && -z "$OUT" ]] && ok "no kb/mnemosyne anywhere: silent, exit 0" || bad "orphan: rc=$RC out=$OUT"

# ---- MNEMOSYNE_HOME unset: the copy resolves its own clone
ROOT_OWN="$TMPROOT/ownclone"
mkdir -p "$ROOT_OWN/adapters/claude/hooks" "$ROOT_OWN/kb"
cp "$HOOK" "$ROOT_OWN/adapters/claude/hooks/kb-sync-poke.sh"
printf '#!/bin/sh\necho "$$ own argv=[$*]" >> "$FAKE_LOG"\n' > "$ROOT_OWN/kb/mnemosyne"; chmod 755 "$ROOT_OWN/kb/mnemosyne"
: > "$FAKE_LOG"
OUT="$(env -u MNEMOSYNE_HOME bash "$ROOT_OWN/adapters/claude/hooks/kb-sync-poke.sh" </dev/null 2>&1)"; RC=$?
[[ $RC -eq 0 && -z "$OUT" ]] && ok "MNEMOSYNE_HOME unset: silent, exit 0" || bad "unset home: rc=$RC out=$OUT"
wait_for_log "own argv=\[sync\]$" 3 && ok "MNEMOSYNE_HOME unset: the clone the hook lives in is used" || bad "own clone not used: $(cat "$FAKE_LOG")"

# ---- closed stdin and stdin JSON
ROOT_Q="$(new_root quick 'true')"
: > "$FAKE_LOG"
OUT="$(MNEMOSYNE_HOME="$ROOT_Q" bash -c 'exec 0<&-; bash "$1"' _ "$HOOK" 2>&1)"; RC=$?
[[ $RC -eq 0 && -z "$OUT" ]] && ok "closed stdin: silent, exit 0" || bad "closed stdin: rc=$RC out=$OUT"
wait_for_log "argv=\[sync\]$" 3 && ok "closed stdin: sync started" || bad "closed stdin: no sync"
BIGJSON="{\"session_id\":\"s\",\"pad\":\"$(head -c 200000 /dev/zero | tr '\0' 'p')\"}"
: > "$FAKE_LOG"
start=$(now_ms)
OUT="$(printf '%s' "$BIGJSON" | MNEMOSYNE_HOME="$ROOT_Q" bash "$HOOK" 2>&1)"; RC=$?
elapsed=$(( $(now_ms) - start ))
[[ $RC -eq 0 && -z "$OUT" && $elapsed -lt 1000 ]] && ok "stdin JSON drained without blocking (${elapsed} ms)" || bad "stdin JSON: rc=$RC out=$OUT ${elapsed} ms"
wait_for_log "argv=\[sync\]$" 3 && ok "stdin JSON: sync started" || bad "stdin JSON: no sync"

# ---- wait for every detached fake before cleanup
for ((i = 0; i < 80; i++)); do
  pgrep -f "$TMPROOT" >/dev/null 2>&1 || break
  sleep 0.1
done

echo
echo "Passed: $PASS  Failed: $FAIL"
[[ $FAIL -eq 0 ]]
