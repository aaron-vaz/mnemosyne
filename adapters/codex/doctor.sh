#!/usr/bin/env bash
# Health check for the Codex setup. Prints OK/WARN/FAIL/SKIPPED lines, exits 1 only on FAIL.
#   doctor.sh [--home DIR]
# Offline checks run without codex; codex-dependent ones are marked SKIPPED. Config values are never printed.
set -euo pipefail

HERE=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
ROOT=$(cd -P "$HERE/../.." && pwd -P)
# shellcheck source=cdx-lib.sh
source "$HERE/cdx-lib.sh"

HOME_OVERRIDE=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --home) HOME_OVERRIDE="${2:?--home needs a dir}"; shift ;;
    -h|--help) sed -n '2,4p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "doctor.sh: unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

# Resolved before HOME changes: a pyenv shim stops working under another HOME.
PY=$(codex_python) || PY=""
if [[ -n "$PY" ]]; then
  PY=$("$PY" -I -c 'import sys; print(sys.executable)')
  export CDX_PYTHON="$PY"
fi
if [[ -n "$HOME_OVERRIDE" ]]; then
  export HOME="$HOME_OVERRIDE"
  export CODEX_HOME="$HOME/.codex"
  export MNEMOSYNE_CODEX_STATE="$HOME/.config/mnemosyne/state/codex"
fi
CH=$(_cdx_codex_home)
STATE=$(_cdx_state)
OUT="$STATE/out"
SKILLS="$HOME/.agents/skills"
SWITCH="$HERE/install.sh --replace-generated"

FAILS=0
ok() { printf 'OK      %s\n' "$*"; }
warn() { printf 'WARN    %s\n' "$*"; }
fail() { printf 'FAIL    %s\n' "$*"; FAILS=$((FAILS + 1)); }
skipped() { printf 'SKIPPED %s\n' "$*"; }
report_lines() {
  local level message
  while IFS=' ' read -r level message; do
    case "$level" in
      OK) ok "$message" ;;
      WARN) warn "$message" ;;
      FAIL) fail "$message" ;;
    esac
  done <<<"$1"
}

check_codex() {
  local out
  if ! command -v codex >/dev/null 2>&1; then
    fail "codex not on PATH (npm i -g @openai/codex)"
    skipped "codex login status, features list, mcp list (codex not on PATH)"
    return 0
  fi
  HAVE_CODEX=1
  ok "codex on PATH ($(command -v codex))"
  if codex login status >/dev/null 2>&1; then ok "codex login status"
  else warn "codex login status failed (run: codex login)"; fi
  if out=$(codex features list 2>&1); then
    if grep -Eq '^hooks[[:space:]].*(true|enabled)' <<<"$out"; then ok "feature hooks enabled"
    else warn "feature hooks not shown as enabled in 'codex features list'"; fi
  else warn "codex features list failed"; fi
  if out=$(codex mcp list 2>&1); then
    if [[ "$out" == *"No MCP servers configured"* ]]; then warn "codex mcp list: no MCP servers configured"
    else ok "codex mcp list completed (authentication not verified)"; fi
  else warn "codex mcp list failed"; fi
}

check_link() {
  local target="$1" dst="$2"
  if [[ -L "$dst" ]]; then
    if [[ "$(readlink "$dst")" != "$target" ]]; then warn "$dst points elsewhere, not at $target"
    elif [[ -e "$dst" ]]; then ok "linked $dst"
    else fail "dangling link $dst -> $target"; fi
  elif [[ -e "$dst" ]]; then warn "$dst is a regular file or directory, not the link to $target"
  else fail "missing link $dst (run $HERE/install.sh)"; fi
}

# The hooks and the forbidding rules are the guards, so anything else in their place fails.
check_guard_link() {
  local target="$1" dst="$2"
  if [[ "$dst" -ef "$target" ]]; then ok "linked $dst"
  elif [[ -L "$dst" && "$(readlink "$dst")" == "$target" ]]; then fail "dangling link $dst -> $target"
  elif [[ -L "$dst" || -e "$dst" ]]; then
    fail "$dst is not the link to $target, so the guards do not run (move it away, then run $HERE/install.sh)"
  else fail "missing link $dst (run $HERE/install.sh)"; fi
}

# Before the switch a guard may be missing or an old generated link; a foreign one still fails.
check_unswitched_guard() {
  local target="$1" dst="$2"
  [[ -L "$dst" || -e "$dst" ]] || return 0
  ! _cdx_old_generated_link "$dst" "$STATE" || return 0
  [[ ! -L "$dst" || "$(readlink "$dst")" != "$target" ]] || return 0
  [[ ! "$dst" -ef "$target" ]] || return 0
  fail "$dst is not ours, so the guards do not run (move it away, then run: $SWITCH)"
}

excluded() {
  local file
  for file in "$HOME"/.config/mnemosyne/overlays/*/adapters/claude/exclude \
    "$HOME"/.config/mnemosyne/overlays/*/adapters/codex/exclude; do
    [[ -f "$file" ]] || continue
    sed 's/#.*//; s/^[[:space:]]*//; s/[[:space:]]*$//' "$file" | grep -qxF -- "$1" && return 0
  done
  return 1
}

# The repo's own skills: tracked ones in a git clone, so that a local skill is not reported as missing.
own_skills() {
  local dir
  if [[ -e "$ROOT/.git" ]]; then
    git -C "$ROOT" ls-files -- ':(glob)skills/*/SKILL.md' | sed 's|^skills/||; s|/SKILL\.md$||'
    return 0
  fi
  for dir in "$ROOT"/skills/*; do
    [[ -f "$dir/SKILL.md" && ! -L "$dir" ]] && basename "$dir"
  done
  return 0
}

is_own_skill() {
  own_skills | grep -qxF -- "$1" && ! excluded "skills/$1"
}

check_own_skills() {
  local name
  while IFS= read -r name; do
    [[ -n "$name" ]] || continue
    excluded "skills/$name" || check_link "$ROOT/skills/$name" "$SKILLS/$name"
  done < <(own_skills)
}

count_old_links() {
  local link count=0
  for link in "$CH"/* "$CH"/rules/* "$CH"/agents/* "$SKILLS"/*; do
    if _cdx_old_generated_link "$link" "$STATE"; then count=$((count + 1)); fi
  done
  printf '%s\n' "$count"
}

check_install_links() {
  local file name
  for file in AGENTS.md config.toml hooks.json rules/default.rules; do
    [[ -f "$OUT/$file" ]] || fail "missing $OUT/$file (run $HERE/build.sh)"
  done
  check_link "$OUT/AGENTS.md" "$CH/AGENTS.md"
  check_guard_link "$OUT/hooks.json" "$CH/hooks.json"
  check_guard_link "$OUT/rules/default.rules" "$CH/rules/mnemosyne.rules"
  for file in "$OUT"/agents/*.toml; do
    [[ -f "$file" ]] || continue
    check_link "$file" "$CH/agents/$(basename "$file")"
  done
  for file in "$OUT"/agents-skills/*; do
    [[ -e "$file" || -L "$file" ]] || continue
    name=$(basename "$file")
    # install.sh links the repo's own skill when both have the name.
    ! is_own_skill "$name" || continue
    check_link "$file" "$SKILLS/$name"
  done
  check_own_skills
}

# The top-level .decision via jq, else the last decision seen (nested rule matches carry their own).
exec_decision() {
  local raw decision
  raw=$(cat)
  if command -v jq >/dev/null 2>&1 && decision=$(jq -r '.decision // empty' <<<"$raw" 2>/dev/null); then
    printf '%s\n' "$decision"
    return
  fi
  sed -nE 's/.*"?decision"?[[:space:]]*[:=][[:space:]]*"?([a-z]+)"?.*/\1/p' <<<"$raw" | tail -n1
}

allow_sample_words() {
  "$PY" -I - "$1" <<'PY'
import ast
import sys
from pathlib import Path

for node in ast.parse(Path(sys.argv[1]).read_text()).body:
    if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
        continue
    call = node.value
    if not isinstance(call.func, ast.Name) or call.func.id != "prefix_rule":
        continue
    fields = {kw.arg: ast.literal_eval(kw.value) for kw in call.keywords}
    pattern = fields.get("pattern", [])
    if fields.get("decision") != "allow" or not pattern:
        continue
    if all(isinstance(token, str) and token and "\n" not in token for token in pattern):
        print("\n".join(pattern))
        break
PY
}

decides() {
  local want="$1" res
  shift
  res=$(codex execpolicy check --pretty --rules "$OUT/rules/default.rules" -- "$@" 2>&1) || return 1
  [[ "$(exec_decision <<<"$res")" == "$want" ]]
}

check_execpolicy() {
  local rules="$OUT/rules/default.rules" deny="${CDX_DOCTOR_DENY:-sudo true}" sample="" token
  local deny_words=() allow_words=()
  if [[ $HAVE_CODEX -eq 0 ]]; then skipped "codex execpolicy check (codex not on PATH)"; return 0; fi
  if [[ ! -f "$rules" ]]; then fail "no $rules to run execpolicy against"; return 0; fi
  read -r -a deny_words <<<"$deny"
  if decides forbidden "${deny_words[@]}"; then ok "execpolicy: '$deny' -> forbidden"
  else fail "execpolicy: '$deny' was not forbidden"; fi

  if [[ -n "${CDX_DOCTOR_ALLOW:-}" ]]; then
    read -r -a allow_words <<<"$CDX_DOCTOR_ALLOW"
  elif sample=$(allow_sample_words "$rules" 2>/dev/null); then
    while IFS= read -r token; do
      [[ -z "$token" ]] || allow_words+=("$token")
    done <<<"$sample"
  else
    warn "execpolicy: could not read allow samples from $rules"
  fi
  if [[ ${#allow_words[@]} -eq 0 ]]; then
    skipped "execpolicy allow check (no selectable allow prefix rule; set CDX_DOCTOR_ALLOW to test a command)"
  elif decides allow "${allow_words[@]}"; then ok "execpolicy: '${allow_words[*]}' -> allow"
  else fail "execpolicy: '${allow_words[*]}' was not allowed"; fi
}

check_build() {
  local build="${CDX_BUILD_SH:-$HERE/build.sh}" code=0 out
  if [[ ! -x "$build" ]]; then fail "build.sh not found or not executable"; return 0; fi
  out=$("$build" --check 2>&1) || code=$?
  case "$code" in
    0) ok "$OUT is up to date (build.sh --check)" ;;
    3) warn "build.sh --check found no Python with tomllib" ;;
    *)
      # build.sh exits 1 for a stale render and for a failed build.
      if [[ "$out" == *"codex config stale"* ]]; then warn "$OUT is stale against the sources: run $HERE/build.sh"
      else fail "build.sh --check failed (run $build --check to see why)"; fi
      ;;
  esac
}

compare_configs() {
  "$PY" -I - "$1" "$2" "$3" <<'PY'
import sys
import tomllib


def load(name):
    try:
        with open(name, "rb") as stream:
            return tomllib.load(stream)
    except (OSError, ValueError) as error:
        print(f"FAIL cannot parse {name} ({type(error).__name__})")
        raise SystemExit(0)


def report(good, label, problem="differs from the generated config"):
    print(f"OK active {label} matches" if good else f"FAIL active {label} {problem}")


def table(config, *keys):
    for key in keys:
        config = config.get(key, {}) if isinstance(config, dict) else {}
    return config if isinstance(config, dict) else {}


active = load(sys.argv[1])
print("OK config.toml parses")
expected = load(sys.argv[2])

size = int(sys.argv[3])
if size > active.get("project_doc_max_bytes", 32768):
    print(f"WARN global AGENTS.md: {size} bytes, over project_doc_max_bytes")
else:
    print(f"OK global AGENTS.md: {size} bytes")

profile = expected.get("default_permissions")
if profile:
    report(active.get("default_permissions") == profile, "default_permissions")
    for key in ("sandbox_mode", "sandbox_workspace_write"):
        if key in active:
            print(f"FAIL active legacy {key} overrides named permissions; remove it")
    report(table(active, "permissions", profile) == table(expected, "permissions", profile), f"permissions.{profile}")

cache = table(expected, "shell_environment_policy", "set").get("KB_CACHE_DIR")
if cache:
    report(table(active, "shell_environment_policy", "set").get("KB_CACHE_DIR") == cache, "KB_CACHE_DIR")

for section, keys in (
    ("features", tuple(table(expected, "features"))),
    ("agents", ("enabled", "default_subagent_model", "default_subagent_reasoning_effort")),
):
    for key in keys:
        if key in table(expected, section):
            report(table(active, section).get(key) == table(expected, section)[key], f"{section}.{key}")

servers = table(active, "mcp_servers")
for name, config in table(expected, "mcp_servers").items():
    if config.get("enabled", True) is False:
        continue
    if name not in servers:
        print(f"FAIL MCP server {name} missing from the active config")
    elif servers[name].get("enabled", True) is False:
        print(f"WARN MCP server {name} explicitly disabled in the active config")
    else:
        print(f"OK MCP server {name} configured (authentication not verified)")
PY
}

check_config() {
  local size=0 result
  if [[ ! -f "$CH/config.toml" ]]; then fail "config.toml missing at $CH/config.toml"; return 0; fi
  if [[ ! -f "$OUT/config.toml" ]]; then skipped "config comparison (no $OUT/config.toml)"; return 0; fi
  [[ ! -e "$CH/AGENTS.md" ]] || size=$(wc -c <"$CH/AGENTS.md" | tr -d '[:space:]')
  if result=$(compare_configs "$CH/config.toml" "$OUT/config.toml" "$size" 2>/dev/null); then
    report_lines "$result"
  else
    fail "could not compare the active and generated configs"
  fi
}

PROBE_DIR=""
PROBES=()
cleanup() {
  [[ ${#PROBES[@]} -eq 0 ]] || rm -f "${PROBES[@]}"
  [[ -z "$PROBE_DIR" ]] || rm -rf "$PROBE_DIR"
}
trap cleanup EXIT

# True when a sandboxed command under profile $1 managed to create the file $2.
sandbox_writes() {
  codex sandbox -P "$1" -C "$PROBE_DIR" -- /bin/sh -c ': >"$1"' sh "$2" >/dev/null 2>&1 || true
  [[ -e "$2" ]]
}

check_sandbox() {
  local profile name
  if [[ $HAVE_CODEX -eq 0 || ! -f "$OUT/config.toml" ]]; then
    skipped "sandbox check (needs codex and $OUT/config.toml)"
    return 0
  fi
  profile=$("$PY" -I -c 'import sys, tomllib; print(tomllib.load(open(sys.argv[1], "rb")).get("default_permissions", ""))' \
    "$OUT/config.toml" 2>/dev/null) || profile=""
  if [[ -z "$profile" ]]; then skipped "sandbox check (no default_permissions in $OUT/config.toml)"; return 0; fi
  if [[ ! -d "$STATE/kb-cache" ]]; then fail "missing $STATE/kb-cache (run $HERE/install.sh)"; return 0; fi
  PROBE_DIR=$(mktemp -d)
  name=".cdx-doctor-probe.$$.$RANDOM"
  PROBES=("$STATE/kb-cache/$name" "$ROOT/adapters/$name")
  # This write goes first: if the sandbox cannot run at all, a blocked write proves nothing.
  if ! sandbox_writes "$profile" "$STATE/kb-cache/$name"; then
    fail "sandbox: cannot write in $STATE/kb-cache"
    return 0
  fi
  ok "sandbox: $STATE/kb-cache is writable"
  if sandbox_writes "$profile" "$ROOT/adapters/$name"; then
    rm -f "$ROOT/adapters/$name"
    fail "sandbox: $ROOT/adapters is writable, so a session can change its own hooks"
  else
    ok "sandbox: $ROOT/adapters is not writable"
  fi
}

HAVE_CODEX=0
check_codex
command -v jq >/dev/null 2>&1 ||
  fail "jq not on PATH: commands which match the credential guard are blocked and other hooks are skipped (install jq)"

if [[ -e "$CH/AGENTS.override.md" || -L "$CH/AGENTS.override.md" ]]; then
  warn "$CH/AGENTS.override.md exists: Codex reads it instead of AGENTS.md"
fi

if [[ -z "$PY" ]]; then
  fail "no Python 3.11+: cdx will not launch; hooks, rules, agents and config.toml are not installed; the fallback is $HERE/AGENTS.md (set CDX_PYTHON)"
  check_link "$HERE/AGENTS.md" "$CH/AGENTS.md"
  check_own_skills
else
  old=$(count_old_links)
  # A machine that has not switched may have no render yet; that is not a failure.
  rendered=1
  [[ "$old" -eq 0 || -f "$OUT/rules/default.rules" ]] || rendered=0
  if [[ $rendered -eq 1 ]]; then
    check_build
    check_execpolicy
  else
    skipped "build, execpolicy and skills report checks (nothing rendered in $OUT yet)"
  fi
  [[ ! -f "$OUT/hooks.json" ]] || warn "hooks: review and trust them once with /hooks in the Codex TUI (not checkable here)"
  if [[ "$old" -gt 0 ]]; then
    warn "$old old generated links still in place; to switch: $SWITCH"
    check_unswitched_guard "$OUT/hooks.json" "$CH/hooks.json"
    check_unswitched_guard "$OUT/rules/default.rules" "$CH/rules/mnemosyne.rules"
    skipped "link, config and sandbox checks (not switched yet)"
  else
    check_install_links
    check_config
    check_sandbox
  fi
  if [[ $rendered -eq 0 ]]; then
    :
  elif [[ -f "$OUT/skills-report.txt" ]]; then
    ok "skills report: $({ grep -iE 'skill|budget' "$OUT/skills-report.txt" || head -n1 "$OUT/skills-report.txt"; } | head -n3 | tr '\n' ';')"
  else
    warn "no skills-report.txt in $OUT"
  fi
fi

[[ $FAILS -eq 0 ]] || { echo "$FAILS check(s) failed" >&2; exit 1; }
exit 0
