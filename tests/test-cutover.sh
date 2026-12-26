#!/usr/bin/env bash
# Runs cutover.sh and rollback.sh against fake homes built like the old layout.
# Never touches the real HOME; no network.

set -euo pipefail

# Events log off: no child process may write to the real HOME's monitor state.
unset KB_EVENT_ACTOR KB_SESSION_ID KB_LEARN_CHILD CLAUDECODE KB_EVENTS_TS KB_EVENTS_LOG CODEX_HOME CDX_PYTHON "${!MNEMOSYNE_@}"
export KB_EVENTS=off
unset KB_SEMANTIC_PYTHON KB_SEMANTIC_HOME KB_SEMANTIC_CACHE KB_HEALTH_ROOT

ROOT=$(cd "$(dirname "$0")/.." && pwd -P)
PASS=0
FAIL=0
TMP=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$TMP"' EXIT

# macOS's system gitconfig sets credential.helper=osxkeychain, which pops dialogs under a fake HOME
export GIT_CONFIG_NOSYSTEM=1
mkdir -p "$TMP/githome"

pass () { PASS=$((PASS + 1)); echo "  PASS: $1"; }
fail () { FAIL=$((FAIL + 1)); echo "  FAIL: $1"; }
check () { # description, command...
  local desc="$1"; shift
  if "$@" >/dev/null 2>&1; then pass "$desc"; else fail "$desc"; fi
}
same () { # description, expected, actual
  if [[ "$2" == "$3" ]]; then pass "$1"; else fail "$1"; diff <(echo "$2") <(echo "$3") | head -10 | sed 's/^/      /' || true; fi
}
git_t () { HOME="$TMP/githome" git -c user.name=t -c user.email=t@example.invalid "$@"; }
file_mode () { stat -c %a "$1" 2>/dev/null || stat -f %Lp "$1"; }

# shellcheck source=/dev/null
source "$ROOT/adapters/codex/find-python.sh"
PY=$(codex_python) || { echo 'FAIL: no Python with tomllib'; exit 1; }
# Every candidate of find-python.sh refuses the tomllib probe and runs everything else.
mkdir -p "$TMP/nopy"
for name in python3 python3.11 python3.12 python3.13 python3.14; do
  printf '#!/bin/sh\ncase "$*" in *"import tomllib"*) exit 1 ;; esac\nexec "%s" "$@"\n' "$PY" >"$TMP/nopy/$name"
  chmod +x "$TMP/nopy/$name"
done

echo '== bash -n'
for s in cutover.sh rollback.sh tests/test-cutover.sh; do
  check "bash -n $s" bash -n "$ROOT/$s"
done
if command -v shellcheck >/dev/null 2>&1; then
  check 'shellcheck' shellcheck "$ROOT/cutover.sh" "$ROOT/rollback.sh" "$ROOT/tests/test-cutover.sh"
else
  echo '  shellcheck not installed, skipped'
fi

# The staging repo may have no commit yet: clone from a committed throwaway copy.
SRC="$TMP/src"
mkdir -p "$SRC"
rsync -a --exclude .git --exclude 'kb/index.*' --exclude __pycache__ "$ROOT/" "$SRC/"
git_t -C "$SRC" init -q
git_t -C "$SRC" add -A
git_t -C "$SRC" commit -q -m 'throwaway copy for the cutover test'

tree_list () { # listing of a tree: names and link targets, without .git internals and generated files
  (cd "$1" && find . -name .git -prune -o -name __pycache__ -prune -o ! -name 'index.*' -print | sort | while IFS= read -r p; do
    if [[ -L "$p" ]]; then echo "$p -> $(readlink "$p")"; else echo "$p"; fi
  done)
}
links_list () { # path -> target of every harness link
  local h="$1" d
  {
    for d in "$h/.claude" "$h/.codex" "$h/.opencode" "$h/.config/opencode"; do
      if [[ -d "$d" ]]; then find "$d" -maxdepth 1 -type l; fi
    done
    for d in "$h/.config/opencode/plugins" "$h/.config/opencode/skills"; do
      if [[ -d "$d" && ! -L "$d" ]]; then find "$d" -maxdepth 1 -type l; fi
    done
    if [[ -L "$h/.mcp.json" ]]; then echo "$h/.mcp.json"; fi
  } | sort | while IFS= read -r p; do echo "$p -> $(readlink "$p")"; done
}

build_world () { # home, dotfiles dir
  local h="$1" dot="$2" e f d
  mkdir -p "$dot/claude" "$dot/opencode" "$h/.agents/kb" "$h/.agents/skills" "$h/.claude" "$h/.opencode" "$h/.config/opencode"
  rsync -a --exclude 'index.*' --exclude __pycache__ "$ROOT/kb/" "$dot/kb/"
  rsync -a "$ROOT/adapters/claude/" "$dot/claude/.claude/"
  cp "$ROOT/global/AGENTS.md" "$ROOT/global/persona.md" "$dot/claude/.claude/"
  rsync -a "$ROOT/skills/" "$dot/claude/.claude/skills/"
  echo 'old' > "$dot/claude/.claude/.gitignore"
  rsync -a "$ROOT/adapters/opencode/" "$dot/opencode/.opencode/"

  # old ~/.agents/kb: symlinks into the dotfiles, as before the move
  for e in "$dot/kb"/* "$dot/kb"/.[!.]*; do
    if [[ -e "$e" ]]; then ln -s "$e" "$h/.agents/kb/$(basename "$e")"; fi
  done
  # per-machine state
  mkdir -p "$h/.agents/kb/private"
  cp -R "$ROOT/kb/evals/fixtures/kb/private/." "$h/.agents/kb/private/"
  git_t -C "$h/.agents/kb/private" init -q
  git_t -C "$h/.agents/kb/private" add -A
  git_t -C "$h/.agents/kb/private" commit -q -m 'private store'
  echo '{"routes":[]}' > "$h/.agents/kb/action-routes.local.json"
  printf '2026-01-01T00:00:00Z\tsome-slug\tpublic\n' > "$h/.agents/kb/usage.log"
  echo 'stray' > "$h/.agents/kb/stray-notes.txt"
  mkdir -p "$h/.agents/kb-backup" "$h/.agents/kb-migration"
  echo 'old' > "$h/.agents/kb-backup/dump.txt"
  echo 'old' > "$h/.agents/kb-migration/plan.txt"
  mkdir -p "$h/.agents/skills/aws-foo" "$h/.agents/skills/rex"
  echo '# aws foo' > "$h/.agents/skills/aws-foo/SKILL.md"
  echo '# installed rex, not the repo one' > "$h/.agents/skills/rex/SKILL.md"

  # old ~/.claude, ~/.mcp.json, opencode links
  for f in AGENTS.md CLAUDE.md persona.md settings.json mcp.json README.md .gitignore; do
    if [[ -e "$dot/claude/.claude/$f" ]]; then ln -s "$dot/claude/.claude/$f" "$h/.claude/$f"; fi
  done
  for d in agents hooks rules references scripts startup tests workflows skills; do
    if [[ -d "$dot/claude/.claude/$d" ]]; then ln -s "$dot/claude/.claude/$d" "$h/.claude/$d"; fi
  done
  ln -s "$h/.agents/kb" "$h/.claude/kb"
  ln -s "$h/.claude/mcp.json" "$h/.mcp.json"
  for f in AGENTS.md settings.json opencode.json skills snippet learnings; do
    if [[ -e "$dot/opencode/.opencode/$f" ]]; then ln -s "$dot/opencode/.opencode/$f" "$h/.config/opencode/$f"; fi
  done
  ln -s "$h/.agents/kb" "$h/.opencode/kb"
  # a regular file in ~/.claude must survive
  echo 'mine' > "$h/.claude/command-log.txt"
}

# Shapes seen on the live machine: real opencode dirs holding nested links into the old root,
# a user file next to them, installer content in the old skills dir, and regular opencode.json and settings.json.
live_shapes () { # home, dotfiles dir
  local h="$1" dot="$2" o="$1/.config/opencode"
  rm -f "$o/skills" "$o/snippet" "$o/opencode.json"
  mkdir -p "$o/skills" "$o/snippet"
  ln -s "$dot/opencode/.opencode/skills" "$o/skills/skills"
  ln -s "$dot/opencode/.opencode/snippet" "$o/snippet/snippet"
  echo '{"mine":true}' > "$o/snippet/config.jsonc"
  echo '{"omarchy":true}' > "$o/opencode.json"
  rm -f "$o/settings.json"
  echo '{"mine-settings":true}' > "$o/settings.json"
  mkdir -p "$o/skills/my-skill"
  echo '# mine' > "$o/skills/my-skill/SKILL.md"
  ln -s "$h/.agents/skills/aws-foo" "$o/skills/my-link"
  ln -s "$dot/opencode/.opencode/skills/rex" "$o/skills/rex"
  mkdir -p "$h/.codex"
  printf 'my codex notes\n\nno final newline' > "$h/.codex/AGENTS.md"
  mkdir -p "$dot/claude/.claude/skills/synced/x" "$dot/claude/.claude/skills/.trash/y"
  echo 'synced' > "$dot/claude/.claude/skills/synced/x/f"
  echo 'trash' > "$dot/claude/.claude/skills/.trash/y/f"
}

expect_link () { # link path, expected target
  if [[ -L "$1" && "$(readlink "$1")" == "$2" && -e "$1" ]]; then pass "$1 -> $2"; else fail "$1 should link to $2 (is $(readlink "$1" 2>/dev/null || echo none))"; fi
}

# ------------------------------------------------------------------ world A
H="$TMP/homeA"; DOT="$TMP/dotA"
build_world "$H" "$DOT"
live_shapes "$H" "$DOT"
cp "$H/.codex/AGENTS.md" "$TMP/codex-agents.orig"
echo '{"hooks":{}}' > "$H/.codex/hooks.json"
echo '{"older":true}' > "$H/.codex/hooks.json.pre-mnemosyne"
printf '# my own comment\nmy_key = "mine"' > "$H/.codex/config.toml"
cp "$H/.codex/hooks.json" "$TMP/codex-hooks.orig"
cp "$H/.codex/config.toml" "$TMP/codex-config.orig"
ST="$H/.config/mnemosyne/state/codex"
cp "$H/.config/opencode/opencode.json" "$TMP/opencode-json.orig"
PRIV_HEAD=$(git_t -C "$H/.agents/kb/private" rev-parse HEAD)
OLD_AGENTS=$(tree_list "$H/.agents")
OLD_LINKS=$(links_list "$H")
before=$(tree_list "$H")
check 'old world has a link into the dotfiles' grep -q "$DOT/claude/.claude/settings.json" <<< "$OLD_LINKS"

echo '== dry run'
HOME="$H" "$ROOT/cutover.sh" --dry-run --source "$SRC" > "$TMP/dry.out" 2>&1 || fail 'dry run exited non-zero'
after=$(tree_list "$H")
same 'dry run changes nothing' "$before" "$after"
check 'dry run printed "would"' grep -q 'would' "$TMP/dry.out"
check 'dry run derived the old root' grep -q "old root: $DOT" "$TMP/dry.out"
check 'dry run created no meta dir' bash -c "! ls -d '$H'/.agents-cutover-* >/dev/null 2>&1"

echo '== real run'
HOME="$H" "$ROOT/cutover.sh" --source "$SRC" --skip-claude-check > "$TMP/run.out" 2>&1 || { fail 'cutover.sh failed'; tail -30 "$TMP/run.out"; }
META=$(ls -d "$H"/.agents-cutover-* 2>/dev/null | head -1 || true)
PRE=$(ls -d "$H"/.agents.pre-move-* 2>/dev/null | head -1 || true)
A="$H/.agents"
check 'cutover printed OK' grep -q '^cutover OK' "$TMP/run.out"
check 'search outputs identical (own verify)' grep -q 'queries identical to the baseline' "$TMP/run.out"
check 'meta dir exists' test -d "$META"
check 'pre-move backup exists' test -d "$PRE"
check 'new ~/.agents is a git clone' git -C "$A" rev-parse --git-dir
same 'clone origin is the source' "$SRC" "$(git -C "$A" remote get-url origin)"
same 'kb/private HEAD carried' "$PRIV_HEAD" "$(git -C "$A/kb/private" rev-parse HEAD)"
same 'kb/private clean' '' "$(git -C "$A/kb/private" status --porcelain)"
check 'action-routes.local.json carried' test -f "$A/kb/action-routes.local.json"
check 'usage.log carried' test -f "$A/kb/usage.log"
check 'skills/aws-foo carried' test -f "$A/skills/aws-foo/SKILL.md"
check 'skills/aws-foo untracked and ignored' git -C "$A" check-ignore -q skills/aws-foo
same 'skills/aws-foo not in git status' '' "$(git -C "$A" status --porcelain -- skills/aws-foo)"
same 'skills/rex is the repo copy' '' "$(diff -r "$SRC/skills/rex" "$A/skills/rex" || true)"
check 'rex difference was reported' grep -q 'skills/rex: in the repo, DIFFERS' "$TMP/run.out"
check 'stray file listed' grep -q 'stray-notes.txt' "$TMP/run.out"
check 'kb-backup listed' grep -q 'kb-backup' "$TMP/run.out"
check 'kb-migration listed' grep -q 'kb-migration' "$TMP/run.out"
check 'stray file not carried' test ! -e "$A/kb/stray-notes.txt"
check 'stray file kept in the pre-move backup' test -f "$PRE/kb/stray-notes.txt"
check 'kb-backup kept in the pre-move backup' test -f "$PRE/kb-backup/dump.txt"
check 'old private store kept in the pre-move backup' test -d "$PRE/kb/private/.git"
check 'baseline recorded' test -s "$META/baseline/q1.txt"
check 'old links recorded' grep -q "$DOT/claude/.claude/AGENTS.md" "$META/links.tsv"
check 'rollback.sh copied into the meta dir' test -x "$META/rollback.sh"
check 'chained ~/.mcp.json recorded' grep -qF "$H/.mcp.json	$H/.claude/mcp.json" "$META/links.tsv"
check 'chained ~/.mcp.json removed and recorded' grep -qF "$H/.mcp.json	$H/.claude/mcp.json" "$META/removed.tsv"
check 'synced/ carried' test -f "$A/skills/synced/x/f"
check '.trash/ carried' test -f "$A/skills/.trash/y/f"
check 'synced/ ignored by git' git -C "$A" check-ignore -q skills/synced/x
check '.trash/ ignored by git' git -C "$A" check-ignore -q skills/.trash/y
same 'synced/ not in git status' '' "$(git -C "$A" status --porcelain -- skills/synced skills/.trash)"
check 'carried.txt lists synced' grep -qx 'skills/synced' "$META/carried.txt"
check 'carried.txt lists .trash' grep -qx 'skills/.trash' "$META/carried.txt"
check 'real opencode skills dir stays a dir' bash -c "[[ -d '$H/.config/opencode/skills' && ! -L '$H/.config/opencode/skills' ]]"
check 'real opencode snippet dir stays a dir' bash -c "[[ -d '$H/.config/opencode/snippet' && ! -L '$H/.config/opencode/snippet' ]]"
same 'user file in snippet/ untouched' '{"mine":true}' "$(cat "$H/.config/opencode/snippet/config.jsonc")"
same 'nested link in skills/ untouched' "$DOT/opencode/.opencode/skills" "$(readlink "$H/.config/opencode/skills/skills")"
check 'verify warned about the real dirs' grep -q 'WARN: .*/.config/opencode/snippet is a real file or directory' "$TMP/run.out"
check 'verify warned about the nested link' grep -q 'WARN: .*/opencode/skills/skills -> .* left pointing into the old root' "$TMP/run.out"
check 'user opencode.json untouched' cmp "$TMP/opencode-json.orig" "$H/.config/opencode/opencode.json"
check 'user opencode.json still a regular file' test ! -L "$H/.config/opencode/opencode.json"
same 'no opencode.json backup' '' "$(find "$H/.config/opencode" -name 'opencode.json.pre-mnemosyne*')"
same 'settings.json moved aside' '{"mine-settings":true}' "$(cat "$H/.config/opencode/settings.json.pre-mnemosyne")"
check 'moved-aside recorded' grep -qF "$H/.config/opencode/settings.json	$H/.config/opencode/settings.json.pre-mnemosyne" "$META/moved-aside.tsv"
same 'user skill in skills/ untouched' '# mine' "$(cat "$H/.config/opencode/skills/my-skill/SKILL.md")"
same 'user link into ~/.agents/skills untouched' "$H/.agents/skills/aws-foo" "$(readlink "$H/.config/opencode/skills/my-link")"
check 'codex AGENTS.md moved aside' cmp "$TMP/codex-agents.orig" "$H/.codex/AGENTS.md.pre-mnemosyne"
check 'codex move recorded' grep -qF "$H/.codex/AGENTS.md	$H/.codex/AGENTS.md.pre-mnemosyne" "$META/moved-aside.tsv"
check 'codex hooks.json move recorded' grep -qF "$H/.codex/hooks.json	$H/.codex/hooks.json.pre-mnemosyne." "$META/moved-aside.tsv"
check 'older hooks backup not recorded as moved by this install' bash -c "! grep -q 'hooks.json.pre-mnemosyne\$' '$META/moved-aside.tsv'"
check 'state marked as new' test -e "$META/no-codex-state"
check 'config copy is byte for byte' cmp "$TMP/codex-config.orig" "$META/codex-config.toml"
same 'config copy is private' 600 "$(file_mode "$META/codex-config.toml")"
check 'config.toml rewritten' bash -c "! cmp -s '$TMP/codex-config.orig' '$H/.codex/config.toml'"
check 'config.toml keeps the user key' grep -Eq '^"?my_key"? = "mine"' "$H/.codex/config.toml"


C="$A/adapters/claude"
expect_link "$H/.claude/CLAUDE.md" "$C/CLAUDE.md"
expect_link "$H/.claude/persona.md" "$A/global/persona.md"
for f in settings.json mcp.json README.md; do expect_link "$H/.claude/$f" "$C/$f"; done
for d in agents hooks rules references scripts startup tests workflows; do expect_link "$H/.claude/$d" "$C/$d"; done
if [[ "$(uname -s)" == Darwin ]]; then
  expect_link "$H/.claude/skills" "$A/skills"
else
  # off macOS install.sh runs link-skills.sh: a real directory with one link per skill
  check '~/.claude/skills is a real directory' bash -c "[[ -d '$H/.claude/skills' && ! -L '$H/.claude/skills' ]]"
  for skill in "$A"/skills/*; do
    [[ -e "$skill" ]] || continue
    case "$(basename "$skill")" in .*|*.bak) continue ;; esac
    expect_link "$H/.claude/skills/$(basename "$skill")" "$skill"
  done
fi
expect_link "$H/.claude/kb" "$A/kb"
expect_link "$H/.mcp.json" "$C/mcp.json"
expect_link "$H/.opencode/kb" "$A/kb"
for f in AGENTS.md settings.json opencode.jsonc; do expect_link "$H/.config/opencode/$f" "$A/adapters/opencode/$f"; done
expect_link "$H/.config/opencode/plugins/mnemosyne" "$A/adapters/opencode/plugin"
for skill in "$A"/adapters/opencode/skills/*; do
  [[ -e "$skill" ]] || continue
  expect_link "$H/.config/opencode/skills/${skill##*/}" "$skill"
done
expect_link "$H/.codex/AGENTS.md" "$ST/out/AGENTS.md"
expect_link "$H/.codex/hooks.json" "$ST/out/hooks.json"
expect_link "$H/.codex/rules/mnemosyne.rules" "$ST/out/rules/default.rules"
check 'no ~/.claude/AGENTS.md' test ! -e "$H/.claude/AGENTS.md"
check 'no ~/.claude/AGENTS.md link' test ! -L "$H/.claude/AGENTS.md"
check 'no ~/.claude/.gitignore link' test ! -L "$H/.claude/.gitignore"
same 'regular file in ~/.claude untouched' mine "$(cat "$H/.claude/command-log.txt")"
same 'only the nested user link still points into the old dotfiles' "$H/.config/opencode/skills/skills -> $DOT/opencode/.opencode/skills" "$(links_list "$H" | grep "$DOT" || true)"
check 'old dotfiles untouched' test -f "$DOT/claude/.claude/settings.json"
check 'search-kb works in the new tree' bash -c "'$A/kb/search-kb.sh' --no-private --type feedback --brief | grep -q ."

echo '== rollback'
mid=$(tree_list "$H")
HOME="$H" "$META/rollback.sh" "$META" --dry-run > "$TMP/rb-dry.out" 2>&1 || fail 'rollback dry run exited non-zero'
same 'rollback dry run changes nothing' "$mid" "$(tree_list "$H")"
HOME="$H" "$META/rollback.sh" "$META" > "$TMP/rb.out" 2>&1 || { fail 'rollback.sh failed'; tail -20 "$TMP/rb.out"; }
same '~/.agents equals the old tree' "$OLD_AGENTS" "$(tree_list "$H/.agents")"
same 'old links recreated with the same targets' "$OLD_LINKS" "$(links_list "$H")"
FAILED=$(ls -d "$H"/.agents.failed-* 2>/dev/null | head -1 || true)
check 'new tree kept as ~/.agents.failed-*' test -e "$FAILED/.git"
check 'new tree kept its search script' test -f "$FAILED/kb/search-kb.sh"
same 'old private store HEAD back' "$PRIV_HEAD" "$(git_t -C "$H/.agents/kb/private" rev-parse HEAD)"
check 'pre-move dir consumed' test ! -e "$PRE"
same '~/.mcp.json original target back' "$H/.claude/mcp.json" "$(readlink "$H/.mcp.json")"
check 'opencode.json is still a regular file' bash -c "[[ -f '$H/.config/opencode/opencode.json' && ! -L '$H/.config/opencode/opencode.json' ]]"
check 'opencode.json unchanged after rollback' cmp "$TMP/opencode-json.orig" "$H/.config/opencode/opencode.json"
same 'settings.json content restored' '{"mine-settings":true}' "$(cat "$H/.config/opencode/settings.json")"
same 'no .pre-mnemosyne left' '' "$(find "$H/.config/opencode" -name '*.pre-mnemosyne*')"
check 'plugin link gone' test ! -L "$H/.config/opencode/plugins/mnemosyne"
check 'opencode.jsonc link gone' test ! -L "$H/.config/opencode/opencode.jsonc"
check 'installer-created plugins dir gone' test ! -e "$H/.config/opencode/plugins"
check 'per-skill link gone' test ! -L "$H/.config/opencode/skills/deslop"
same 'user skill still there' '# mine' "$(cat "$H/.config/opencode/skills/my-skill/SKILL.md")"
same 'user link into ~/.agents/skills still there' "$H/.agents/skills/aws-foo" "$(readlink "$H/.config/opencode/skills/my-link")"
check 'codex AGENTS.md is a regular file again' bash -c "[[ -f '$H/.codex/AGENTS.md' && ! -L '$H/.codex/AGENTS.md' ]]"
check 'codex AGENTS.md restored byte for byte' cmp "$TMP/codex-agents.orig" "$H/.codex/AGENTS.md"
same 'only the older codex backup left' "$H/.codex/hooks.json.pre-mnemosyne" "$(find "$H/.codex" -name '*.pre-mnemosyne*')"
check 'codex hooks.json restored byte for byte' cmp "$TMP/codex-hooks.orig" "$H/.codex/hooks.json"
check 'codex hooks.json is a regular file again' test ! -L "$H/.codex/hooks.json"
check 'codex rules link gone' test ! -L "$H/.codex/rules/mnemosyne.rules"
same 'no codex link into the state' '' "$(find "$H/.codex" -type l -lname "$ST/*")"
check 'codex config.toml restored byte for byte' cmp "$TMP/codex-config.orig" "$H/.codex/config.toml"
check 'codex state created by the cutover removed' test ! -e "$ST"
check 'codex state backups moved into the meta dir' grep -qrF '# my own comment' "$META/codex-state-backups"
same 'user file in snippet/ still untouched' '{"mine":true}' "$(cat "$H/.config/opencode/snippet/config.jsonc")"
same 'nested link in snippet/ still untouched' "$DOT/opencode/.opencode/snippet" "$(readlink "$H/.config/opencode/snippet/snippet")"
check 'old skills content intact' test -f "$DOT/claude/.claude/skills/synced/x/f"
check 'old ~/.claude/AGENTS.md link is back' test "$(readlink "$H/.claude/AGENTS.md")" = "$DOT/claude/.claude/AGENTS.md"
HOME="$H" "$META/rollback.sh" "$META" > "$TMP/rb2.out" 2>&1 || fail 'second rollback exited non-zero'
check 'second rollback is a no-op' grep -q 'already rolled back' "$TMP/rb2.out"

run_world () { # name, home: cutover, then rollback; sets META_W
  HOME="$2" "$ROOT/cutover.sh" --source "$SRC" --skip-claude-check > "$TMP/$1.out" 2>&1 || { fail "cutover failed ($1)"; tail -20 "$TMP/$1.out"; }
  check "cutover passed ($1)" grep -q '^cutover OK' "$TMP/$1.out"
  META_W=$(ls -d "$2"/.agents-cutover-* | head -1)
}
roll_world () { # name, home
  HOME="$2" "$META_W/rollback.sh" "$META_W" > "$TMP/$1-rb.out" 2>&1 || { fail "rollback failed ($1)"; tail -20 "$TMP/$1-rb.out"; }
}

# Exit status and output of the guard hook that the live hooks.json registers, on a call it must block.
run_guard () { # home
  local cmd rc=0 out
  cmd=$("$PY" -I -c 'import json, sys
for groups in json.load(open(sys.argv[1]))["hooks"].values():
    for group in groups:
        for hook in group["hooks"]:
            if "guard-sensitive-paths.sh" in hook["command"]:
                print(hook["command"])
                raise SystemExit' "$1/.codex/hooks.json") || cmd=false
  out=$(printf '{"tool_name":"Bash","tool_input":{"command":"cat ~/.netrc"}}' | HOME="$1" bash -c "$cmd" 2>&1) || rc=$?
  printf 'rc=%s\n%s\n' "$rc" "$out"
}
finish_steps () { # rollback output
  awk '/^To finish by hand/ { on = 1; next } on && /^$/ { exit } on' "$1"
}

codex_world () { # name; sets HX STX
  HX="$TMP/home$1"; STX="$HX/.config/mnemosyne/state/codex"
  build_world "$HX" "$TMP/dot$1"
  mkdir -p "$HX/.codex"
}

echo '== a config edit after the cutover survives rollback'
codex_world CE
echo '{"hooks":{}}' >"$HX/.codex/hooks.json"
echo 'my_key = "mine"' > "$HX/.codex/config.toml"
cp "$HX/.codex/config.toml" "$TMP/ce.orig"
run_world ce "$HX"
sed -E 's/^("?my_key"?) = .*/\1 = "edited"/' "$HX/.codex/config.toml" > "$TMP/ce.edited"
check 'the edit changed the config' grep -q '"edited"' "$TMP/ce.edited"
cp "$TMP/ce.edited" "$HX/.codex/config.toml"
GUARD_BEFORE=$(run_guard "$HX")
check 'the guard blocks before rollback' grep -q '"deny"' <<<"$GUARD_BEFORE"
dry_before=$(tree_list "$HX"; cat "$HX/.codex/config.toml"; ls -A "$META_W")
check 'the cutover made the alias file' test -e "$META_W/no-root-file" -a -f "$HX/.config/mnemosyne/root"
HOME="$HX" "$META_W/rollback.sh" "$META_W" --dry-run >"$TMP/ce-dry.out" 2>&1 || fail 'rollback dry run exited non-zero (ce)'
same 'the dry run of a kept config changes nothing' "$dry_before" "$(tree_list "$HX"; cat "$HX/.codex/config.toml"; ls -A "$META_W")"
check 'dry run: config would be kept' grep -q 'WARNING: .*config.toml changed since the install, would be left as is' "$TMP/ce-dry.out"
check 'dry run: hooks link would be kept' grep -q 'keep .*/.codex/hooks.json -> ' "$TMP/ce-dry.out"
check 'dry run: the alias file stays' test -f "$HX/.config/mnemosyne/root"
check 'dry run: state would be kept' grep -qF "kept $STX" "$TMP/ce-dry.out"
check 'dry run: adapters link named' grep -q 'would: ln -s .*/adapters .*/.agents/adapters' "$TMP/ce-dry.out"
check 'dry run: nothing kept is listed for removal' bash -c "! grep -qE 'would: rm (-rf )?.*(hooks\.json|mnemosyne\.rules|state/codex)' '$TMP/ce-dry.out'"
check 'dry run: the kept hooks link is not overwritten' bash -c "! grep -qE 'would: mv .*hooks\\.json' '$TMP/ce-dry.out'"
roll_world ce "$HX"
check 'the sandbox failure is stated' grep -q 'Every sandboxed Codex command FAILS until you finish these steps' "$TMP/ce-rb.out"
check 'no claim that Codex works with the kept config' bash -c "! grep -q 'Codex still runs that config' '$TMP/ce-rb.out'"
same 'the last line says Codex is not rolled back' '  Codex is NOT rolled back: sandboxed commands fail until you finish the steps above' "$(tail -n 1 "$TMP/ce-rb.out")"
check 'edited config kept' cmp "$TMP/ce.edited" "$HX/.codex/config.toml"
check 'rollback named the saved copy' grep -qF "$META_W/codex-config.toml" "$TMP/ce-rb.out"
check 'saved copy is the old config' cmp "$TMP/ce.orig" "$META_W/codex-config.toml"
check 'hooks link kept' test -e "$HX/.codex/hooks.json"
check 'rules link kept' test -e "$HX/.codex/rules/mnemosyne.rules"
check 'state kept' test -f "$STX/out/hooks.json"
check 'AGENTS.md link gone' test ! -L "$HX/.codex/AGENTS.md"
same 'the guard decides the same after rollback' "$GUARD_BEFORE" "$(run_guard "$HX")"
check 'finishing steps printed' grep -q '^To finish by hand' "$TMP/ce-rb.out"
finish_steps "$TMP/ce-rb.out" >"$TMP/ce-finish.sh"
check 'the finishing steps run' env HOME="$HX" bash -e "$TMP/ce-finish.sh"
check 'finished: old config back' cmp "$TMP/ce.orig" "$HX/.codex/config.toml"
check 'finished: state gone' test ! -e "$STX"
check 'finished: bridge gone' test ! -L "$HX/.agents/adapters"
same 'finished: own hooks.json back' '{"hooks":{}}' "$(cat "$HX/.codex/hooks.json")"
same 'finished: no codex link left' '' "$(find "$HX/.codex" -type l)"
check 'the finishing steps run a second time' env HOME="$HX" bash -e "$TMP/ce-finish.sh"
check 'the edits survive a second run' cmp "$TMP/ce.edited" "$META_W/codex-config.replaced.toml"
same 'a second run keeps the own hooks.json' '{"hooks":{}}' "$(cat "$HX/.codex/hooks.json")"
echo 'later = 1' >>"$HX/.codex/config.toml"
cp "$HX/.codex/config.toml" "$TMP/ce.later"
check 'the finishing steps run after a later edit' env HOME="$HX" bash -e "$TMP/ce-finish.sh"
check 'the first edits survive a third run' cmp "$TMP/ce.edited" "$META_W/codex-config.replaced.toml"
check 'the later edit has its own copy' cmp "$TMP/ce.later" "$META_W"/codex-config.replaced.toml.??????

echo '== a config Codex only added projects to'
codex_world PR
echo 'my_key = "mine"' >"$HX/.codex/config.toml"
run_world pr "$HX"
printf '\n[projects."/x/y"]\ntrust_level = "trusted"\n' >>"$HX/.codex/config.toml"
GUARD_BEFORE=$(run_guard "$HX")
roll_world pr "$HX"
if grep -q default_permissions "$HX/.codex/config.toml"; then
  same 'our config kept its guard' "$GUARD_BEFORE" "$(run_guard "$HX")"
else
  check 'our config gone, so the guards went too' test ! -e "$HX/.codex/hooks.json"
  check 'the user key is back' grep -q 'my_key' "$HX/.codex/config.toml"
fi

echo '== a later install that merged the user'"'"'s server keeps the config'
codex_world UP
printf '# before\nmy_key = "mine"\n' >"$HX/.codex/config.toml"
run_world up "$HX"
printf '\n# keep this comment\n[mcp_servers.mine]\ncommand = "mine"\n' >>"$HX/.codex/config.toml"
sed -E 's/^("?approvals_reviewer"?) = .*/\1 = "user"/' "$HX/.codex/config.toml" >"$TMP/up.edited"
check 'a generated key was edited' grep -Eq '^"?approvals_reviewer"? = "user"' "$TMP/up.edited"
cp "$TMP/up.edited" "$HX/.codex/config.toml"
HOME="$HX" "$HX/.agents/adapters/codex/install.sh" >"$TMP/up-in.out" 2>&1 || { fail 'reinstall failed'; tail -20 "$TMP/up-in.out"; }
cp "$HX/.codex/config.toml" "$TMP/up.live"
check 'the reinstall rewrote the config' grep -q 'Config merged' "$TMP/up-in.out"
check 'its record now holds the server of the user' grep -q 'mine' "$STX/config.written.toml"
# The old tree has its own adapters, so the link cannot be made.
mkdir "$(cat "$META_W/pre-move-path")/adapters"
roll_world up "$HX"
same 'the last line says the hooks may not run' '  Codex is NOT rolled back: its hooks may not run and sandboxed commands fail, do not use it before you finish the steps above' "$(tail -n 1 "$TMP/up-rb.out")"
check 'the server added after the cutover is still live' grep -Eq '^\["?mcp_servers"?\."?mine"?\]' "$HX/.codex/config.toml"
check 'merged config left as is' cmp "$TMP/up.live" "$HX/.codex/config.toml"
check 'guards kept with it' test -e "$HX/.codex/rules/mnemosyne.rules"
finish_steps "$TMP/up-rb.out" >"$TMP/up-finish.sh"
check 'the finishing steps run (up)' env HOME="$HX" bash -e "$TMP/up-finish.sh"
check 'the state is gone after them' test ! -e "$STX"
check 'the comment survives them' grep -rqF '# keep this comment' "$META_W"

# The earlier clone's installer, then the printed link removal: the guard blocks at every point.
earlier_installer_then_removal () { # tag, file that holds the printed removal; uses HX
  grep '^  if { \[ ! -e ' "$2" >"$TMP/$1-unlink.sh" || fail "no link removal printed ($1)"
  check "alias file gone after rollback ($1)" test ! -e "$HX/.config/mnemosyne/root"
  check "removal runs before the installer ($1)" env HOME="$HX" bash -e "$TMP/$1-unlink.sh"
  check "the link stays while hooks.json names it ($1)" test -L "$HX/.agents/adapters"
  check "the guard blocks before the installer ($1)" grep -q '"deny"' <<<"$(run_guard "$HX")"
  HOME="$HX" "$SRC/adapters/codex/install.sh" >"$TMP/$1-again.out" 2>&1 || { fail "the earlier installer failed ($1)"; tail -20 "$TMP/$1-again.out"; }
  check "the earlier installer did not skip codex ($1)" bash -c "! grep -q 'codex left alone' '$TMP/$1-again.out'"
  check "removal runs after the installer ($1)" env HOME="$HX" bash -e "$TMP/$1-unlink.sh"
  check "the link is gone ($1)" test ! -L "$HX/.agents/adapters"
  check "the guard blocks without the link ($1)" grep -q '"deny"' <<<"$(run_guard "$HX")"
}

echo '== an earlier install: its links and state are not in the finishing steps'
codex_world EI
echo 'my_key = "mine"' >"$HX/.codex/config.toml"
HOME="$HX" "$SRC/adapters/codex/install.sh" >"$TMP/ei-first.out" 2>&1 || { fail 'the earlier install failed (ei)'; tail -20 "$TMP/ei-first.out"; }
check 'the earlier install linked its hooks (ei)' test -L "$HX/.codex/hooks.json"
check 'no alias file before the cutover (ei)' test ! -e "$HX/.config/mnemosyne/root"
run_world ei "$HX"
{ echo 'edited = true'; cat "$HX/.codex/config.toml"; } >"$TMP/ei.edited"
cp "$TMP/ei.edited" "$HX/.codex/config.toml"
roll_world ei "$HX"
finish_steps "$TMP/ei-rb.out" >"$TMP/ei-finish.sh"
check 'the earlier installer is a step' grep -q 'run the earlier Codex installer again' "$TMP/ei-finish.sh"
check 'the finishing steps run (ei)' env HOME="$HX" bash -e "$TMP/ei-finish.sh"
check 'earlier hooks link stays' test -L "$HX/.codex/hooks.json"
check 'earlier rules link stays' test -L "$HX/.codex/rules/mnemosyne.rules"
check 'earlier state stays' test -d "$STX/out"
check 'the guard still blocks after the finishing steps (ei)' grep -q '"deny"' <<<"$(run_guard "$HX")"
check 'the finishing steps run a second time (ei)' env HOME="$HX" bash -e "$TMP/ei-finish.sh"
check 'the edits survive a second run (ei)' cmp "$TMP/ei.edited" "$META_W/codex-config.replaced.toml"
earlier_installer_then_removal ei "$TMP/ei-finish.sh"

echo '== an earlier install with an unedited config: its hooks still run'
codex_world EU
echo 'my_key = "mine"' >"$HX/.codex/config.toml"
HOME="$HX" "$SRC/adapters/codex/install.sh" >"$TMP/eu-first.out" 2>&1 || { fail 'the earlier install failed (eu)'; tail -20 "$TMP/eu-first.out"; }
check 'the earlier install linked its hooks (eu)' test -L "$HX/.codex/hooks.json"
check 'no alias file before the cutover (eu)' test ! -e "$HX/.config/mnemosyne/root"
cp "$HX/.codex/config.toml" "$TMP/eu.orig"
run_world eu "$HX"
check 'the guard blocks before rollback (eu)' grep -q '"deny"' <<<"$(run_guard "$HX")"
roll_world eu "$HX"
check 'old config back (eu)' cmp "$TMP/eu.orig" "$HX/.codex/config.toml"
check 'the guard still blocks after rollback' grep -q '"deny"' <<<"$(run_guard "$HX")"
check 'the adapters link is named' grep -q 'link .*/.agents/adapters -> .*/.agents.failed-' "$TMP/eu-rb.out"
check 'the link must be kept' grep -q 'WARNING: until then the Codex hooks run through' "$TMP/eu-rb.out"
same 'the last line keeps the tree' '  the Codex hooks run from that tree: do not delete it before the earlier Codex installer ran' "$(tail -n 1 "$TMP/eu-rb.out")"
earlier_installer_then_removal eu "$TMP/eu-rb.out"

echo '== the printed removal keeps the link unless hooks.json is read and does not name it'
ln -s "$TMP/nowhere" "$HX/.agents/adapters"
rm "$HX/.codex/hooks.json"
mkdir "$HX/.codex/hooks.json"
check 'removal runs on an unreadable hooks.json' env HOME="$HX" bash -e "$TMP/eu-unlink.sh"
check 'unreadable hooks.json: link kept' test -L "$HX/.agents/adapters"
rmdir "$HX/.codex/hooks.json"
ln -s "$TMP/nowhere" "$HX/.codex/hooks.json"
check 'removal runs on a dangling hooks.json' env HOME="$HX" bash -e "$TMP/eu-unlink.sh"
check 'dangling hooks.json: link kept' test -L "$HX/.agents/adapters"
rm "$HX/.codex/hooks.json"
check 'removal runs without hooks.json' env HOME="$HX" bash -e "$TMP/eu-unlink.sh"
check 'no hooks.json: link gone' test ! -L "$HX/.agents/adapters"

echo '== another clone owns the install: codex is left alone'
codex_world OW
echo 'mine' >"$HX/.codex/AGENTS.md"
echo 'my_key = "mine"' >"$HX/.codex/config.toml"
run_world ow "$HX"
mkdir -p "$TMP/otherclone"
echo "$TMP/otherclone" >"$HX/.config/mnemosyne/root"
# aws-foo is a real directory in the old tree, so its link cannot go back.
rm -rf "$HX/.agents/skills/aws-foo"
for f in own-skill aws-foo; do ln -s "$TMP/otherclone/skills/$f" "$HX/.agents/skills/$f"; done
ln -s "$STX/out/agents-skills/built" "$HX/.agents/skills/built"
ln -s "$TMP/elsewhere" "$HX/.agents/skills/not-ours"
codex_before=$(tree_list "$HX/.codex"; tree_list "$STX"; cat "$HX/.codex/config.toml")
roll_world ow "$HX"
same 'codex files and state unchanged' "$codex_before" "$(tree_list "$HX/.codex"; tree_list "$STX"; cat "$HX/.codex/config.toml")"
check 'rollback said why' grep -q 'WARNING: mnemosyne is now installed from .*otherclone' "$TMP/ow-rb.out"
check 'a taken skill path must be moved away first' grep -q 'move .*/.agents/skills/aws-foo away first, then run .*otherclone/install.sh' "$TMP/ow-rb.out"
check 'the rest rolled back' grep -q '^rolled back' "$TMP/ow-rb.out"
same 'the skill link of the owner is back' "$TMP/otherclone/skills/own-skill" "$(readlink "$HX/.agents/skills/own-skill")"
same 'the built skill link is back' "$STX/out/agents-skills/built" "$(readlink "$HX/.agents/skills/built")"
check 'another link is not carried over' test ! -L "$HX/.agents/skills/not-ours"
check 'the old entry is not replaced' test ! -L "$HX/.agents/skills/aws-foo"
check 'the link that could not go back is named' grep -q 'WARNING: skill link not put back: .*/skills/aws-foo -> .*otherclone' "$TMP/ow-rb.out"

echo '== an interrupted install still gives the files back'
codex_world IN
echo 'my agents' >"$HX/.codex/AGENTS.md"
echo '{"hooks":{}}' >"$HX/.codex/hooks.json"
SRCI="$TMP/src-interrupted"
git_t clone -q "$SRC" "$SRCI"
mv "$SRCI/install.sh" "$SRCI/install-real.sh"
# Ends the cutover that runs it, by PID, after the whole install.
printf '#!/usr/bin/env bash\n"$(dirname "$0")/install-real.sh"\nkill -9 "$PPID"\n' >"$SRCI/install.sh"
chmod +x "$SRCI/install.sh"
git_t -C "$SRCI" add -A
git_t -C "$SRCI" commit -q -m interrupted
HOME="$HX" "$ROOT/cutover.sh" --source "$SRCI" --skip-claude-check >"$TMP/in.out" 2>&1 && fail 'interrupted cutover reported success'
META_W=$(ls -d "$HX"/.agents-cutover-* | head -1)
check 'no moved-aside list' test ! -e "$META_W/moved-aside.tsv"
roll_world in "$HX"
same 'own hooks.json back' '{"hooks":{}}' "$(cat "$HX/.codex/hooks.json")"
check 'own hooks.json is a file' test ! -L "$HX/.codex/hooks.json"
same 'own AGENTS.md back' 'my agents' "$(cat "$HX/.codex/AGENTS.md")"
check 'written config removed' test ! -e "$HX/.codex/config.toml"

echo '== the user'"'"'s own codex rules and agents links stay'
codex_world UL
ULD="$TMP/dotUL/claude/.claude"
mkdir -p "$HX/.codex/rules" "$HX/.codex/agents"
echo 'mine' >"$ULD/my.rules"
ln -s "$ULD/my.rules" "$HX/.codex/rules/my.rules"
ln -s "$ULD/my.rules" "$HX/.codex/agents/x.toml"
ln -s "$ULD/my.rules" "$HX/.codex/agents/implementer.toml"
HOME="$HX" "$ROOT/cutover.sh" --source "$SRC" --skip-claude-check >"$TMP/ul.out" 2>&1 || { fail 'cutover failed (ul)'; tail -20 "$TMP/ul.out"; }
META_W=$(ls -d "$HX"/.agents-cutover-* | head -1)
same 'own rules link stays' "$ULD/my.rules" "$(readlink "$HX/.codex/rules/my.rules")"
same 'own agents link stays' "$ULD/my.rules" "$(readlink "$HX/.codex/agents/x.toml")"
check 'own rules link recorded' grep -qF "$HX/.codex/rules/my.rules" "$META_W/links.tsv"
check 'kept links reported' grep -q 'keep .*/rules/my.rules -> ' "$TMP/ul.out"
same 'a link the install replaces is replaced' "$STX/out/agents/implementer.toml" "$(readlink "$HX/.codex/agents/implementer.toml")"
roll_world ul "$HX"
same 'replaced link is back' "$ULD/my.rules" "$(readlink "$HX/.codex/agents/implementer.toml")"

if [[ "$(id -u)" != 0 ]]; then
  echo '== a state that cannot be removed does not stop the rollback'
  codex_world UD
  run_world ud "$HX"
  mkdir -p "$STX/session/stuck"
  echo x >"$STX/session/stuck/f"
  chmod 500 "$STX/session/stuck"
  roll_world ud "$HX"
  check 'rollback finished' test -e "$META_W/rolled-back"
  check 'the leftover state is reported' grep -q 'WARNING: could not remove all of' "$TMP/ud-rb.out"
  chmod 700 "$STX/session/stuck"
fi

echo '== no codex config before the cutover'
codex_world CN
run_world cn "$HX"
check 'config.toml written' test -f "$HX/.codex/config.toml"
check 'missing config marked' test -e "$META_W/no-codex-config"
roll_world cn "$HX"
check 'written config removed' test ! -e "$HX/.codex/config.toml"
check 'state removed' test ! -e "$STX"
same 'no codex link left' '' "$(find "$HX/.codex" -type l)"

echo '== a codex state from before the cutover is kept'
codex_world CS
echo 'my_key = "now"' > "$HX/.codex/config.toml"
cp "$HX/.codex/config.toml" "$TMP/cs.orig"
mkdir -p "$STX/backups"
echo 'my_key = "long ago"' > "$STX/backups/config-1.toml"
echo "$STX/backups/config-1.toml" > "$STX/first-backup"
run_world cs "$HX"
check 'state not marked as new' test ! -e "$META_W/no-codex-state"
roll_world cs "$HX"
check 'config from just before the cutover restored' cmp "$TMP/cs.orig" "$HX/.codex/config.toml"
same 'first backup record kept' "$STX/backups/config-1.toml" "$(cat "$STX/first-backup")"
check 'rollback said the render is stale' grep -q 'run the earlier Codex installer again' "$TMP/cs-rb.out"

echo '== no usable Python, then a meta dir without the codex records'
codex_world NP
echo 'my_key = "mine"' > "$HX/.codex/config.toml"
cp "$HX/.codex/config.toml" "$TMP/np.orig"
echo 'mine' > "$HX/.codex/AGENTS.md"
PATH="$TMP/nopy:$PATH" run_world np "$HX"
expect_link "$HX/.codex/AGENTS.md" "$HX/.agents/adapters/codex/AGENTS.md"
check 'no hooks without Python' test ! -e "$HX/.codex/hooks.json"
check 'no rules without Python' test ! -e "$HX/.codex/rules"
check 'config untouched without Python' cmp "$TMP/np.orig" "$HX/.codex/config.toml"
rm -f "$META_W"/codex-home "$META_W"/codex-state "$META_W"/codex-config.toml "$META_W"/no-codex-state "$META_W"/no-codex-config
roll_world np "$HX"
check 'old meta dir rolled back' grep -q '^rolled back' "$TMP/np-rb.out"
same 'AGENTS.md back' 'mine' "$(cat "$HX/.codex/AGENTS.md")"
check 'config untouched after rollback' cmp "$TMP/np.orig" "$HX/.codex/config.toml"

echo '== rollback without Python restores an untouched config'
codex_world RN
echo 'my_key = "mine"' > "$HX/.codex/config.toml"
cp "$HX/.codex/config.toml" "$TMP/rn.orig"
run_world rn "$HX"
PATH="$TMP/nopy:$PATH" roll_world rn "$HX"
check 'config restored byte for byte' cmp "$TMP/rn.orig" "$HX/.codex/config.toml"
check 'state removed' test ! -e "$STX"
check 'the replaced config is kept' grep -q . "$META_W/codex-config.replaced.toml"

echo '== a meta dir without the codex records warns about a full install'
codex_world OM
echo 'my_key = "mine"' > "$HX/.codex/config.toml"
run_world om "$HX"
cp "$HX/.codex/config.toml" "$TMP/om.live"
rm -f "$META_W"/codex-home "$META_W"/codex-state "$META_W"/codex-config.toml "$META_W"/no-codex-state "$META_W"/no-codex-config
roll_world om "$HX"
check 'old meta dir with a full install rolled back' grep -q '^rolled back' "$TMP/om-rb.out"
check 'left codex link reported' grep -q 'WARNING: .*/.codex/hooks.json left in place' "$TMP/om-rb.out"
check 'left codex link still there' test -L "$HX/.codex/hooks.json"
check 'config untouched by the old meta rollback' cmp "$TMP/om.live" "$HX/.codex/config.toml"
check 'left config reported' grep -q 'WARNING: .*/.codex/config.toml left in place' "$TMP/om-rb.out"

echo '== old generated links are left alone'
codex_world OG
mkdir -p "$TMP/oldgen/codex/out"
touch "$TMP/oldgen/codex/out/.cdx-generated"
echo '{}' > "$TMP/oldgen/codex/out/hooks.json"
ln -s "$TMP/oldgen/codex/out/hooks.json" "$HX/.codex/hooks.json"
run_world og "$HX"
check 'verify warned about the old links' grep -q 'WARN: the Codex install left old generated links alone' "$TMP/og.out"
check 'no config.toml written' test ! -e "$HX/.codex/config.toml"
roll_world og "$HX"
same 'old generated link unchanged' "$TMP/oldgen/codex/out/hooks.json" "$(readlink "$HX/.codex/hooks.json")"

echo '== a foreign codex AGENTS.md link is kept'
HF="$TMP/homeF"; build_world "$HF" "$TMP/dotF"
mkdir -p "$HF/.codex"
echo 'elsewhere' > "$TMP/codex-foreign.md"
ln -s "$TMP/codex-foreign.md" "$HF/.codex/AGENTS.md"
HOME="$HF" "$ROOT/cutover.sh" --source "$SRC" --skip-claude-check > "$TMP/f.out" 2>&1 || { fail 'cutover with a foreign codex link failed'; tail -20 "$TMP/f.out"; }
check 'cutover passed' grep -q '^cutover OK' "$TMP/f.out"
check 'verify warned about the foreign codex link' grep -q 'WARN: .*/.codex/AGENTS.md is a link to' "$TMP/f.out"
same 'foreign codex link kept' "$TMP/codex-foreign.md" "$(readlink "$HF/.codex/AGENTS.md")"
META_F=$(ls -d "$HF"/.agents-cutover-* | head -1)
check 'foreign codex link recorded' grep -qF "$HF/.codex/AGENTS.md	$TMP/codex-foreign.md" "$META_F/links.tsv"
HOME="$HF" "$META_F/rollback.sh" "$META_F" > "$TMP/f-rb.out" 2>&1 || fail 'rollback with a foreign codex link failed'
same 'foreign codex link still there after rollback' "$TMP/codex-foreign.md" "$(readlink "$HF/.codex/AGENTS.md")"

echo '== the user'"'"'s own opencode.jsonc, plugin and skill are kept'
HJ="$TMP/homeJ"; build_world "$HJ" "$TMP/dotJ"
OJ="$HJ/.config/opencode"
rm "$OJ/skills"
mkdir -p "$OJ/plugins" "$OJ/skills/rex"
echo '# my rex' > "$OJ/skills/rex/SKILL.md"
echo 'export default {}' > "$OJ/plugins/other.js"
echo '{"mine":1}' > "$OJ/opencode.jsonc"
cp "$OJ/opencode.jsonc" "$TMP/jsonc.orig"
run_world j "$HJ"
check 'verify warned about the own opencode.jsonc' grep -q 'WARN: .*/opencode/opencode.jsonc is a real file' "$TMP/j.out"
check 'verify warned about the own skill' grep -q 'WARN: .*/opencode/skills/rex is a real file' "$TMP/j.out"
check 'opencode.jsonc unchanged after cutover' cmp "$TMP/jsonc.orig" "$OJ/opencode.jsonc"
check 'plugin linked next to the own one' test -L "$OJ/plugins/mnemosyne"
roll_world j "$HJ"
check 'opencode.jsonc unchanged after rollback' cmp "$TMP/jsonc.orig" "$OJ/opencode.jsonc"
check 'own opencode.jsonc not a link' test ! -L "$OJ/opencode.jsonc"
check 'own plugin survives rollback' test -f "$OJ/plugins/other.js"
check 'our plugin link gone' test ! -L "$OJ/plugins/mnemosyne"
same 'own skill kept' '# my rex' "$(cat "$OJ/skills/rex/SKILL.md")"

echo '== an existing empty plugins dir survives rollback'
HK="$TMP/homeK"; build_world "$HK" "$TMP/dotK"
mkdir -p "$HK/.config/opencode/plugins"
run_world k "$HK"
check 'plugin linked' test -L "$HK/.config/opencode/plugins/mnemosyne"
roll_world k "$HK"
check 'plugin link gone' test ! -L "$HK/.config/opencode/plugins/mnemosyne"
check 'empty plugins dir kept' test -d "$HK/.config/opencode/plugins"

echo '== foreign opencode links are kept'
HL="$TMP/homeL"; build_world "$HL" "$TMP/dotL"
OL="$HL/.config/opencode"
mkdir -p "$TMP/elsewhere" "$OL/plugins"
rm "$OL/skills"
ln -s "$TMP/elsewhere" "$OL/skills"
ln -s "$TMP/elsewhere" "$OL/plugins/mnemosyne"
ln -s "$TMP/elsewhere/mine.jsonc" "$OL/opencode.jsonc"
run_world l "$HL"
for p in skills plugins/mnemosyne opencode.jsonc; do
  check "verify warned about the foreign $p link" grep -q "WARN: .*/opencode/$p is a link to" "$TMP/l.out"
done
roll_world l "$HL"
same 'foreign skills link kept' "$TMP/elsewhere" "$(readlink "$OL/skills")"
same 'foreign plugin link kept' "$TMP/elsewhere" "$(readlink "$OL/plugins/mnemosyne")"
same 'foreign jsonc link kept' "$TMP/elsewhere/mine.jsonc" "$(readlink "$OL/opencode.jsonc")"

echo '== a plugins path that is not a directory is kept'
HN="$TMP/homeN"; build_world "$HN" "$TMP/dotN"
echo 'mine' > "$HN/.config/opencode/plugins"
run_world n "$HN"
check 'verify warned about the plugins file' grep -q 'WARN: .*/opencode/plugins is not a directory' "$TMP/n.out"
roll_world n "$HN"
same 'plugins file kept' 'mine' "$(cat "$HN/.config/opencode/plugins")"

# root ignores the modes
if [[ "$(id -u)" != 0 ]]; then
  echo '== unwritable opencode plugins and skills dirs warn'
  HU="$TMP/homeU"; build_world "$HU" "$TMP/dotU"
  OU="$HU/.config/opencode"
  rm "$OU/skills"
  mkdir -p "$OU/plugins" "$OU/skills"
  ln -s "$TMP/dotU/opencode/.opencode/skills/rex" "$OU/skills/rex"
  ln -s "$TMP/dotU/opencode/.opencode/plugin" "$OU/plugins/mnemosyne"
  chmod 555 "$OU/plugins" "$OU/skills"
  OLD_U=$(links_list "$HU")
  run_world u "$HU"
  same 'old-root skill link untouched' "$TMP/dotU/opencode/.opencode/skills/rex" "$(readlink "$OU/skills/rex")"
  same 'old-root plugin link untouched' "$TMP/dotU/opencode/.opencode/plugin" "$(readlink "$OU/plugins/mnemosyne")"
  check 'verify warned about the old-root skill link' grep -q 'WARN: .*/opencode/skills/rex -> .* left pointing into the old root' "$TMP/u.out"
  check 'verify warned about the old-root plugin link' grep -q 'WARN: .*/opencode/plugins/mnemosyne -> .* left pointing into the old root' "$TMP/u.out"
  check 'verify warned about the unwritable plugins dir' grep -q 'WARN: .*/opencode/plugins is not writable; plugin not linked' "$TMP/u.out"
  check 'verify warned about the unwritable skills dir' grep -q 'WARN: .*/opencode/skills is not writable; skills not linked' "$TMP/u.out"
  roll_world u "$HU"
  same 'links as before after rollback (unwritable dirs)' "$OLD_U" "$(links_list "$HU")"
  check 'unwritable dirs survive rollback' test -d "$OU/plugins" -a -d "$OU/skills"
  chmod 755 "$OU/plugins" "$OU/skills"
fi

echo '== a link to a wrong mnemosyne root fails the verify'
HW="$TMP/homeW"; build_world "$HW" "$TMP/dotW"
mkdir -p "$TMP/wrong/adapters/opencode"
echo '{}' > "$TMP/wrong/adapters/opencode/opencode.jsonc"
ln -s "$TMP/wrong/adapters/opencode/opencode.jsonc" "$HW/.config/opencode/opencode.jsonc"
if HOME="$HW" "$ROOT/cutover.sh" --source "$SRC" --skip-claude-check > "$TMP/w.out" 2>&1; then fail 'cutover passed with a wrong-root link'; else pass 'cutover failed'; fi
check 'verify failed on the wrong-root link' grep -q 'FAIL: .*/opencode/opencode.jsonc should resolve to' "$TMP/w.out"

echo '== a codex AGENTS.md directory is kept'
HCD="$TMP/homeCD"; build_world "$HCD" "$TMP/dotCD"
mkdir -p "$HCD/.codex/AGENTS.md"
echo 'mine' > "$HCD/.codex/AGENTS.md/keep"
HOME="$HCD" "$ROOT/cutover.sh" --source "$SRC" --skip-claude-check > "$TMP/cd.out" 2>&1 || { fail 'cutover with a codex AGENTS.md directory failed'; tail -20 "$TMP/cd.out"; }
check 'cutover passed' grep -q '^cutover OK' "$TMP/cd.out"
check 'verify warned about the codex directory' grep -q 'WARN: .*/.codex/AGENTS.md is a directory' "$TMP/cd.out"
same 'codex directory kept' 'mine' "$(cat "$HCD/.codex/AGENTS.md/keep")"
META_CD=$(ls -d "$HCD"/.agents-cutover-* | head -1)
HOME="$HCD" "$META_CD/rollback.sh" "$META_CD" > "$TMP/cd-rb.out" 2>&1 || { fail 'rollback with a codex AGENTS.md directory failed'; tail -20 "$TMP/cd-rb.out"; }
same 'codex directory still there after rollback' 'mine' "$(cat "$HCD/.codex/AGENTS.md/keep")"

echo '== rollback refuses when the backup is gone'
H2="$TMP/homeG"; build_world "$H2" "$TMP/dotG"
HOME="$H2" "$ROOT/cutover.sh" --source "$SRC" --skip-claude-check > "$TMP/g.out" 2>&1 || fail 'cutover in world G failed'
META_G=$(ls -d "$H2"/.agents-cutover-* | head -1)
mv "$(cat "$META_G/pre-move-path")" "$TMP/gone"
if HOME="$H2" "$META_G/rollback.sh" "$META_G" > "$TMP/g-rb.out" 2>&1; then fail 'rollback ran without a backup'; else pass 'rollback refused'; fi
check 'refusal says the backup is gone' grep -q 'is gone' "$TMP/g-rb.out"
check 'new ~/.agents left alone' test -e "$H2/.agents/.git"

echo '== a HOME with a space and an apostrophe'
HX="$TMP/home q'q"; STX="$HX/.config/mnemosyne/state/codex"
build_world "$HX" "$TMP/dotQ"
mkdir -p "$HX/.codex"
echo 'my_key = "mine"' >"$HX/.codex/config.toml"
HOME="$HX" "$SRC/adapters/codex/install.sh" >"$TMP/q-first.out" 2>&1 || { fail 'the earlier install failed (q)'; tail -20 "$TMP/q-first.out"; }
run_world q "$HX"
roll_world q "$HX"
earlier_installer_then_removal q "$TMP/q-rb.out"

# An alias file from before the cutover: it stays, and rollback says to remove it first.
alias_world () { # name, edit the config after the cutover (yes|no)
  codex_world "$1"
  echo 'my_key = "mine"' >"$HX/.codex/config.toml"
  HOME="$HX" "$SRC/adapters/codex/install.sh" >"$TMP/$1-first.out" 2>&1 || { fail "the earlier install failed ($1)"; tail -20 "$TMP/$1-first.out"; }
  mkdir -p "$HX/.config/mnemosyne"
  echo "$HX/.agents" >"$HX/.config/mnemosyne/root"
  run_world "$1" "$HX"
  if [[ "$2" == yes ]]; then echo 'edited = true' >>"$HX/.codex/config.toml"; fi
  roll_world "$1" "$HX"
  same "the alias file from before the cutover stays ($1)" "$HX/.agents" "$(cat "$HX/.config/mnemosyne/root")"
  check "the warning names it ($1)" grep -q 'WARNING: .*mnemosyne/root names .*does nothing until you remove that file' "$TMP/$1-rb.out"
}

echo '== an alias file from before the cutover, config edited'
alias_world RF yes
finish_steps "$TMP/RF-rb.out" >"$TMP/RF-finish.sh"
check 'its removal comes before the installer step' awk '/^  rm -f .*mnemosyne\/root$/ { rm = NR } /run the earlier Codex installer again/ { run = NR } END { exit !(rm && rm < run) }' "$TMP/RF-finish.sh"
check 'the finishing steps run (RF)' env HOME="$HX" bash -e "$TMP/RF-finish.sh"
HOME="$HX" "$SRC/adapters/codex/install.sh" >"$TMP/RF-again.out" 2>&1 || fail 'the earlier installer failed (RF)'
check 'the earlier installer did not skip codex (RF)' bash -c "! grep -q 'codex left alone' '$TMP/RF-again.out'"

echo '== an alias file from before the cutover, config unedited'
alias_world RG no
check 'the ending says to remove it' grep -q '^  rm -f .*mnemosyne/root$' "$TMP/RG-rb.out"

echo '== swap race: the second mv fails'
HE="$TMP/homeE"; build_world "$HE" "$TMP/dotE"
OLD_E=$(tree_list "$HE/.agents")
LINKS_E=$(links_list "$HE")
if MNEMOSYNE_CUTOVER_FAIL_AFTER_FIRST_MV=1 HOME="$HE" "$ROOT/cutover.sh" --source "$SRC" --skip-claude-check > "$TMP/e.out" 2>&1; then fail 'cutover ignored the test hook'; else pass 'cutover stopped after the first mv'; fi
check '~/.agents is missing after the first mv' test ! -e "$HE/.agents"
META_E=$(ls -d "$HE"/.agents-cutover-* | head -1)
check 'swapping marker written' test -e "$META_E/swapping"
check 'no swapped marker' test ! -e "$META_E/swapped"
mkdir -p "$HE/.config/mnemosyne/state/codex"
echo 'not the cutover' > "$HE/.config/mnemosyne/state/codex/keep"
echo "$TMP/otherclone" > "$HE/.config/mnemosyne/root"
HOME="$HE" "$META_E/rollback.sh" "$META_E" > "$TMP/e-rb.out" 2>&1 || { fail 'rollback after the failed second mv failed'; tail -20 "$TMP/e-rb.out"; }
same 'rollback restored ~/.agents' "$OLD_E" "$(tree_list "$HE/.agents")"
same 'rollback restored the old links' "$LINKS_E" "$(links_list "$HE")"
check 'a state made without an install is kept' test -f "$HE/.config/mnemosyne/state/codex/keep"
same 'an alias file written by no install of this cutover is kept' "$TMP/otherclone" "$(cat "$HE/.config/mnemosyne/root")"

echo '== dirty kb/private aborts with nothing changed'
HB="$TMP/homeB"; build_world "$HB" "$TMP/dotB"
echo 'edit' >> "$HB/.agents/kb/private/rules/ask-before-rotating-the-demo-key-v9.md"
beforeB=$(tree_list "$HB")
if HOME="$HB" "$ROOT/cutover.sh" --source "$SRC" --skip-claude-check > "$TMP/b.out" 2>&1; then fail 'cutover ran with a dirty private store'; else pass 'cutover aborted'; fi
check 'abort names the uncommitted changes' grep -q 'uncommitted changes' "$TMP/b.out"
same 'nothing changed' "$beforeB" "$(tree_list "$HB")"
check 'no meta dir' bash -c "! ls -d '$HB'/.agents-cutover-* >/dev/null 2>&1"

echo '== headless claude check (stub claude)'
STUB="$TMP/stub"; mkdir -p "$STUB"
cat > "$STUB/claude" <<'EOF'
#!/usr/bin/env bash
# stand-in for the claude CLI: the "hook" appends the command from the prompt to the command log
prompt="$2"
echo "stamp: echo ${prompt##* }" >> "$HOME/.claude/command-log.txt"
echo "${prompt##* }"
EOF
chmod +x "$STUB/claude"
HC="$TMP/homeC"; build_world "$HC" "$TMP/dotC"
PATH="$STUB:$PATH" HOME="$HC" "$ROOT/cutover.sh" --source "$SRC" > "$TMP/c.out" 2>&1 || { fail 'cutover with the claude check failed'; tail -20 "$TMP/c.out"; }
check 'claude check saw the hook marker' grep -q 'headless claude fired the PostToolUse Bash hook' "$TMP/c.out"

echo '== a failed verify prints the rollback command and exits non-zero'
cat > "$STUB/claude" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
HD="$TMP/homeD"; build_world "$HD" "$TMP/dotD"
OLD_D=$(tree_list "$HD/.agents")
LINKS_D=$(links_list "$HD")
if PATH="$STUB:$PATH" HOME="$HD" "$ROOT/cutover.sh" --source "$SRC" > "$TMP/d.out" 2>&1; then fail 'cutover passed with a silent claude'; else pass 'cutover exited non-zero'; fi
check 'failure printed the rollback command' grep -q 'rollback.sh' "$TMP/d.out"
check 'failure did not roll back by itself' test -e "$HD/.agents/.git"
META_D=$(ls -d "$HD"/.agents-cutover-* | head -1)
HOME="$HD" "$META_D/rollback.sh" "$META_D" > "$TMP/d-rb.out" 2>&1 || fail 'rollback after a failed verify failed'
same 'rollback restored the old tree' "$OLD_D" "$(tree_list "$HD/.agents")"
same 'rollback restored the old links' "$LINKS_D" "$(links_list "$HD")"

echo "Passed: $PASS, Failed: $FAIL"
[[ "$FAIL" -eq 0 ]]
