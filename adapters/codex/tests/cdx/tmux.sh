#!/usr/bin/env bash
# Tests cdx against a real tmux on a socket of its own, with a stub codex. Skips without tmux.
set -uo pipefail

HERE=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
CODEX_SRC=$(cd -P "$HERE/../.." && pwd -P)
# shellcheck source=../../find-python.sh
source "$CODEX_SRC/find-python.sh"
REAL_TMUX=$(command -v tmux) || { echo "SKIP real tmux: tmux is not installed"; exit 0; }
PY=$(codex_python) || { echo "FAIL no Python with tomllib"; exit 1; }
PY=$("$PY" -I -c 'import sys; print(sys.executable)')

# A short path: a unix socket name has a length limit of about 100 bytes.
TMP=$(cd -P "$(mktemp -d /tmp/cdxt.XXXXXX)" && pwd -P)
SOCK=""
PTYS=()
stop_server() {
  [[ -z "$SOCK" ]] || "$REAL_TMUX" -S "$SOCK" kill-server >/dev/null 2>&1
  [[ ${#PTYS[@]} -eq 0 ]] || wait "${PTYS[@]}" 2>/dev/null
  PTYS=()
  SOCK=""
}
trap 'stop_server; rm -rf "$TMP"' EXIT
unset TMUX TMUX_PANE TMUX_TMPDIR CODEX_HOME XDG_STATE_HOME MNEMOSYNE_CODEX_STATE MNEMOSYNE_HOME CDX_MODEL \
  CDX_EFFORT CDX_COMPACT_WINDOW CDX_STARTUP_FILE CDX_ALLOW_UNSANDBOXED

PASS=0 FAIL=0
check() {
  local name="$1"; shift
  if "$@" >/dev/null 2>&1; then PASS=$((PASS + 1)); echo "PASS tmux $SH_NAME: $name"
  else FAIL=$((FAIL + 1)); echo "FAIL tmux $SH_NAME: $name"; fi
}
wait_for() {
  local tries=0
  until "$@" >/dev/null 2>&1; do
    tries=$((tries + 1))
    [[ $tries -lt 100 ]] || return 1
    sleep 0.2
  done
}

# Runs argv[3:] on a pseudo terminal, and answers the first "> " prompt with argv[2] when it is not empty.
cat >"$TMP/pty.py" <<'PY'
import os
import pty
import select
import signal
import sys
import time

log, answer, argv = sys.argv[1], sys.argv[2], sys.argv[3:]
pid, fd = pty.fork()
if pid == 0:
    os.execvp(argv[0], argv)
seen, deadline = b"", time.time() + 90
with open(log, "wb") as out:
    while time.time() < deadline:
        if not select.select([fd], [], [], 0.2)[0]:
            continue
        try:
            data = os.read(fd, 4096)
        except OSError:
            break
        if not data:
            break
        out.write(data)
        out.flush()
        seen += data
        if answer and b"> " in seen:
            os.write(fd, answer.encode())
            answer = ""
    else:
        os.kill(pid, signal.SIGKILL)
os.waitpid(pid, 0)
PY

t() { "$REAL_TMUX" -S "$SOCK" "$@"; }
sessions() { t list-sessions -F '#{session_name}'; }
has_session() { sessions | grep -qE -- "$1"; }
session_count() { sessions | wc -l | tr -d '[:space:]'; }
client_on() { t list-clients -F '#{session_name}' | grep -qE -- "$1"; }
spend_installed() {
  local id command
  id=$(t list-sessions -F '#{session_id} #{session_name}' | awk -v name="$1" '$2 ~ name {print $1; exit}')
  command=$(t show-options -qv -t "$id" @cdx-spend-command)
  [[ "$command" == *--render* && "$(t show-options -Av -t "$id" status-right)" == *"$command"* ]]
}
# True when one codex start got exactly the NUL-delimited arguments in file $1.
codex_got() {
  local file
  for file in "$LOGD"/argv.*; do
    ! cmp -s "$1" "$file" || return 0
  done
  return 1
}
codex_saw() { grep -qsF -- "$1" "$LOGD"/argv.*; }
# The stub codex files its prompt and its request variable under the tmux session it started in.
started() { compgen -G "$LOGD/$1.argv" &&  compgen -G "$LOGD/$1.env"; }
request_of() { cat "$LOGD"/$1.env; }
# Runs the rename command of the prompt that session $1 got, with slug $2, in the environment of
# the session that started as $3, as a model does that follows its transcript.
rename_as() {
  local line
  line=$(tr '\0' '\n' <"$(compgen -G "$LOGD/$1.argv")" | grep -F "rename-request" | grep -F "echo 'feature-slug-here'")
  CDX_RENAME_REQUEST=$(request_of "${3:-$1}") /bin/sh -c "${line/feature-slug-here/$2}"
}

# Runs a cdx call in a new window of the session the client shows, so TMUX is set as in real use.
nested() {
  local call="$1" input="${2:-}"
  cat >"$TMP/nested.sh" <<EOF
cd '$PROJ' || exit 1
source '$CODEX_SRC/cdx-lib.sh'
printf '%s' '$input' | { $call; } >'$LOGD/nested.out' 2>&1
EOF
  t new-window -t "$(t list-clients -F '#{session_id}' | head -n1):" "$SHELL_BIN $SHELL_FLAGS '$TMP/nested.sh'"
}

outside() {
  local answer="$1" call="$2"
  (cd "$PROJ" && exec "$PY" -I "$TMP/pty.py" "$LOGD/pty.log" "$answer" \
    "$SHELL_BIN" $SHELL_FLAGS -c "source '$CODEX_SRC/cdx-lib.sh'; $call") &
  PTYS+=("$!")
}

suite() {
  local root="$TMP/$SH_NAME" state bin
  PROJ="$root/myproj" LOGD="$root/log" bin="$root/bin"
  local fix="$root/clone/adapters/codex" home="$root/home"
  state="$home/.config/mnemosyne/state/codex"
  mkdir -p "$PROJ" "$LOGD" "$bin" "$fix" "$home/.codex" "$root/clone/adapters/claude/startup"
  echo 'default_permissions = "claude-parity"' >"$home/.codex/config.toml"
  cp "$CODEX_SRC/../claude/startup/session-start.md" "$root/clone/adapters/claude/startup/"
  cp "$CODEX_SRC/monthly-spend.py" "$fix/"
  printf '#!/bin/sh\nexit 0\n' >"$fix/install.sh"
  SOCK="$root/s"
  printf '#!/bin/sh\nexec "%s" -S "%s" -f /dev/null "$@"\n' "$REAL_TMUX" "$SOCK" >"$bin/tmux"
  cat >"$bin/codex" <<EOF
#!/bin/sh
[ "\${1:-}" != update ] || exit 0
printf '%s\\0' "\$@" >"\$(mktemp '$LOGD/argv.XXXXXX')"
name=\$(tmux display-message -p -t "\$TMUX_PANE" '#{session_name}')
printf '%s\\0' "\$@" >"$LOGD/\$name.argv"
printf '%s' "\${CDX_RENAME_REQUEST:-}" >"$LOGD/\$name.env"
exec sleep 120
EOF
  # The spend status must not reach a real ccusage.
  printf '#!/bin/sh\nexit 1\n' >"$bin/ccusage"
  chmod +x "$fix/install.sh" "$bin/tmux" "$bin/codex" "$bin/ccusage"

  # The tmux server keeps the environment of its first client, which is the cdx call below.
  export HOME="$home" PATH="$bin:/usr/bin:/bin" SHELL=/bin/sh TERM=xterm-256color
  export CDX_CODEX_DIR="$fix" CDX_PYTHON="$PY" CDX_NO_UPDATE=1

  outside "" "cdx -n alpha"
  check "new: a session starts" wait_for has_session '^cdx-myproj-alpha-[0-9]{4}$'
  check "new: codex gets the startup prompt" wait_for codex_saw "# Session Startup"
  check "spend status is set on the session" wait_for spend_installed '^cdx-myproj-alpha-'
  check "new: the client is attached" wait_for client_on '^cdx-myproj-alpha-'

  check "rename: the session is up" wait_for started 'cdx-myproj-alpha-*'
  rename_as 'cdx-myproj-alpha-*' renamed
  check "rename: the watcher renames the session" wait_for has_session '^cdx-renamed$'

  printf 'say "hi" and '\''bye'\'' for $HOME `x`\nsecond line;' >"$TMP/prompt"
  printf '%s\0' "$(cat "$TMP/prompt")" >"$root/expected"
  nested "cdx \"\$(cat '$TMP/prompt')\""
  check "nested: codex gets the prompt unchanged" wait_for codex_got "$root/expected"
  check "nested: the client switches to the new session" wait_for client_on '^cdx-myproj-[0-9]{4}$'
  check "nested: spend status is set" wait_for spend_installed '^cdx-myproj-[0-9]'

  # Unescaped, tmux would run everything after "a;" as a command of its own.
  printf '%s\0' 'a;' new-window "touch $root/INJECTED" >"$root/expected"
  nested "cdx -n inj 'a;' new-window 'touch $root/INJECTED'"
  check "separator: codex gets every argument unchanged" wait_for codex_got "$root/expected"
  check "separator: no argument ran as a tmux command" test ! -e "$root/INJECTED"

  t new-session -d -s holder 'sleep 120'
  t switch-client -c "$(t list-clients -F '#{client_name}' | head -n1)" -t =holder
  local before
  before=$(session_count)
  nested "cdx" '\n'
  check "attach inside tmux: the client switches to this directory's session" wait_for client_on '^cdx-'
  check "attach inside tmux: it asks first" grep -qF "already running" "$LOGD/nested.out"
  check "attach inside tmux: no new session" test "$(session_count)" = "$before"

  local client
  while IFS= read -r client; do
    t detach-client -t "$client"
  done < <(t list-clients -F '#{client_name}')
  wait "${PTYS[@]}" 2>/dev/null
  PTYS=()
  outside $'\n' "cdx"
  check "attach outside tmux: the client attaches" wait_for client_on '^cdx-'
  check "attach outside tmux: it asks first" grep -qF "already running" "$LOGD/pty.log"
  check "attach outside tmux: no new session" test "$(session_count)" = "$before"
  # The terminal that started alpha is closed by now: its watcher must still be there.
  rename_as 'cdx-myproj-alpha-*' again
  check "attach: the session can still rename itself" wait_for has_session '^cdx-again$'
  stop_server
  parallel_sessions "$root" "$state"
}

# Two live sessions of one directory, then a resume: each renames only itself.
parallel_sessions() {
  local root="$1" state="$2" one two resumed
  SOCK="$root/p"
  rm -f "$LOGD"/*
  printf '#!/bin/sh\nexec "%s" -S "%s" -f /dev/null "$@"\n' "$REAL_TMUX" "$SOCK" >"$root/bin/tmux"

  outside "" "cdx -n one"
  check "parallel: the first session starts" wait_for started 'cdx-myproj-one-*'
  check "parallel: the client is attached" wait_for client_on '^cdx-myproj-one-'
  nested "cdx -n two"
  check "parallel: the second session starts" wait_for started 'cdx-myproj-two-*'
  one=$(request_of 'cdx-myproj-one-*') two=$(request_of 'cdx-myproj-two-*')
  check "parallel: each session has a request file of its own" test -n "$one" -a -n "$two" -a "$one" != "$two"
  rename_as 'cdx-myproj-two-*' second
  check "parallel: the second session takes its name" wait_for has_session '^cdx-second$'
  check "parallel: the first keeps its own" has_session '^cdx-myproj-one-'
  rename_as 'cdx-myproj-one-*' first
  check "parallel: the first session takes its name" wait_for has_session '^cdx-first$'
  check "parallel: the second keeps its name" has_session '^cdx-second$'

  nested "cdx -r"
  check "resume: a session starts" wait_for started 'cdx-myproj-[0-9]*'
  resumed=$(request_of 'cdx-myproj-[0-9]*')
  check "resume: it has a new request file" test -n "$resumed" -a "$resumed" != "$one" -a "$resumed" != "$two"
  # A resumed transcript still holds the path of the launch it began in: here the first session's.
  rename_as 'cdx-myproj-one-*' resumed 'cdx-myproj-[0-9]*'
  check "resume: the resumed session takes the name" wait_for has_session '^cdx-resumed$'
  check "resume: the first session keeps its name" has_session '^cdx-first$'

  t kill-session -t =cdx-second
  echo late >"${two:-$state/session/.rename-request}"
  check "exit: an ended session leaves no request file" wait_for test ! -e "${two:-$state/session/.rename-request}"
  stop_server
  check "exit: no request file is left" wait_for no_requests "$state"
}
no_requests() { ! compgen -G "$1/session/.rename-request*"; }

SHELL_BIN=/bin/bash SHELL_FLAGS="--norc --noprofile" SH_NAME=bash
# The server belongs to the subshell, so the subshell stops it when it is interrupted.
(trap stop_server EXIT; suite; stop_server; echo "$PASS $FAIL" >"$TMP/count")
read -r total_pass total_fail <"$TMP/count"
if command -v zsh >/dev/null 2>&1; then
  SHELL_BIN=$(command -v zsh) SHELL_FLAGS="-f" SH_NAME=zsh
  rm -f "$TMP/count"
  (trap stop_server EXIT; suite; stop_server; echo "$PASS $FAIL" >"$TMP/count")
  read -r pass fail <"$TMP/count" || { pass=0 fail=1; }
  total_pass=$((total_pass + pass)) total_fail=$((total_fail + fail))
fi

echo "cdx tmux: $total_pass passed, $total_fail failed"
[[ $total_fail -eq 0 ]]
