#!/usr/bin/env bash
# Tests for doctor.sh, in a fixture clone with a stub codex and build.sh, against a fake HOME.
set -uo pipefail

HERE=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
CODEX_SRC=$(cd -P "$HERE/../.." && pwd -P)
# shellcheck source=../../find-python.sh
source "$CODEX_SRC/find-python.sh"
PY=$(codex_python) || { echo "FAIL no Python with tomllib"; exit 1; }
PY=$("$PY" -I -c 'import sys; print(sys.executable)')

TMP=$(cd -P "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$TMP"' EXIT
unset CODEX_HOME XDG_STATE_HOME MNEMOSYNE_CODEX_STATE MNEMOSYNE_HOME CDX_DOCTOR_ALLOW CDX_DOCTOR_DENY
PASS=0 FAIL=0

check() {
  local name="$1"; shift
  if "$@" >/dev/null 2>&1; then PASS=$((PASS + 1)); echo "PASS $name"
  else FAIL=$((FAIL + 1)); echo "FAIL $name"; fi
}
has() { grep -qE -- "$1" <<<"$D"; }
hasnt() { ! grep -qE -- "$1" <<<"$D"; }

BASE="$TMP/base"; mkdir -p "$BASE" "$TMP/stub"
for tool in bash sh env cat sed grep head tail tr find dirname basename readlink mkdir mktemp rm wc sort ln jq; do
  ln -s "$(command -v "$tool")" "$BASE/$tool"
done
cat >"$TMP/stub/codex" <<'S'
#!/usr/bin/env bash
case "$1 ${2:-}" in
  "login status") [[ -z "${STUB_LOGIN_FAIL:-}" ]] && echo "Logged in as someone@host" || exit 1 ;;
  "features list") echo "hooks    stable    true" ;;
  "mcp list") echo "docs  enabled  secret-value" ;;
  "execpolicy check")
    case "$*" in
      *"-- sudo"*) echo "{\"decision\":\"${STUB_DENY:-forbidden}\"}" ;;
      *) echo '{"decision":"allow"}' ;;
    esac ;;
  "sandbox -P")
    target="${!#}"
    echo "$*" >>"$STUB_LOG"
    [[ "${STUB_SANDBOX:-ok}" != broken ]] || exit 1
    if [[ "$target" == */kb-cache/* || "${STUB_SANDBOX:-ok}" == open ]]; then : >"$target"; fi ;;
esac
S
cat >"$TMP/stub/build.sh" <<'S'
#!/usr/bin/env bash
[[ "${STUB_BUILD_EXIT:-0}" != 1 ]] || echo "${STUB_BUILD_MSG-codex config stale: run build.sh}" >&2
exit "${STUB_BUILD_EXIT:-0}"
S
chmod +x "$TMP/stub/codex" "$TMP/stub/build.sh"

CONFIG='default_permissions = "claude-parity"
project_doc_max_bytes = 65536
[features]
hooks = true
multi_agent_v2 = true
[agents]
enabled = true
default_subagent_model = "model-a"
[shell_environment_policy.set]
KB_CACHE_DIR = "/secret-value/kb-cache"
[permissions.claude-parity.filesystem]
":root" = "read"
[mcp_servers.docs]
url = "https://docs.example/mcp"'

new_case() {
  CASE=$((${CASE:-0} + 1))
  T="$TMP/$CASE"; H="$T/home"; CLONE="$T/clone"; C="$CLONE/adapters/codex"
  CH="$H/.codex"; STATE="$H/.config/mnemosyne/state/codex"; OUT="$STATE/out"
  mkdir -p "$C" "$CLONE/skills/own" "$CH/rules" "$CH/agents" "$H/.agents/skills" \
    "$OUT/rules" "$OUT/agents" "$OUT/agents-skills/extra" "$STATE/kb-cache"
  cp "$CODEX_SRC/doctor.sh" "$CODEX_SRC/cdx-lib.sh" "$CODEX_SRC/find-python.sh" "$C/"
  echo fallback >"$C/AGENTS.md"
  echo skill >"$CLONE/skills/own/SKILL.md"
  echo "# agents" >"$OUT/AGENTS.md"
  echo '{}' >"$OUT/hooks.json"
  printf 'prefix_rule(pattern=["sudo"], decision="forbidden")\nprefix_rule(pattern=["gh", "pr", "view"], decision="allow")\n' \
    >"$OUT/rules/default.rules"
  echo 'name = "a"' >"$OUT/agents/a.toml"
  echo "1 skill" >"$OUT/skills-report.txt"
  printf '%s\n' "$CONFIG" >"$OUT/config.toml"
  printf '%s\n' "$CONFIG" >"$CH/config.toml"
  ln -s "$OUT/AGENTS.md" "$CH/AGENTS.md"
  ln -s "$OUT/hooks.json" "$CH/hooks.json"
  ln -s "$OUT/rules/default.rules" "$CH/rules/mnemosyne.rules"
  ln -s "$OUT/agents/a.toml" "$CH/agents/a.toml"
  ln -s "$OUT/agents-skills/extra" "$H/.agents/skills/extra"
  ln -s "$CLONE/skills/own" "$H/.agents/skills/own"
}
doc() {
  D=$(PATH="${DPATH:-$TMP/stub:$BASE}" STUB_LOG="$T/sandbox.log" CDX_PYTHON="$PY" \
    CDX_BUILD_SH="$TMP/stub/build.sh" MNEMOSYNE_CODEX_STATE="$T/ignored" CODEX_HOME="$T/ignored" \
    /bin/bash "$C/doctor.sh" --home "$H" 2>&1)
  RC=$?
}
probes() { find "$CLONE" "$STATE" -name '.cdx-doctor-probe*'; }

new_case; doc
check "healthy install exits 0" test "$RC" = 0
check "healthy install has no FAIL" hasnt '^FAIL'
check "rules link checked at mnemosyne.rules" has '^OK +linked .*/rules/mnemosyne\.rules'
check "own skill linked to the clone" has '^OK +linked .*/skills/own'
check "execpolicy uses the generated rules" has "^OK +execpolicy: 'gh pr view' -> allow"
check "profile matches" has '^OK +active permissions.claude-parity matches'
check "sandbox write allowed in kb-cache" has '^OK +sandbox: .*kb-cache is writable'
check "sandbox write blocked in adapters" has '^OK +sandbox: .*adapters is not writable'
check "sandbox uses the generated profile" grep -q '^sandbox -P claude-parity -C ' "$T/sandbox.log"
check "probe files are removed" test -z "$(probes)"
check "no config or command values printed" hasnt 'secret-value|docs\.example|someone@host|model-a|65536'

new_case; STUB_SANDBOX=open doc
check "writable adapters is a FAIL" has '^FAIL +sandbox: .*adapters is writable'
check "writable adapters fails health" test "$RC" = 1
check "unexpected probe is removed" test -z "$(probes)"

new_case; STUB_SANDBOX=broken doc
check "a sandbox that cannot run is a FAIL" has '^FAIL +sandbox: cannot write'
check "a broken sandbox never reports adapters as protected" hasnt 'adapters is not writable'

new_case
sed -e 's/multi_agent_v2 = true/multi_agent_v2 = false/' -e 's/^enabled = true/enabled = false/' \
  -e 's/secret-value/other/' -e 's/":root" = "read"/":root" = "write"/' -e '/mcp_servers/,$d' \
  <<<"$CONFIG" >"$CH/config.toml"
sed '1i\
sandbox_mode = "danger-full-access"' "$CH/config.toml" >"$T/cfg" && cat "$T/cfg" >"$CH/config.toml"
doc
check "drifted config fails health" test "$RC" = 1
check "feature drift" has '^FAIL +active features.multi_agent_v2'
check "agents drift" has '^FAIL +active agents.enabled'
check "cache drift" has '^FAIL +active KB_CACHE_DIR'
check "profile drift" has '^FAIL +active permissions.claude-parity differs'
check "legacy sandbox key" has '^FAIL +active legacy sandbox_mode'
check "missing MCP server" has '^FAIL +MCP server docs missing'
check "drift output prints no values" hasnt 'danger-full-access|other/kb-cache'

new_case; STUB_DENY=allow doc
check "a deny sample that is allowed fails" has "^FAIL +execpolicy: 'sudo true' was not forbidden"

new_case; STUB_BUILD_EXIT=1 STUB_LOGIN_FAIL=1 doc
check "stale out is a WARN" has '^WARN +.*stale'
check "login failure is a WARN" has '^WARN +codex login status'
check "warnings exit 0" test "$RC" = 0

new_case; STUB_BUILD_EXIT=1 STUB_BUILD_MSG="build-hooks: bad overlay file" doc
check "a failing build is a FAIL" has '^FAIL +build\.sh --check failed'
check "a failing build fails health" test "$RC" = 1

new_case
rm "$CH/hooks.json" "$CH/rules/mnemosyne.rules"; echo '{}' >"$CH/hooks.json"; ln -s "$T/mine.rules" "$CH/rules/mnemosyne.rules"
: >"$T/mine.rules"; doc
check "a regular hooks.json is a FAIL" has '^FAIL +.*/hooks\.json is not the link'
check "a foreign rules link is a FAIL" has '^FAIL +.*/mnemosyne\.rules is not the link'

new_case
mkdir -p "$T/nojq"
for tool in "$BASE"/*; do [[ "${tool##*/}" == jq ]] || ln -s "$(readlink "$tool")" "$T/nojq/${tool##*/}"; done
DPATH="$TMP/stub:$T/nojq" doc; unset DPATH
check "missing jq is a FAIL" has '^FAIL +jq not on PATH'
check "missing jq says what the hooks do" has 'commands which match the credential guard are blocked and other hooks are skipped'
check "missing jq fails health" test "$RC" = 1

new_case
echo x >"$CH/AGENTS.override.md"; rm "$CH/rules/mnemosyne.rules" "$H/.agents/skills/own"
doc
check "override file is a WARN" has '^WARN +.*AGENTS\.override\.md'
check "missing rules link is a FAIL" has '^FAIL +missing link .*mnemosyne\.rules'
check "missing own skill is a FAIL" has '^FAIL +missing link .*/skills/own'

new_case
mkdir -p "$H/.config/mnemosyne/overlays/x/adapters/codex"
echo "skills/own # not here" >"$H/.config/mnemosyne/overlays/x/adapters/codex/exclude"
rm "$H/.agents/skills/own"; doc
check "an excluded skill is not required" test "$RC" = 0

new_case
old="$T/old/codex/out"; mkdir -p "$old/rules"; : >"$old/.cdx-generated"
rm "$CH/rules/mnemosyne.rules" "$CH/AGENTS.md"
ln -s "$old/AGENTS.md" "$CH/AGENTS.md"
ln -s "$old/rules/default.rules" "$CH/rules/default.rules"
doc
check "old links are one WARN with the switch command" has '^WARN +2 old generated links.*install\.sh --replace-generated'
check "old links cause no FAIL" hasnt '^FAIL'
rm -rf "$OUT"
doc
check "old links without a render exit 0" test "$RC" = 0
check "old links without a render still name the switch" has '^WARN +2 old generated links'
check "old links without a render skip rendered checks" has '^SKIPPED build, execpolicy'
check "old links without a render give no build advice" hasnt 'build\.sh|skills-report'

new_case
old="$T/old/codex/out"; mkdir -p "$old"; : >"$old/.cdx-generated"
rm "$CH/AGENTS.md" "$CH/hooks.json" "$CH/rules/mnemosyne.rules"
ln -s "$old/AGENTS.md" "$CH/AGENTS.md"
ln -s "$old/hooks.json" "$CH/hooks.json"
doc
check "an old generated hooks link is no FAIL" hasnt '^FAIL'
rm "$CH/hooks.json"; echo '{}' >"$CH/hooks.json"
doc
check "a foreign hooks.json beside old links is a FAIL" has '^FAIL +.*/hooks\.json is not ours'

new_case
mkdir -p "$OUT/agents-skills/own"
doc
check "an own skill wins over a rendered one of the same name" test "$RC" = 0

new_case
mkdir -p "$T/nopy"; DPATH="$TMP/stub:$BASE"
rm "$CH/AGENTS.md"; ln -s "$C/AGENTS.md" "$CH/AGENTS.md"
printf 'codex_python () { return 1; }\n' >"$C/find-python.sh"
doc
check "no Python is a FAIL naming the fallback" has '^FAIL +no Python.*cdx will not launch.*adapters/codex/AGENTS\.md'
check "no Python checks the fallback link" has '^OK +linked .*\.codex/AGENTS\.md'
check "no Python skips generated checks" hasnt 'execpolicy|sandbox:'
check "no Python exits 1" test "$RC" = 1

new_case; DPATH="$BASE"; doc; unset DPATH
check "codex missing is a FAIL" has '^FAIL +codex not on PATH'
check "codex missing skips execpolicy" has '^SKIPPED codex execpolicy'
check "codex missing skips the sandbox check" has '^SKIPPED sandbox check'

echo "doctor: $PASS passed, $FAIL failed"
[[ $FAIL -eq 0 ]]
