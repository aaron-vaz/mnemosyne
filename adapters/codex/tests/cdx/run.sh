#!/usr/bin/env bash
# Tests for cdx-lib.sh and notify.sh, under /bin/bash and zsh. codex, tmux, fzf and git are stubs on a
# closed PATH, so no real tmux server or codex install is ever reached.
set -uo pipefail

HERE=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
CODEX_SRC=$(cd -P "$HERE/../.." && pwd -P)
# shellcheck source=../../find-python.sh
source "$CODEX_SRC/find-python.sh"
PY=$(codex_python) || { echo "FAIL no Python with tomllib"; exit 1; }
PY=$("$PY" -I -c 'import sys; print(sys.executable)')

TMP=$(cd -P "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$TMP"' EXIT
unset CODEX_HOME XDG_STATE_HOME MNEMOSYNE_CODEX_STATE MNEMOSYNE_HOME TMUX CDX_MODEL CDX_EFFORT \
  CDX_COMPACT_WINDOW CDX_NO_UPDATE CDX_STARTUP_FILE CDX_CODEX_DIR
PASS=0 FAIL=0

check() {
  local name="$1"; shift
  if "$@" >/dev/null 2>&1; then PASS=$((PASS + 1)); echo "PASS $SH_NAME: $name"
  else FAIL=$((FAIL + 1)); echo "FAIL $SH_NAME: $name"; fi
}
contains() { grep -qF -- "$2" <<<"$1"; }
matches() { grep -qE -- "$2" <<<"$1"; }
lacks() { ! grep -qF -- "$2" <<<"$1"; }

# A closed PATH: only these system tools, plus the stubs of each case.
BASE="$TMP/base"; mkdir -p "$BASE"
for tool in bash sh env cat sed awk grep head tail cut tr sort find dirname basename date readlink \
  mkdir mktemp rm sleep pwd ln; do
  ln -s "$(command -v "$tool")" "$BASE/$tool"
done

stub() {
  cat >"$1"
  chmod +x "$1"
}
STUBS="$TMP/stubs"; mkdir -p "$STUBS/codex" "$STUBS/tmux" "$STUBS/fzf"
stub "$STUBS/codex/codex" <<'S'
#!/usr/bin/env bash
{ printf '%s|' "$@"; echo; } >>"$LOGD/codex.log"
S
stub "$STUBS/codex/git" <<'S'
#!/usr/bin/env bash
[[ -n "${STUB_BRANCH:-}" ]] && echo "$STUB_BRANCH"
S
stub "$STUBS/tmux/tmux" <<'S'
#!/usr/bin/env bash
{ printf '%s|' "$@"; echo; } >>"$LOGD/tmux.log"
case "$1" in
  has-session) [[ " ${STUB_TMUX_HAS:-} " == *" ${3#=} "* ]] ;;
  display-message) [[ "$4" != =*: ]] || echo '$1' ;;
  show-options) [[ "$*" != *status-right-length* ]] || echo 40 ;;
  list-panes) [[ -z "${STUB_TMUX_PANES:-}" ]] || printf '%s\n' "$STUB_TMUX_PANES" ;;
esac
S
stub "$STUBS/fzf/fzf" <<'S'
#!/usr/bin/env bash
head -n1
S

# Fixture clone: the real library runs, with a stub installer and doctor behind CDX_CODEX_DIR.
FIXROOT="$TMP/clone"; FIX="$FIXROOT/adapters/codex"
mkdir -p "$FIX" "$FIXROOT/adapters/claude/startup"
cp "$CODEX_SRC/../claude/startup/session-start.md" "$FIXROOT/adapters/claude/startup/"
cp "$CODEX_SRC/monthly-spend.py" "$FIX/"
stub "$FIX/install.sh" <<'S'
#!/usr/bin/env bash
echo "install $*" >>"$LOGD/steps.log"
[[ -z "${STUB_INSTALL_FAIL:-}" ]]
S
stub "$FIX/doctor.sh" <<'S'
#!/usr/bin/env bash
echo "doctor $*" >>"$LOGD/steps.log"
S

UUID="0198aaaa-bbbb-cccc-dddd-eeeeffff0001"

new_case() {
  CASE=$((CASE + 1))
  H="$TMP/$SH_NAME-$CASE/home"; LOGD="$TMP/$SH_NAME-$CASE/log"; PROJ="$TMP/$SH_NAME-$CASE/myproj"
  STATE="$H/.config/mnemosyne/state/codex"
  mkdir -p "$H/.codex/rules" "$LOGD" "$PROJ"
  echo 'default_permissions = "claude-parity"' >"$H/.codex/config.toml"
  : >"$LOGD/tmux.log"; : >"$LOGD/codex.log"; : >"$LOGD/steps.log"
  TOOLS="codex tmux fzf"
}
add_session() {
  local dir="$H/.codex/sessions/2026/01/01"
  mkdir -p "$dir"
  printf '{"type":"session_meta","payload":{"id":"%s","cwd":"%s"}}\n{"type":"response_item","payload":{"role":"user","content":[{"type":"input_text","text":"fix the thing"}]}}\n' \
    "$UUID" "$PROJ" >"$dir/rollout-2026-01-01T10-00-00-$UUID.jsonl"
}
add_overlay() {
  mkdir -p "$TMP/$SH_NAME-$CASE/ov-$1/adapters/codex" "$H/.config/mnemosyne/overlays"
  cat >"$TMP/$SH_NAME-$CASE/ov-$1/adapters/codex/cdx.sh"
  ln -s "$TMP/$SH_NAME-$CASE/ov-$1" "$H/.config/mnemosyne/overlays/$1"
}
path_for() {
  local tool dirs=""
  for tool in $TOOLS; do dirs="$dirs$STUBS/$tool:"; done
  printf '%s%s' "$dirs" "$BASE"
}
# in_shell <snippet> <args...>: sources the library in the shell under test, then runs the snippet.
in_shell() {
  local snippet="$1"; shift
  HOME="$H" PATH="$(path_for)" LOGD="$LOGD" CDX_PYTHON="${CASE_PYTHON-$PY}" \
    "$SHELL_BIN" $SHELL_FLAGS -c "source '$CODEX_SRC/cdx-lib.sh'; $snippet" x "$@"
}
run() {
  local input="$1"; shift
  OUT=$(cd "$PROJ" && CDX_CODEX_DIR="$FIX" in_shell 'cdx "$@"' "$@" <<<"$input" 2>&1)
  RC=$?
}
tm() { cat "$LOGD/tmux.log"; }
cx() { cat "$LOGD/codex.log"; }
steps() { cat "$LOGD/steps.log"; }

suite() {
  CASE=0

  new_case
  run "" -n
  check "-n names the session cdx-<dir>-HHMM" matches "$(tm)" '^new-session\|-s\|cdx-myproj-[0-9]{4}\|env\|CDX_RENAME_REQUEST=[^|]*\|codex\|'
  check "no model or config overrides by default" lacks "$(tm)" '|-m|'
  check "codex update runs" contains "$(cx)" "update|"
  check "sync runs install.sh --links-only" test "$(steps)" = "install --links-only"
  check "startup prompt is passed" contains "$(tm)" "# Session Startup"
  check "prompt has no ~/.claude/sessions left" lacks "$(tm)" '.claude/sessions'
  request=$(tm | sed -n 's/^new-session|.*|env|CDX_RENAME_REQUEST=\([^|]*\)|.*/\1/p')
  check "the request file is in the state session dir" matches "$request" "^$STATE/session/\.rename-request\.[a-zA-Z0-9]{6}$"
  check "prompt points at the request file" contains "$(tm)" "f=$request; echo 'feature-slug-here' > \"\${CDX_RENAME_REQUEST:-\$f}\""
  check "session dir created" test -d "$STATE/session"
  check "spend status queued with the state dir" contains "$(tm)" "--state $STATE --install-tmux"

  new_case
  STUB_BRANCH=feature/x run "" -n
  check "-n on a branch adds the branch" matches "$(tm)" 'new-session\|-s\|cdx-myproj-feature-x-[0-9]{4}\|'
  run "" -n my.feat
  check "-n <name> uses the explicit name" matches "$(tm)" 'new-session\|-s\|cdx-myproj-my-feat-[0-9]{4}\|'

  new_case
  MNEMOSYNE_CODEX_STATE="$TMP/$SH_NAME-$CASE/st ate & 'q'" run "" -n
  quoted=$(tm | sed -n "s/^f=\(.*\); echo 'feature-slug-here' > .*/\1/p" | head -n1)
  eval "resolved=$quoted"
  check "a state dir with spaces and quotes is shell-quoted" matches "${resolved%??????}" \
    "/st ate & 'q'/session/\\.rename-request\\.$"

  new_case
  CDX_MODEL=foo-model CDX_EFFORT=high CDX_COMPACT_WINDOW=123 CDX_NO_UPDATE=1 run "" fix the bug
  check "model, effort and compact window reach codex" contains "$(tm)" \
    '|codex|-m|foo-model|-c|model_reasoning_effort="high"|-c|model_auto_compact_token_limit=123|fix|the|bug|'
  check "CDX_NO_UPDATE=1 skips codex update" lacks "$(cx)" "update|"

  new_case; add_session
  run "" --pick
  check "--pick resumes the chosen id" contains "$(tm)" "|codex|resume|$UUID|"
  TOOLS="codex tmux"
  : >"$LOGD/tmux.log"
  run "" --pick
  check "--pick without fzf uses codex's picker" contains "$(tm)" "|codex|resume|;|"

  new_case
  run "" --pick
  check "--pick with no sessions resumes --all" contains "$(tm)" "|codex|resume|--all|"

  new_case; add_session
  run ""
  check "no args offers resume --last" contains "$(tm)" "|codex|resume|--last|"
  check "no args session is cdx-<dir>" contains "$(tm)" "new-session|-s|cdx-myproj|"
  : >"$LOGD/tmux.log"
  run "n"
  check "declined resume starts fresh" lacks "$(tm)" "|resume|"

  new_case
  STUB_TMUX_HAS=cdx-myproj run ""
  check "attach uses the exact target" contains "$(tm)" "attach-session|-t|=cdx-myproj|"
  check "list-panes uses the exact target" contains "$(tm)" "list-panes|-t|=cdx-myproj:|"
  check "spend status is installed before attach" test \
    "$(tm | grep -E '^(display-message|attach-session)' | cut -d'|' -f1 | tr '\n' ' ')" = "display-message attach-session "
  new_case
  STUB_TMUX_HAS=myproj STUB_TMUX_PANES="myproj|$PROJ" run ""
  check "a non-cdx session for this dir is ignored" lacks "$(tm)" "attach-session"
  new_case
  STUB_TMUX_HAS=cdx-other STUB_TMUX_PANES="cdx-other|$PROJ/sub" run ""
  check "a cdx session is found by pane path" contains "$(tm)" "attach-session|-t|=cdx-other|"

  new_case; TOOLS="codex fzf"
  run "" fix it
  check "without tmux codex runs directly" contains "$(cx)" "fix|it|"
  check "without tmux exit is 0" test "$RC" = 0
  add_session
  run ""
  check "without tmux resume still offered" contains "$(cx)" "resume|--last|"
  : >"$LOGD/codex.log"
  run "" -n
  check "without tmux -n passes no startup prompt" lacks "$(cx)" "Session Startup"

  new_case
  STUB_INSTALL_FAIL=1 run "" -n
  check "failed sync without hooks or rules refuses" test "$RC" = 1
  check "refusal points to cdx doctor" contains "$OUT" "cdx doctor"
  check "refusal starts no session" lacks "$(tm)" "new-session"
  : >"$H/.codex/hooks.json"
  ln -s "$TMP/nowhere" "$H/.codex/rules/mnemosyne.rules"
  STUB_INSTALL_FAIL=1 run "" -n
  check "failed sync with a dangling rules link refuses" test "$RC" = 1
  rm "$H/.codex/rules/mnemosyne.rules"; : >"$H/.codex/rules/mnemosyne.rules"
  STUB_INSTALL_FAIL=1 run "" -n
  check "failed sync with hooks and rules launches" contains "$(tm)" "new-session"
  check "failed sync warns" contains "$OUT" "WARN install.sh failed"

  new_case
  local old="$TMP/$SH_NAME-$CASE/old/codex/out"
  mkdir -p "$old/rules"; : >"$old/.cdx-generated"; : >"$old/rules/default.rules"; : >"$H/.codex/hooks.json"
  : >"$H/.codex/rules/default.rules"
  STUB_INSTALL_FAIL=1 run "" -n
  check "a user's own default.rules is not accepted" test "$RC" = 1
  rm "$H/.codex/rules/default.rules"; ln -s "$old/rules/default.rules" "$H/.codex/rules/default.rules"
  STUB_INSTALL_FAIL=1 run "" -n
  check "old generated rules link is accepted" test "$RC" = 0
  check "old generated rules link warns with the switch command" contains "$OUT" "--replace-generated"
  run "" -n
  check "successful sync on an old install still warns" contains "$OUT" "--replace-generated"
  rm "$old/rules/default.rules"
  STUB_INSTALL_FAIL=1 run "" -n
  check "dangling old rules link refuses" test "$RC" = 1

  new_case
  add_overlay 10-a <<'S'
cdx_overlay_pre_launch() { read -r line; echo "a:$line" >>"$LOGD/steps.log"; return 1; }
S
  add_overlay 20-b <<'S'
echo "b inherited: $(typeset -f cdx_overlay_pre_launch >/dev/null && echo yes || echo no)" >>"$LOGD/steps.log"
S
  add_overlay 30-c <<'S'
cdx_overlay_pre_launch() { echo "c" >>"$LOGD/steps.log"; }
S
  run "typed" -n
  check "overlay hooks run in name order before the sync, keeping stdin" test "$(steps)" = \
    "$(printf 'a:typed\nb inherited: no\nc\ninstall --links-only')"
  check "failing hook warns and continues" contains "$OUT" "WARN cdx_overlay_pre_launch"

  new_case; TOOLS="tmux"
  add_overlay 10-a <<'S'
cdx_overlay_pre_launch() { echo ran >>"$LOGD/steps.log"; }
cdx_overlay_install_hint() { echo "ask for access first"; }
S
  run "" -n
  check "codex missing exits 1" test "$RC" = 1
  check "codex missing message carries the overlay hint" contains "$OUT" \
    "codex not installed (npm i -g @openai/codex); ask for access first"
  check "codex missing runs no pre-launch hook" test -z "$(steps)"

  new_case
  STUB_TMUX_HAS= TMUX=/x/sock,1,0 run "" -n
  check "inside tmux the session is created detached" matches "$(tm)" '^new-session\|-s\|cdx-myproj-[0-9]{4}\|-d\|env\|CDX_RENAME_REQUEST=[^|]*\|codex\|'
  check "inside tmux the client switches to it" matches "$(tm)" '^switch-client\|-t\|=cdx-myproj-[0-9]{4}\|'

  new_case
  run "" 'fix it;' 'a\;' ';'
  check "a trailing ; is escaped for tmux" contains "$(tm)" '|codex|fix it\;|a\\;|\;|;|run-shell|'

  new_case
  local ov="$TMP/$SH_NAME-$CASE/ov" safe="$PROJ" dir
  mkdir -p "$FIXROOT"/{skills,global,docs,tests,.claude-plugin}/deep "$FIXROOT"/kb/{entries,private,other}/deep \
    "$FIX/deep" "$ov/adapters/codex" "$H/.config/mnemosyne/overlays" "$H/.codex/deep" \
    "$STATE"/{out,session,kb-cache} "$TMP/$SH_NAME-$CASE/codex-home/deep"
  ln -s "$ov" "$H/.config/mnemosyne/overlays/10-a"
  ln -s "$FIXROOT/adapters" "$TMP/$SH_NAME-$CASE/linked"
  for dir in "$FIXROOT"/{adapters,skills,global,docs,tests,.claude-plugin} "$FIXROOT"/{skills,global,docs,tests,.claude-plugin}/deep \
    "$FIX/deep" "$FIXROOT/kb" "$FIXROOT/kb/other/deep" "$TMP/$SH_NAME-$CASE/linked" \
    "$H/.codex" "$H/.codex/deep" "$STATE" "$STATE/out" "$STATE/kb-cache" \
    "$H/.config/mnemosyne/overlays" "$ov" "$ov/adapters/codex"; do
    PROJ="$dir" run "" -n
    check "refuses to start in ${dir#"$TMP/"}" test "$RC" = 1
  done
  CODEX_HOME="$TMP/$SH_NAME-$CASE/codex-home"
  export CODEX_HOME
  PROJ="$CODEX_HOME/deep" run "" -n
  check "refuses to start below a custom CODEX_HOME" test "$RC" = 1
  unset CODEX_HOME
  PROJ="$FIXROOT/docs" CDX_ALLOW_UNSANDBOXED=1 run "" -n
  check "CDX_ALLOW_UNSANDBOXED=1 does not override a protected cwd" test "$RC" = 1
  check "a refusal says where to start" contains "$OUT" "Start from the clone root"
  check "a refusal runs nothing" test -z "$(tm)$(cx)$(steps)"
  for dir in "$FIXROOT" "$FIXROOT"/kb/{entries,private} "$FIXROOT"/kb/{entries,private}/deep "$STATE/session" "$H"; do
    : >"$LOGD/tmux.log"
    PROJ="$dir" run "" -n
    check "starts in ${dir#"$TMP/"}" contains "$(tm)" "new-session"
  done

  : >"$LOGD/tmux.log"; : >"$LOGD/codex.log"; : >"$LOGD/steps.log"
  PROJ="$safe"
  run "" -C "$FIXROOT/docs"
  check "-C <protected> refuses" test "$RC" = 1
  check "-C refusal names the directory" contains "$OUT" "not launching codex in $FIXROOT/docs:"
  run "" --cd "$FIXROOT/skills"
  check "--cd <protected> refuses" test "$RC" = 1
  run "" "--cd=$FIXROOT/global"
  check "--cd=<protected> refuses" test "$RC" = 1
  run "" "-C$FIXROOT/tests"
  check "attached -C<protected> refuses" test "$RC" = 1
  run "" "-C=$FIXROOT/tests"
  check "-C=<protected> refuses" test "$RC" = 1
  run "" -n -C ../ov
  check "a relative -C is resolved against the cwd" test "$RC" = 1
  run "" -C "$safe" resume "--cd=$FIXROOT/docs"
  check "the last -C wins when it is protected" test "$RC" = 1
  CDX_ALLOW_UNSANDBOXED=1 run "" -C "$FIXROOT/docs"
  check "CDX_ALLOW_UNSANDBOXED=1 does not override a protected -C" test "$RC" = 1
  # An earlier start's rename watcher still logs has-session, so only new-session counts for tmux.
  check "a -C refusal starts no session" lacks "$(tm)" "new-session"
  check "a -C refusal runs nothing" test -z "$(cx)$(steps)"
  run "" -C "$FIXROOT/docs" "--cd=$FIXROOT"
  check "the last -C wins when it is allowed" contains "$(tm)" "new-session"
  : >"$LOGD/tmux.log"
  run "" -C "$FIXROOT/kb/entries"
  check "-C <allowed> starts" contains "$(tm)" "new-session"
  : >"$LOGD/tmux.log"
  run "" -- -C "$FIXROOT/docs"
  check "-C after -- is prompt text" contains "$(tm)" "new-session"

  new_case
  rm "$H/.codex/config.toml"
  run "" -n
  check "no config.toml refuses" test "$RC" = 1
  check "no config.toml names the install command" contains "$OUT" "run: $FIXROOT/install.sh"
  check "no config.toml starts no session" lacks "$(tm)" "new-session"
  CDX_ALLOW_UNSANDBOXED=1 run "" -n
  check "CDX_ALLOW_UNSANDBOXED=1 starts anyway" contains "$(tm)" "new-session"
  check "and still warns" contains "$OUT" "WARN no "
  printf '[x]\ndefault_permissions = "claude-parity"\n' >"$H/.codex/config.toml"
  run "" -n
  check "an inactive profile warns" contains "$OUT" "claude-parity sandbox profile is not active"
  check "an inactive profile names the install command" contains "$OUT" "run: $FIXROOT/install.sh"
  echo 'default_permissions = "claude-parity"' >"$H/.codex/config.toml"
  run "" -n
  check "an active profile does not warn" lacks "$OUT" "WARN"

  new_case
  : >"$H/.codex/hooks.json"; : >"$H/.codex/rules/mnemosyne.rules"
  printf 'codex_python () { return 1; }\n' >"$TMP/nopy.sh"
  OUT=$(cd "$PROJ" && CDX_CODEX_DIR="$FIX" in_shell "source '$TMP/nopy.sh'; cdx -n" 2>&1); RC=$?
  check "no Python refuses even with hooks and rules" test "$RC" = 1
  check "no Python is named as the cause" contains "$OUT" "no Python 3.11+"

  new_case
  run "" doctor --home x
  check "doctor passes its args through" test "$(steps)" = "doctor --home x"
  run "" --help
  check "--help prints usage" contains "$OUT" "Usage: cdx"
  check "finds its own directory when sourced" test "$(in_shell '_cdx_dir')" = "$CODEX_SRC"

  if [[ "$SH_NAME" == zsh ]]; then
    new_case
    check "a printing chpwd hook does not corrupt the paths" test "$(HOME="$H" PATH="$(path_for)" "$SHELL_BIN" -f -c \
      "chpwd() { echo noise; }; source '$CODEX_SRC/cdx-lib.sh'; _cdx_dir; echo; _cdx_root" 2>&1 | grep -v '^noise')" = \
      "$(printf '%s\n%s' "$CODEX_SRC" "$(cd -P "$CODEX_SRC/../.." && pwd -P)")"
  fi

  new_case
  check "a replaced cd function does not break the paths" test "$(HOME="$H" PATH="$(path_for)" "$SHELL_BIN" $SHELL_FLAGS -c \
    "cd() { echo 'cd: no match found' >&2; return 1; }; source '$CODEX_SRC/cdx-lib.sh'; _cdx_dir; echo; _cdx_root" 2>&1)" = \
    "$(printf '%s\n%s' "$CODEX_SRC" "$(cd -P "$CODEX_SRC/../.." && pwd -P)")"

  new_case
  STUB_TMUX_HAS=cdx-w1 in_shell '_cdx_start_rename_watcher cdx-w1; echo "$_CDX_RENAME_REQUEST" >"$LOGD/request"'
  request=$(cat "$LOGD/request")
  sleep 1; : >"$request"
  sleep 3
  check "watcher leaves an unwritten request" test -e "$request"
  echo "my slug" >"$request"
  sleep 4
  check "watcher renames via the exact target" contains "$(tm)" "rename-session|-t|=cdx-w1|cdx-my-slug|"
  check "watcher consumes the request" test ! -e "$request"

  new_case
  echo secret >"$LOGD/secret"
  STUB_TMUX_HAS=cdx-w2 in_shell '_cdx_start_rename_watcher cdx-w2; echo "$_CDX_RENAME_REQUEST" >"$LOGD/request"'
  request=$(cat "$LOGD/request")
  sleep 1; ln -s "$LOGD/secret" "$request"
  sleep 4
  check "watcher never follows a linked request" lacks "$(tm)" "rename-session"
}

SHELL_BIN=/bin/bash SHELL_FLAGS="--norc --noprofile" SH_NAME=bash
suite
if command -v zsh >/dev/null 2>&1; then
  SHELL_BIN=$(command -v zsh) SHELL_FLAGS="-f" SH_NAME=zsh
  suite
fi

# notify.sh calls the shared notifier next to it and never fails.
SH_NAME=notify
N="$TMP/notify"; mkdir -p "$N/adapters/codex" "$N/adapters/claude/scripts"
cp "$CODEX_SRC/notify.sh" "$N/adapters/codex/"
stub "$N/adapters/claude/scripts/notify.sh" <<S
#!/usr/bin/env bash
printf '%s|' "\$@" >"$N/args"
exit 1
S
check "exits 0 when the notifier fails" "$N/adapters/codex/notify.sh" '{"type":"x"}'
check "passes fixed arguments, not the payload" test "$(cat "$N/args")" = "Codex||Waiting for input||codex-idle|Glass|"
rm "$N/adapters/claude/scripts/notify.sh"
check "exits 0 without a notifier" "$N/adapters/codex/notify.sh"

SH_NAME=tmux
if bash "$HERE/tmux.sh"; then PASS=$((PASS + 1))
else FAIL=$((FAIL + 1)); echo "FAIL tmux.sh"; fi

echo "cdx: $PASS passed, $FAIL failed"
[[ $FAIL -eq 0 ]]
