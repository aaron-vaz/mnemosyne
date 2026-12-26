#!/usr/bin/env bash
# Runs install.sh against fake homes. Never touches the real HOME.

set -euo pipefail

# Events log off: no child process may write to the real HOME's monitor state.
unset KB_EVENT_ACTOR KB_SESSION_ID KB_LEARN_CHILD CLAUDECODE KB_EVENTS_TS KB_EVENTS_LOG
export KB_EVENTS=off
export MNEMOSYNE_SYNC=off

export GIT_CONFIG_NOSYSTEM=1
unset CODEX_HOME
# install.sh starts a semantic index refresh when the venv exists: no developer override may point it at a real one.
unset KB_SEMANTIC_PYTHON KB_SEMANTIC_HOME KB_SEMANTIC_CACHE KB_HEALTH_ROOT KB_HEALTH_PYTHON KB_PRIVATE_DIR XDG_STATE_HOME

ROOT=$(cd "$(dirname "$0")/.." && pwd -P)
PASS=0
FAIL=0
TMP=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$TMP"' EXIT

# The real binary, resolved before PATH changes and past any version-manager shim.
NODE=$(node -p process.execPath 2>/dev/null || true)

# PATH with any real `codex` hidden: a directory that holds one is replaced by links to everything else in it.
codex_free_path () { # scratch dir
  local dir entry out="" n=0 IFS=:
  for dir in $PATH; do
    if [[ -e "$dir/codex" ]]; then
      n=$((n + 1))
      mkdir -p "$1/$n"
      for entry in "$dir"/*; do
        [[ "${entry##*/}" == codex ]] || ln -s "$entry" "$1/$n/"
      done
      dir="$1/$n"
    fi
    out="$out${out:+:}$dir"
  done
  printf '%s' "$out"
}
PATH=$(codex_free_path "$TMP/no-codex")
export PATH

pass () { PASS=$((PASS + 1)); echo "  PASS: $1"; }
fail () { FAIL=$((FAIL + 1)); echo "  FAIL: $1"; }
check () { # description, command...
  local desc="$1"; shift
  if "$@" >/dev/null 2>&1; then pass "$desc"; else fail "$desc"; fi
}

if command -v shellcheck >/dev/null 2>&1; then
  check 'shellcheck' shellcheck "$ROOT/install.sh" "$ROOT/adapters/claude/install.sh" \
    "$ROOT/adapters/claude/link-skills.sh" \
    "$ROOT/adapters/claude/link-items.sh" "$ROOT/adapters/claude/overlay-lib.sh" "$ROOT/kb/clone.sh" "$ROOT/adapters/opencode/install.sh" "$ROOT/adapters/codex/install.sh" "$ROOT/kb/install.sh" \
    "$ROOT/kb/leakcheck/leakcheck-install"
else
  echo '  shellcheck not installed, skipped'
fi

# fake claude: records each call, so the plugin step never reaches a real install.
# FAKE_CLAUDE_STATE is a JSON array of {name, path}: the registered marketplaces (unset or missing: none).
mkdir -p "$TMP/bin"
cat > "$TMP/bin/claude" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "${FAKE_CLAUDE_LOG:?}"
state="${FAKE_CLAUDE_STATE:-/nonexistent}"
[[ -f "$state" ]] || state=""
touch_settings () { # like the real one, record the marketplace's absolute path in user settings
  [[ -f "$HOME/.claude/settings.json" ]] || return 0
  updated=$(jq --arg p "$1" '.extraKnownMarketplaces["mnemosyne"] = {source: {source: "directory", path: $p}}' "$HOME/.claude/settings.json")
  printf '%s\n' "$updated" > "$HOME/.claude/settings.json"
}
if [[ "$1 $2" == "plugin install" && -n "${FAKE_CLAUDE_FAIL_INSTALL:-}" && "$3" == *"$FAKE_CLAUDE_FAIL_INSTALL"* ]]; then exit 1; fi
case "$1 $2 $3" in
  "plugin marketplace list")
    if [[ -n "$state" ]]; then cat "$state"; else echo '[]'; fi ;;
  "plugin marketplace add")
    touch_settings "$4"
    if [[ -n "$state" ]]; then
      jq --arg p "$4" '. + [{name: "mnemosyne", path: $p}]' "$state" > "$state.new" && mv "$state.new" "$state"
    fi ;;
  "plugin marketplace remove")
    touch_settings "removed"
    if [[ -n "$state" ]]; then
      jq --arg n "$4" 'map(select(.name != $n))' "$state" > "$state.new" && mv "$state.new" "$state"
    fi ;;
esac
exit 0
EOF
chmod +x "$TMP/bin/claude"
export MNEMOSYNE_CLAUDE_BIN="$TMP/bin/claude" FAKE_CLAUDE_LOG="$TMP/claude.log"
: > "$FAKE_CLAUDE_LOG"

# fake launchctl, systemctl and osascript first on PATH: a fake HOME must never reach the real ones
for tool in launchctl systemctl osascript; do
  printf '#!/bin/bash\nprintf "%%s\\n" "%s $*" >> "${FAKE_SCHEDULE_LOG:?}"\n' "$tool" > "$TMP/bin/$tool"
  chmod +x "$TMP/bin/$tool"
done
export PATH="$TMP/bin:$PATH" FAKE_SCHEDULE_LOG="$TMP/schedule.log"
: > "$FAKE_SCHEDULE_LOG"
unset KB_LEARN_TEST CLAUDE_CONFIG_DIR

make_home () { # fake home dir
  local home="$1"
  mkdir -p "$home/Code/shell/mnemosyne"
  git -C "$ROOT" ls-files -co --exclude-standard -z | (cd "$ROOT" && cpio -pdm0 "$home/Code/shell/mnemosyne" 2>/dev/null)
}
snapshot () { find "$1" -path "$1/Code/shell/mnemosyne/kb/private" -prune -o -ls | sed "s|$1|HOME|g" | sort; }

H1="$TMP/home1"
make_home "$H1"
mkdir -p "$H1/.claude" "$H1/.opencode" "$H1/.config/opencode" "$H1/.config/mnemosyne"

mkdir -p "$TMP/privsrc"
git -C "$TMP/privsrc" init -q
echo '# private' > "$TMP/privsrc/note.md"
git -C "$TMP/privsrc" add note.md
git -C "$TMP/privsrc" -c user.name=t -c user.email=t@example.invalid commit -q -m init
git clone -q --bare "$TMP/privsrc" "$TMP/private.git"
echo "$TMP/private.git" > "$H1/.config/mnemosyne/private-url"

A="$H1/Code/shell/mnemosyne"
echo '== dry run'
before=$(snapshot "$H1")
HOME="$H1" "$A/install.sh" --dry-run > "$TMP/dry.out" 2>&1 || true
after=$(snapshot "$H1")
if [[ "$before" == "$after" ]]; then pass 'dry run changes nothing'; else fail 'dry run changed the filesystem'; fi
check 'dry run printed "would link"' grep -q 'would link' "$TMP/dry.out"
check 'dry run calls no claude command' test ! -s "$FAKE_CLAUDE_LOG"
check 'dry run says would install the plugin' grep -q 'would add the marketplace' "$TMP/dry.out"
check 'dry run lists the schedule step' grep -q 'would write .*dev.mnemosyne.kb-learn.plist' "$TMP/dry.out"
check 'dry run creates no job file' test ! -e "$H1/Library/LaunchAgents"

echo '== real run'
HOME="$H1" "$A/install.sh" > "$TMP/run1.out" 2>&1 || fail 'install.sh failed'

expect_link () { # link path, expected target
  local link="$1" target="$2"
  if [[ -L "$link" && "$(readlink "$link")" == "$target" && -e "$link" ]]; then
    pass "$link -> $target"
  else
    fail "$link should link to $target"
  fi
}
C="$A/adapters/claude"
expect_link "$H1/.claude/CLAUDE.md" "$C/CLAUDE.md"
expect_link "$H1/.claude/persona.md" "$A/global/persona.md"
for f in settings.json mcp.json README.md; do expect_link "$H1/.claude/$f" "$C/$f"; done
for d in agents hooks rules references scripts startup tests workflows; do expect_link "$H1/.claude/$d" "$C/$d"; done
if [[ "$(uname -s)" == Darwin ]]; then
  expect_link "$H1/.claude/skills" "$A/skills"
else
  # off macOS install.sh runs link-skills.sh: a real directory with one link per skill
  check '~/.claude/skills is a real directory' bash -c "[[ -d '$H1/.claude/skills' && ! -L '$H1/.claude/skills' ]]"
  for skill in "$A"/skills/*; do
    [[ -e "$skill" ]] || continue
    case "$(basename "$skill")" in .*|*.bak) continue ;; esac
    expect_link "$H1/.claude/skills/$(basename "$skill")" "$skill"
  done
fi
expect_link "$H1/.claude/kb" "$A/kb"
expect_link "$H1/.mcp.json" "$C/mcp.json"
expect_link "$H1/.opencode/kb" "$A/kb"
O="$A/adapters/opencode"
for f in AGENTS.md settings.json opencode.jsonc; do expect_link "$H1/.config/opencode/$f" "$O/$f"; done
expect_link "$H1/.config/opencode/plugins/mnemosyne" "$O/plugin"
check 'opencode.json is not linked' test ! -e "$H1/.config/opencode/opencode.json" -a ! -L "$H1/.config/opencode/opencode.json"
for d in skills snippet learnings; do expect_link "$H1/.config/opencode/$d" "$O/$d"; done
for d in sessions learnings logs ideas costs; do check "~/.claude/$d exists" test -d "$H1/.claude/$d"; done
check 'no ~/.claude/AGENTS.md' test ! -e "$H1/.claude/AGENTS.md"
check 'no ~/.claude/.gitignore' test ! -e "$H1/.claude/.gitignore"
check 'kb/private is a git clone' git -C "$A/kb/private" rev-parse --git-dir
check 'kb/private has the private file' test -f "$A/kb/private/note.md"
check 'CLAUDE.md imports resolve against the link target' test -f "$(dirname "$(readlink "$H1/.claude/CLAUDE.md")")/../../global/AGENTS.md"

check 'marketplace added from the repo root' grep -qx "plugin marketplace add $A --scope user" "$FAKE_CLAUDE_LOG"
check 'repo settings.json left as it was (no machine path)' cmp -s "$ROOT/adapters/claude/settings.json" "$C/settings.json"
check 'hooks plugin installed' grep -qx 'plugin install mnemosyne@mnemosyne --scope user' "$FAKE_CLAUDE_LOG"
check 'settings.json enables the plugin' jq -e '.enabledPlugins["mnemosyne@mnemosyne"] == true' "$C/settings.json"
check 'settings.json has no hooks (they are in the plugin)' jq -e 'has("hooks") | not' "$C/settings.json"
check 'marketplace source is the plugin dir' test -f "$A/$(jq -r '.plugins[] | select(.name == "mnemosyne") | .source' "$A/.claude-plugin/marketplace.json")/.claude-plugin/plugin.json"
missing=$(jq -r '.hooks[][].hooks[].command // empty' "$C/plugin/hooks/hooks.json" \
  | grep -o '"${CLAUDE_PLUGIN_ROOT}"/[^ ]*' | sed 's|"${CLAUDE_PLUGIN_ROOT}"|'"$C/plugin"'|' \
  | while read -r f; do [[ -f "$f" ]] || echo "$f"; done)
if [[ -z "$missing" ]]; then pass 'every plugin hook script exists'; else fail "plugin hook scripts missing: $missing"; fi

echo '== opencode links every tracked shared skill'
tracked=0
while IFS= read -r path; do
  skill=$(basename "$(dirname "$path")")
  link="$ROOT/adapters/opencode/skills/$skill"
  tracked=$((tracked + 1))
  check "opencode skill link: $skill" bash -c '[[ -L "$1" && "$(readlink "$1")" == "$2" && -f "$1/SKILL.md" ]]' _ "$link" "../../../skills/$skill"
done < <(git -C "$ROOT" ls-files 'skills/*/SKILL.md')
check 'tracked shared skills were found' test "$tracked" -gt 0

echo '== second run'
before=$(snapshot "$H1")
HOME="$H1" "$A/install.sh" > "$TMP/run2.out" 2>&1 || fail 'second install.sh failed'
after=$(snapshot "$H1")
if [[ "$before" == "$after" ]]; then pass 'second run changes nothing'; else fail 'second run changed the filesystem'; fi
check 'second run says already linked' grep -q 'ok, already linked' "$TMP/run2.out"
if grep -v 'already linked' "$TMP/run2.out" | grep -q ' linked$'; then fail 'second run created a link'; else pass 'second run created no link'; fi

echo '== KB search'
if HOME="$H1" "$A/kb/search-kb.sh" --no-private --type feedback --brief > "$TMP/search.out" 2>&1 && [[ -s "$TMP/search.out" ]]; then
  pass 'search-kb.sh returns rows'
else
  fail 'search-kb.sh returned nothing or failed'
fi

echo '== conflicts and missing private-url'
H2="$TMP/home2"
make_home "$H2"
mkdir -p "$H2/.claude"
echo 'mine' > "$H2/.claude/README.md"
ln -s /elsewhere "$H2/.claude/settings.json"
echo 'mine' > "$H2/.claude/AGENTS.md"
HOME="$H2" "$H2/Code/shell/mnemosyne/install.sh" > "$TMP/home2.out" 2>&1 || fail 'install.sh failed in home2'
check 'regular file README.md untouched' test "$(cat "$H2/.claude/README.md")" = mine
check 'README.md still a regular file' test ! -L "$H2/.claude/README.md"
check 'warning for README.md' grep -q "README.md exists and is not a symlink" "$TMP/home2.out"
check 'foreign symlink untouched' test "$(readlink "$H2/.claude/settings.json")" = /elsewhere
check 'warning for foreign symlink' grep -q 'settings.json is a symlink to /elsewhere' "$TMP/home2.out"
check 'AGENTS.md load-twice warning' grep -q 'load twice' "$TMP/home2.out"
check 'AGENTS.md left in place' test "$(cat "$H2/.claude/AGENTS.md")" = mine
check 'missing private-url warning' grep -q 'private-url does not exist' "$TMP/home2.out"
check 'kb/private not created' test ! -e "$H2/Code/shell/mnemosyne/kb/private"
check 'other links still made' test -L "$H2/.claude/CLAUDE.md"

echo '== root outside ~/Code/shell/mnemosyne'
H3="$TMP/home3"
mkdir -p "$H3/.claude"
make_home "$H3"
mv "$H3/Code/shell/mnemosyne" "$H3/elsewhere"
HOME="$H3" MNEMOSYNE_CLAUDE_BIN="$TMP/no-such-claude" "$H3/elsewhere/install.sh" > "$TMP/home3.out" 2>&1 || fail 'install.sh failed in home3'
check 'no claude: plugin step only warns' grep -q 'hooks plugin not installed' "$TMP/home3.out"
ELSEWHERE=$(cd "$H3/elsewhere" && pwd -P)
check 'a root outside ~/Code/shell/mnemosyne with no alias is reported, not warned about' grep -q "installed from $ELSEWHERE" "$TMP/home3.out"
check 'no root warning without a registered alias' bash -c '! grep -q "already installed from" "$1"' _ "$TMP/home3.out"
check 'the alias file names the root' test "$(cat "$H3/.config/mnemosyne/root")" = "$ELSEWHERE"
check 'the alias file is mode 644' test "$(ls -l "$H3/.config/mnemosyne/root" | cut -c1-10)" = '-rw-r--r--'
check 'links point into the clone' test "$(readlink "$H3/.claude/CLAUDE.md")" = "$ELSEWHERE/adapters/claude/CLAUDE.md"

echo '== second clone while the alias names another root'
cp -R "$H3/elsewhere" "$H3/second"
SECOND=$(cd "$H3/second" && pwd -P)
ALIAS_BEFORE=$(cat "$H3/.config/mnemosyne/root")
HOME="$H3" MNEMOSYNE_CLAUDE_BIN="$TMP/no-such-claude" "$H3/second/install.sh" > "$TMP/home3b.out" 2>&1 || fail 'second clone install.sh failed in home3'
check 'warns that another root is installed and names the switch' grep -q "already installed from $ELSEWHERE.*$SECOND/install.sh --adopt" "$TMP/home3b.out"
check 'existing links to the other root are left alone' test "$(readlink "$H3/.claude/CLAUDE.md")" = "$ELSEWHERE/adapters/claude/CLAUDE.md"
check 'the skipped link is reported as another mnemosyne root' grep -q 'another mnemosyne root' "$TMP/home3b.out"
check 'the alias file is not taken over' test "$(cat "$H3/.config/mnemosyne/root")" = "$ALIAS_BEFORE"

echo '== second clone once the alias names it'
printf '%s\n' "$SECOND" > "$H3/.config/mnemosyne/root"
HOME="$H3" MNEMOSYNE_CLAUDE_BIN="$TMP/no-such-claude" "$H3/second/install.sh" > "$TMP/home3c.out" 2>&1 || fail 'registered second clone install.sh failed in home3'
check 'links move to the registered clone' test "$(readlink "$H3/.claude/CLAUDE.md")" = "$SECOND/adapters/claude/CLAUDE.md"
check 'no root warning for the registered clone' bash -c '! grep -q "already installed from" "$1"' _ "$TMP/home3c.out"

echo '== leak-check hook step'
check 'no public-repos list: hint printed' grep -q 'leak-check pre-push hook: list repos' "$TMP/home2.out"
check 'no public-repos list: nothing created' test ! -e "$H2/.config/mnemosyne/public-repos"
H4="$TMP/home4"
make_home "$H4"
mkdir -p "$H4/.claude" "$H4/.config/mnemosyne" "$TMP/pubrepo"
git -C "$TMP/pubrepo" init -q
echo "$TMP/pubrepo" > "$H4/.config/mnemosyne/public-repos"
HOME="$H4" "$H4/Code/shell/mnemosyne/install.sh" --dry-run > "$TMP/home4-dry.out" 2>&1 || fail 'dry run failed in home4'
check 'dry run does not link the hook' test ! -e "$TMP/pubrepo/.git/hooks/pre-push"
check 'dry run says would link the hook' grep -q 'would link .*pre-push' "$TMP/home4-dry.out"
HOME="$H4" "$H4/Code/shell/mnemosyne/install.sh" > "$TMP/home4.out" 2>&1 || fail 'install.sh failed in home4'
check 'pre-push hook linked' test "$(readlink "$TMP/pubrepo/.git/hooks/pre-push")" = "$(cd "$H4/Code/shell/mnemosyne" && pwd -P)/kb/leakcheck/pre-push"
HOME="$H4" "$H4/Code/shell/mnemosyne/install.sh" > "$TMP/home4b.out" 2>&1 || fail 'second install.sh failed in home4'
check 'second run: hook already installed' grep -q 'already installed' "$TMP/home4b.out"

echo '== dangling hook link'
PUB="$TMP/pubrepo"
HK="$PUB/.git/hooks/pre-push"
LI="$H4/Code/shell/mnemosyne/kb/leakcheck/leakcheck-install"
rm -f "$HK"
ln -s "$TMP/moved-away/kb/leakcheck/pre-push" "$HK"
rc=0; HOME="$H4" "$LI" status "$PUB" > "$TMP/status-broken.out" 2>&1 || rc=$?
check 'status reports BROKEN for a dangling link' grep -q 'BROKEN' "$TMP/status-broken.out"
check 'status exits non-zero for a dangling link' test "$rc" -ne 0
rc=0; HOME="$H4" "$LI" install "$PUB" > "$TMP/relink.out" 2>&1 || rc=$?
check 'install relinks a stale link' grep -q 'relinked' "$TMP/relink.out"
check 'relink message shows the old target' grep -qF "was $TMP/moved-away/kb/leakcheck/pre-push" "$TMP/relink.out"
check 'install after a stale link exits 0' test "$rc" -eq 0
check 'relinked hook points at this mnemosyne' test "$(readlink "$HK")" = "$(cd "$H4/Code/shell/mnemosyne" && pwd -P)/kb/leakcheck/pre-push"
rc=0; HOME="$H4" "$LI" status "$PUB" > "$TMP/status-ok.out" 2>&1 || rc=$?
check 'status is clean after relink' test "$rc" -eq 0
rm -f "$HK"
rc=0; HOME="$H4" "$LI" status "$PUB" > "$TMP/status-none.out" 2>&1 || rc=$?
check 'status exits non-zero when not installed' test "$rc" -ne 0
echo '#!/bin/sh' > "$PUB/.git/hooks/pre-push.chained"
rc=0; HOME="$H4" "$LI" install "$PUB" > "$TMP/orphan.out" 2>&1 || rc=$?
check 'install refuses an orphan pre-push.chained' test "$rc" -ne 0
check 'orphan refusal creates no link' test ! -e "$HK"
rm -f "$PUB/.git/hooks/pre-push.chained"

echo '== unattended reviewer job'
check 'owner install writes the job file' test -f "$H3/Library/LaunchAgents/dev.mnemosyne.kb-learn.plist"
check 'the job runs the stable path, never the clone path' grep -qF "<string>$H3/.config/mnemosyne/home/kb/kb-learn</string>" "$H3/Library/LaunchAgents/dev.mnemosyne.kb-learn.plist"
check 'the job file never names a clone path' bash -c '! grep -qF "$1" "$2"' _ "$ELSEWHERE" "$H3/Library/LaunchAgents/dev.mnemosyne.kb-learn.plist"
check 'a non-owner clone does not touch the job' bash -c '! grep -q "dev.mnemosyne.kb-learn\|mnemosyne-kb-learn" "$1"' _ "$TMP/home3b.out"
check 'a fake HOME never reaches launchctl or systemctl' test ! -s "$FAKE_SCHEDULE_LOG"
HOME="$H3" MNEMOSYNE_CLAUDE_BIN="$TMP/no-such-claude" "$H3/second/install.sh" --dry-run > "$TMP/home3d.out" 2>&1 || fail 'dry run failed in home3'
check 'the owner dry run reports the job as current' grep -q 'dev.mnemosyne.kb-learn.plist is current' "$TMP/home3d.out"
H6="$TMP/home6"
make_home "$H6"
mkdir -p "$H6/.claude"
KB_LEARN_TEST=1 HOME="$H6" "$H6/Code/shell/mnemosyne/install.sh" > "$TMP/home6.out" 2>&1 || fail 'install.sh failed in home6'
check 'with calls allowed the job is bootstrapped' grep -q "^launchctl bootstrap gui/$(id -u) $H6/Library/LaunchAgents/dev.mnemosyne.kb-learn.plist$" "$FAKE_SCHEDULE_LOG"
: > "$FAKE_SCHEDULE_LOG"
KB_LEARN_TEST=1 HOME="$H6" "$H6/Code/shell/mnemosyne/install.sh" > "$TMP/home6b.out" 2>&1 || fail 'second install.sh failed in home6'
check 'a second install does not bootstrap again' bash -c '! grep -q bootstrap "$1"' _ "$FAKE_SCHEDULE_LOG"
cp "$H6/Library/LaunchAgents/dev.mnemosyne.kb-learn.plist" "$TMP/plist.before"
echo 'foreign' > "$H6/Library/LaunchAgents/dev.mnemosyne.kb-learn.plist"
KB_LEARN_TEST=1 HOME="$H6" "$H6/Code/shell/mnemosyne/install.sh" > "$TMP/home6c.out" 2>&1 || fail 'install.sh failed over a foreign job file'
check 'a foreign job file is left alone and the install still succeeds' test "$(cat "$H6/Library/LaunchAgents/dev.mnemosyne.kb-learn.plist")" = foreign
check 'a foreign job file is warned about' grep -q 'not managed by mnemosyne' "$TMP/home6c.out"

# Fake homes for the install runs below.
absent () { [[ ! -e "$1" && ! -L "$1" ]]; }
fake_clone () { # dir: the files that mark a mnemosyne clone, for a root that only needs to be recognised
  mkdir -p "$1/kb" "$1/adapters/claude" "$1/.claude-plugin"
  touch "$1/kb/search-kb.sh" "$1/adapters/claude/install.sh"
  echo '{"name": "mnemosyne"}' > "$1/.claude-plugin/marketplace.json"
}
run_install () { # home, output file, install.sh args...
  local home="$1" out="$2"; shift 2
  HOME="$home" "$home/Code/shell/mnemosyne/install.sh" "$@" > "$out" 2>&1 || fail "install.sh failed in $home"
}
new_home () { # home: a fake home with a clone and an empty ~/.claude
  make_home "$1"
  mkdir -p "$1/.claude"
}

echo '== plugin steps'
HS="$TMP/plugin1"
new_home "$HS"
AS="$HS/Code/shell/mnemosyne"
export FAKE_CLAUDE_STATE="$TMP/state-plugin.json"
echo '[]' > "$FAKE_CLAUDE_STATE"
: > "$FAKE_CLAUDE_LOG"
run_install "$HS" "$TMP/plugin1.out"
check 'plugin: list, add, install, in that order, and no remove' bash -c '[[ "$(cat "$1")" == "$2" ]]' _ "$FAKE_CLAUDE_LOG" "plugin marketplace list --json
plugin marketplace add $AS --scope user
plugin install mnemosyne@mnemosyne --scope user
plugin install mnemosyne-agents@mnemosyne --scope user
plugin install mnemosyne-health@mnemosyne --scope user"
check 'fresh install: no cache line' bash -c '! grep -q "subagent cache" "$1"' _ "$TMP/plugin1.out"
cp -R "$HS/.claude" "$TMP/plugin1.before"
: > "$FAKE_CLAUDE_LOG"
run_install "$HS" "$TMP/plugin1b.out"
check 'second run: the mods are installed again, harmlessly' grep -qx 'plugin install mnemosyne-health@mnemosyne --scope user' "$FAKE_CLAUDE_LOG"
check 'second run: nothing about the cache' bash -c '! grep -q "subagent cache" "$1"' _ "$TMP/plugin1b.out"
check 'second run: ~/.claude unchanged' diff -r "$TMP/plugin1.before" "$HS/.claude"

echo '== old layout: the subagent cache is removed'
HO="$TMP/oldlayout"
new_home "$HO"
mkdir -p "$HO/.claude/state/subagents" "$HO/.claude/state/other"
echo x > "$HO/.claude/state/subagents/a.json"
echo keep > "$HO/.claude/state/other/k"
: > "$FAKE_CLAUDE_LOG"
run_install "$HO" "$TMP/old1.out"
check 'old layout: cache dir deleted' test ! -e "$HO/.claude/state/subagents"
check 'old layout: sibling state kept' test "$(cat "$HO/.claude/state/other/k")" = keep
check 'old layout: exactly one cache line' test "$(grep -c 'old subagent cache' "$TMP/old1.out")" = 1
run_install "$HO" "$TMP/old2.out"
check 'migrated machine: second run prints nothing about the cache' bash -c '! grep -q "subagent cache" "$1"' _ "$TMP/old2.out"

echo '== old layout: CLAUDE_CONFIG_DIR names the cache location'
HC="$TMP/cfgdir"
new_home "$HC"
mkdir -p "$HC/cfg/state/subagents" "$HC/.claude/state/subagents"
echo x > "$HC/cfg/state/subagents/a"
: > "$FAKE_CLAUDE_LOG"
CLAUDE_CONFIG_DIR="$HC/cfg" run_install "$HC" "$TMP/cfgdir.out"
check 'config dir: cache under CLAUDE_CONFIG_DIR deleted' test ! -e "$HC/cfg/state/subagents"
check 'config dir: names that path' grep -qF "old subagent cache $HC/cfg/state/subagents deleted" "$TMP/cfgdir.out"

echo '== another clone owns the install: the cache stays and the message names both plugin kinds'
HX="$TMP/cacheother"
new_home "$HX"
OTHER3="$TMP/other-clone3"
mkdir -p "$OTHER3/kb" "$HX/.config/mnemosyne" "$HX/.claude/state/subagents"
fake_clone "$OTHER3"
echo "$OTHER3" > "$HX/.config/mnemosyne/root"
: > "$FAKE_CLAUDE_LOG"
run_install "$HX" "$TMP/cacheother.out"
check 'other owner: cache kept' test -d "$HX/.claude/state/subagents"
check 'other owner: no cache line' bash -c '! grep -q "subagent cache" "$1"' _ "$TMP/cacheother.out"
check 'other owner: hooks and mod plugins left as registered' grep -qF 'hooks and mod plugins left as registered from' "$TMP/cacheother.out"

echo '== old layout: dry run keeps the cache and says so'
HDR="$TMP/olddry"
new_home "$HDR"
mkdir -p "$HDR/.claude/state/subagents"
: > "$FAKE_CLAUDE_LOG"
run_install "$HDR" "$TMP/olddry.out" --dry-run
check 'dry run: cache still there' test -d "$HDR/.claude/state/subagents"
check 'dry run: says it would delete the cache' grep -q 'would delete the old subagent cache' "$TMP/olddry.out"
check 'dry run: lists the mods' grep -q 'would install mnemosyne-agents@mnemosyne' "$TMP/olddry.out"
check 'dry run: calls no claude command' test ! -s "$FAKE_CLAUDE_LOG"

echo '== a mod plugin install failure only warns'
HF="$TMP/modfail"
new_home "$HF"
: > "$FAKE_CLAUDE_LOG"
FAKE_CLAUDE_FAIL_INSTALL=mnemosyne-agents run_install "$HF" "$TMP/modfail.out"
check 'mod failure: hooks plugin still installed' grep -q 'hooks plugin mnemosyne@mnemosyne installed' "$TMP/modfail.out"
check 'mod failure: warns about the agents mod' grep -q 'mod plugin not installed.*mnemosyne-agents' "$TMP/modfail.out"
check 'mod failure: the health mod is still installed' grep -q 'mod plugin mnemosyne-health@mnemosyne installed' "$TMP/modfail.out"
FAKE_CLAUDE_FAIL_INSTALL=mnemosyne-health run_install "$HF" "$TMP/modfail2.out"
check 'mod failure: warns about the health mod' grep -q 'mod plugin not installed.*mnemosyne-health' "$TMP/modfail2.out"
check 'mods enabled in the repo settings.json' jq -e '.enabledPlugins["mnemosyne-agents@mnemosyne"] == true and .enabledPlugins["mnemosyne-health@mnemosyne"] == true and (has("subagentStatusLine") | not)' "$ROOT/adapters/claude/settings.json"
check 'marketplace lists the mods' jq -e '[.plugins[].name] | index("mnemosyne-agents") and index("mnemosyne-health")' "$ROOT/.claude-plugin/marketplace.json"

echo '== plugin steps keep the repo settings.json bytes'
HS="$TMP/plugin2"
new_home "$HS"
ln -s "$HS/Code/shell/mnemosyne/adapters/claude/settings.json" "$HS/.claude/settings.json"
echo '[]' > "$FAKE_CLAUDE_STATE"
: > "$FAKE_CLAUDE_LOG"
run_install "$HS" "$TMP/plugin2.out"
check 'settings guard: the fake added through the linked settings' grep -q 'marketplace add' "$FAKE_CLAUDE_LOG"
check 'settings guard: the clone settings.json bytes are restored' cmp -s "$ROOT/adapters/claude/settings.json" "$HS/Code/shell/mnemosyne/adapters/claude/settings.json"
unset FAKE_CLAUDE_STATE
: > "$FAKE_CLAUDE_LOG"

echo '== dangling links to a removed clone'
HD="$TMP/dangle"
new_home "$HD"
mkdir -p "$HD/.config/opencode" "$HD/.claude/skills" "$TMP/live-foreign"
AD="$HD/Code/shell/mnemosyne"
ln -s /gone/old-clone/adapters/claude/CLAUDE.md "$HD/.claude/CLAUDE.md"
ln -s /gone/clone/global/persona.md "$HD/.claude/persona.md"
ln -s /gone/other/settings.json "$HD/.claude/settings.json"
ln -s "$TMP/live-foreign" "$HD/.claude/hooks"
echo mine > "$HD/.claude/README.md"
ln -s /gone/old-clone/old-thing "$HD/.claude/old-thing"
ln -s /gone/old-clone/skills/old-skill "$HD/.claude/skills/old-skill"
ln -s /gone/other/unrelated "$HD/.claude/skills/unrelated"
ln -s /gone/old-clone/adapters/opencode/AGENTS.md "$HD/.config/opencode/AGENTS.md"
before=$(snapshot "$HD")
run_install "$HD" "$TMP/dangle-dry.out" --dry-run
after=$(snapshot "$HD")
if [[ "$before" == "$after" ]]; then pass 'dangling: dry run changes nothing'; else fail 'dangling: dry run changed the filesystem'; fi
check 'dangling: dry run says would replace the CLAUDE.md link' grep -qF "would replace dangling link $HD/.claude/CLAUDE.md (was -> /gone/old-clone/adapters/claude/CLAUDE.md)" "$TMP/dangle-dry.out"
check 'dangling: dry run says would replace a managed link' grep -qF "would replace dangling link $HD/.claude/persona.md (was -> /gone/clone/global/persona.md)" "$TMP/dangle-dry.out"
check 'dangling: dry run says would replace the opencode link' grep -qF "would replace dangling link $HD/.config/opencode/AGENTS.md" "$TMP/dangle-dry.out"

run_install "$HD" "$TMP/dangle-run1.out"
CD=$(cd "$AD" && pwd -P)
expect_link "$HD/.claude/CLAUDE.md" "$CD/adapters/claude/CLAUDE.md"
expect_link "$HD/.claude/persona.md" "$CD/global/persona.md"
expect_link "$HD/.config/opencode/AGENTS.md" "$CD/adapters/opencode/AGENTS.md"
check 'dangling: a link into the old clone at a managed name is replaced' grep -qF "replaced dangling link $HD/.claude/CLAUDE.md (was -> /gone/old-clone/adapters/claude/CLAUDE.md)" "$TMP/dangle-run1.out"
check 'dangling: a link into another path at a managed name is replaced' grep -qF "replaced dangling link $HD/.claude/persona.md (was -> /gone/clone/global/persona.md)" "$TMP/dangle-run1.out"
check 'dangling: dangling link at an unmanaged name stays' test "$(readlink "$HD/.claude/skills/unrelated")" = /gone/other/unrelated
check 'dangling: a dangling link at an unmanaged top-level name stays' test "$(readlink "$HD/.claude/old-thing")" = /gone/old-clone/old-thing
check 'dangling: a dangling link at an unmanaged skill name stays' test "$(readlink "$HD/.claude/skills/old-skill")" = /gone/old-clone/skills/old-skill
check 'dangling: foreign dangling link at a managed name stays' test "$(readlink "$HD/.claude/settings.json")" = /gone/other/settings.json
check 'dangling: foreign dangling link at a managed name warns' grep -qF "settings.json is a symlink to /gone/other/settings.json" "$TMP/dangle-run1.out"
check 'dangling: live foreign link stays' test "$(readlink "$HD/.claude/hooks")" = "$TMP/live-foreign"
check 'dangling: live foreign link warns' grep -qF "hooks is a symlink to $TMP/live-foreign" "$TMP/dangle-run1.out"
check 'dangling: real file stays' test "$(cat "$HD/.claude/README.md")" = mine
check 'dangling: real file warns' grep -qF "README.md exists and is not a symlink" "$TMP/dangle-run1.out"

run_install "$HD" "$TMP/dangle-run2.out"
check 'dangling: second run is silent about dangling links' bash -c '! grep -q "dangling" "$1"' _ "$TMP/dangle-run2.out"

echo '== dangling links: another clone owns the install'
HO="$TMP/dangle-other"
new_home "$HO"
OTHER2="$TMP/other-clone2"
mkdir -p "$OTHER2/kb" "$HO/.config/mnemosyne"
fake_clone "$OTHER2"
echo "$OTHER2" > "$HO/.config/mnemosyne/root"
ln -s /gone/old-clone/adapters/claude/CLAUDE.md "$HO/.claude/CLAUDE.md"
ln -s /gone/old-clone/old "$HO/.claude/old-thing"
run_install "$HO" "$TMP/dangle-other.out"
check 'other owner: dangling link at a managed name stays' test "$(readlink "$HO/.claude/CLAUDE.md")" = /gone/old-clone/adapters/claude/CLAUDE.md
check 'other owner: a dangling link at an unmanaged name stays' test -L "$HO/.claude/old-thing"

echo '== dangling links: link-skills.sh on its own (the Linux per-skill path)'
HK2="$TMP/dangle-skills"
make_home "$HK2"
mkdir -p "$HK2/.claude/skills"
AK="$HK2/Code/shell/mnemosyne"
CK=$(cd "$AK" && pwd -P)
first_skill=""
for skill in "$CK"/skills/*; do
  case "$(basename "$skill")" in .*|*.bak) continue ;; esac
  first_skill=$(basename "$skill")
  break
done
ln -s "/gone/clone/skills/$first_skill" "$HK2/.claude/skills/$first_skill"
before=$(snapshot "$HK2")
HOME="$HK2" "$AK/adapters/claude/link-skills.sh" --dry-run > "$TMP/dangle-skills-dry.out" 2>&1 || fail 'link-skills.sh --dry-run failed'
after=$(snapshot "$HK2")
if [[ "$before" == "$after" ]]; then pass 'link-skills: dry run changes nothing'; else fail 'link-skills: dry run changed the filesystem'; fi
check 'link-skills: dry run says would replace' grep -qF "would replace dangling link $HK2/.claude/skills/$first_skill (was -> /gone/clone/skills/$first_skill)" "$TMP/dangle-skills-dry.out"
HOME="$HK2" "$AK/adapters/claude/link-skills.sh" > "$TMP/dangle-skills.out" 2>&1 || fail 'link-skills.sh failed'
expect_link "$HK2/.claude/skills/$first_skill" "$CK/skills/$first_skill"
check 'link-skills: the replacement is reported' grep -qF "replaced dangling link $HK2/.claude/skills/$first_skill" "$TMP/dangle-skills.out"
HOME="$HK2" "$AK/adapters/claude/link-skills.sh" > "$TMP/dangle-skills2.out" 2>&1 || fail 'link-skills.sh failed again'
check 'link-skills: second run is silent about dangling links' bash -c '! grep -q "dangling" "$1"' _ "$TMP/dangle-skills2.out"

echo '== alias names a removed clone (the field state: the old clone is gone, its alias and links remain)'
dead_home () { # home: config dir with an alias to a removed clone, dangling links into it
  local h="$1"
  new_home "$h"
  mkdir -p "$h/.config/mnemosyne"
  echo "$h/Code/shell/gone-clone" > "$h/.config/mnemosyne/root"
  echo '{}' > "$h/.config/mnemosyne/learn.json"
  ln -s "$h/Code/shell/gone-clone/adapters/claude/CLAUDE.md" "$h/.claude/CLAUDE.md"
  ln -s "$h/Code/shell/gone-clone/adapters/claude/hooks" "$h/.claude/hooks"
  mkdir -p "$h/.claude/skills"
  ln -s "$h/Code/shell/gone-clone/skills/foo" "$h/.claude/skills/foo"
}
tree_state () { # home: modes, links and times of every entry, then a checksum of every regular file
  find "$1" -exec ls -ld {} \; | sed "s|$1|HOME|g" | sort
  (cd "$1" && find . -type f | sort | while IFS= read -r f; do cksum < "$f"; echo "$f"; done)
}
HD="$TMP/deadalias"
dead_home "$HD"
CD=$(cd "$HD/Code/shell/mnemosyne" && pwd -P)
WARN_TEXT="the alias file $HD/.config/mnemosyne/root names $HD/Code/shell/gone-clone, which is not a clone any more: this clone, $CD, changes nothing. To take over the install here: $CD/install.sh --adopt"
ADOPT_TEXT="the alias file names $HD/Code/shell/gone-clone, which is not a clone any more: adopting the install from $CD (the private store of $HD/Code/shell/gone-clone is not moved)"
before=$(tree_state "$HD")
: > "$FAKE_CLAUDE_LOG"; : > "$FAKE_SCHEDULE_LOG"
rc=0; HOME="$HD" "$HD/Code/shell/mnemosyne/install.sh" > "$TMP/deadalias.out" 2>&1 || rc=$?
check 'dead alias: plain install calls no claude command' test ! -s "$FAKE_CLAUDE_LOG"
check 'dead alias: plain install calls no launchctl or systemctl' test ! -s "$FAKE_SCHEDULE_LOG"
check 'dead alias: plain install clones no private store' test ! -e "$HD/Code/shell/mnemosyne/kb/private"
check 'dead alias: plain install exits 0' test "$rc" -eq 0
check 'dead alias: plain install prints the WARN with the --adopt command' grep -qF "$WARN_TEXT" "$TMP/deadalias.out"
check 'dead alias: plain install does not report installed' bash -c '! grep -q "mnemosyne installed" "$1"' _ "$TMP/deadalias.out"
if [[ "$before" == "$(tree_state "$HD")" ]]; then pass 'dead alias: plain install changes nothing'; else fail 'dead alias: plain install changed the home'; fi

: > "$FAKE_CLAUDE_LOG"; : > "$FAKE_SCHEDULE_LOG"
rc=0; HOME="$HD" "$HD/Code/shell/mnemosyne/install.sh" --dry-run > "$TMP/deadalias-dry.out" 2>&1 || rc=$?
check 'dead alias: plain dry run calls no claude command' test ! -s "$FAKE_CLAUDE_LOG"
check 'dead alias: plain dry run calls no launchctl or systemctl' test ! -s "$FAKE_SCHEDULE_LOG"
check 'dead alias: plain dry run clones no private store' test ! -e "$HD/Code/shell/mnemosyne/kb/private"
check 'dead alias: plain dry run exits 0' test "$rc" -eq 0
check 'dead alias: plain dry run prints the WARN' grep -qF "$WARN_TEXT" "$TMP/deadalias-dry.out"
if [[ "$before" == "$(tree_state "$HD")" ]]; then pass 'dead alias: plain dry run changes nothing'; else fail 'dead alias: plain dry run changed the home'; fi

rc=0; HOME="$HD" "$HD/Code/shell/mnemosyne/install.sh" --adopt --dry-run > "$TMP/deadalias-adry.out" 2>&1 || rc=$?
check 'dead alias: --adopt --dry-run exits 0' test "$rc" -eq 0
check 'dead alias: --adopt --dry-run prints the adopting line' grep -qF "$ADOPT_TEXT" "$TMP/deadalias-adry.out"
if [[ "$before" == "$(tree_state "$HD")" ]]; then pass 'dead alias: --adopt --dry-run changes nothing'; else fail 'dead alias: --adopt --dry-run changed the home'; fi

rc=0; HOME="$HD" "$HD/Code/shell/mnemosyne/install.sh" --adopt > "$TMP/deadalias-adopt.out" 2>&1 || rc=$?
check 'dead alias: --adopt exits 0' test "$rc" -eq 0
check 'dead alias: --adopt prints the adopting line once' test "$(grep -cF "$ADOPT_TEXT" "$TMP/deadalias-adopt.out")" -eq 1
check 'dead alias: --adopt reports installed' grep -q 'mnemosyne installed' "$TMP/deadalias-adopt.out"
check 'dead alias: no already-installed warning' bash -c '! grep -q "already installed from" "$1"' _ "$TMP/deadalias-adopt.out"
check 'dead alias: the config dir keeps its files' test -f "$HD/.config/mnemosyne/learn.json"
expect_link "$HD/.claude/CLAUDE.md" "$CD/adapters/claude/CLAUDE.md"
expect_link "$HD/.claude/hooks" "$CD/adapters/claude/hooks"
check 'dead alias: the alias names the new clone' test "$(cat "$HD/.config/mnemosyne/root")" = "$CD"

echo '== dead alias plus a live other owner found through the ~/.claude links: ignored, links unchanged'
HO="$TMP/deadother"
dead_home "$HO"
make_home "$TMP/deadother-src"
OTHER="$TMP/deadother-src/Code/shell/mnemosyne"
OTHER=$(cd "$OTHER" && pwd -P)
rm -f "$HO/.claude/CLAUDE.md"
ln -s "$OTHER/adapters/claude/CLAUDE.md" "$HO/.claude/CLAUDE.md"
links_of () { find "$1/.claude" -type l -exec ls -ld {} \; | sed "s|$1|HOME|g" | sort; }
before=$(links_of "$HO")
rc=0; HOME="$HO" "$HO/Code/shell/mnemosyne/install.sh" > "$TMP/deadother.out" 2>&1 || rc=$?
check 'dead alias, other owner: plain install exits 0' test "$rc" -eq 0
check 'dead alias, other owner: dead alias is ignored' grep -qF "the alias file names $HO/Code/shell/gone-clone, which is not a clone any more: ignored" "$TMP/deadother.out"
check 'dead alias, other owner: warns of the other owner' grep -qF "already installed from $OTHER" "$TMP/deadother.out"
check 'dead alias, other owner: no adopt text' bash -c '! grep -q "adopting the install" "$1"' _ "$TMP/deadother.out"
expect_link "$HO/.claude/CLAUDE.md" "$OTHER/adapters/claude/CLAUDE.md"
if [[ "$before" == "$(links_of "$HO")" ]]; then pass 'dead alias, other owner: the links are unchanged'; else fail 'dead alias, other owner: the links changed'; fi
check 'dead alias, other owner: the dead-alias links were not swept' test -L "$HO/.claude/hooks" -a -L "$HO/.claude/skills/foo"

echo '== no alias file at all (fresh machine): normal install'
HF="$TMP/freshalias"
new_home "$HF"
rc=0; HOME="$HF" "$HF/Code/shell/mnemosyne/install.sh" > "$TMP/freshalias.out" 2>&1 || rc=$?
check 'fresh home: install exits 0' test "$rc" -eq 0
check 'fresh home: reports installed' grep -q 'mnemosyne installed' "$TMP/freshalias.out"
check 'fresh home: no dead alias text' bash -c '! grep -q "not a clone any more" "$1"' _ "$TMP/freshalias.out"

echo '== alias names a live other clone: unchanged'
HL="$TMP/livealias"
new_home "$HL"
LIVE="$TMP/live-other-clone"
mkdir -p "$LIVE/kb" "$HL/.config/mnemosyne"
fake_clone "$LIVE"
echo "$LIVE" > "$HL/.config/mnemosyne/root"
run_install "$HL" "$TMP/livealias.out"
check 'live alias: still warns' grep -qF "already installed from $LIVE" "$TMP/livealias.out"
check 'live alias: no takeover of the links' test ! -e "$HL/.claude/CLAUDE.md"

echo '== install clears the sync marker'
HM="$TMP/syncmarker"
new_home "$HM"
SYNCDIR="$HM/.local/state/mnemosyne/sync"
mkdir -p "$SYNCDIR"
touch "$SYNCDIR/install-needed"
echo '{}' > "$SYNCDIR/last-result.json"
# Given
# setup above: a home with a sync marker and a sibling result file
# When
env -u XDG_STATE_HOME HOME="$HM" "$HM/Code/shell/mnemosyne/install.sh" > "$TMP/syncmarker.out" 2>&1 || fail 'install.sh failed with a sync marker'
# Then
check 'sync marker: install-needed is removed' test ! -e "$SYNCDIR/install-needed"
check 'sync marker: a sibling file stays' test -f "$SYNCDIR/last-result.json"
check 'sync marker: the health snapshot was refreshed' test -f "$HM/.local/state/mnemosyne/monitor/health.json"

echo '== install without a sync marker skips the snapshot'
HN="$TMP/nosyncmarker"
new_home "$HN"
# Given
# setup above: a fresh home with no sync marker
# When
env -u XDG_STATE_HOME HOME="$HN" "$HN/Code/shell/mnemosyne/install.sh" > "$TMP/nosyncmarker.out" 2>&1 || fail 'install.sh failed without a sync marker'
# Then
check 'no sync marker: no health snapshot is written' test ! -e "$HN/.local/state/mnemosyne/monitor/health.json"

echo '== install starts a semantic index refresh in the background'
HR="$TMP/semrefresh"
new_home "$HR"
CR="$HR/Code/shell/mnemosyne"
make_home "$HR/other"
STUB_DIR="$TMP/semstub"
mkdir -p "$STUB_DIR" "$HR/semantic/venv/bin"
# A stand-in for the venv python: logs a refresh call, then holds it until the release file exists (60s at most).
cat > "$HR/semantic/venv/bin/python" <<'EOF'
#!/usr/bin/env bash
[[ "$*" == *"kb_semantic.py refresh "* ]] || exit 0
printf '%s\n' "$*" >> "${STUB_DIR:?}/calls"
for _ in {1..600}; do [[ -e "$STUB_DIR/release" ]] && break; sleep 0.1; done
: > "$STUB_DIR/done"
[[ ! -e "$STUB_DIR/fail" ]]
EOF
chmod +x "$HR/semantic/venv/bin/python"
export STUB_DIR
wait_for () { # file
  local _
  for _ in {1..300}; do [[ -e "$1" ]] && return 0; sleep 0.1; done
  return 1
}
refresh_over () { # home: the stub finished and the child released its lock, so nothing still writes into TMP
  wait_for "$STUB_DIR/done" &&
    python3 -I -c 'import fcntl, sys; fcntl.flock(open(sys.argv[1]), fcntl.LOCK_EX)' "$1/.local/state/mnemosyne/sync/semantic.lock"
}
semantic_run () { # clone, output file, install.sh args...
  local clone="$1" out="$2"; shift 2
  rm -f "$STUB_DIR/calls" "$STUB_DIR/release" "$STUB_DIR/done" "$STUB_DIR/fail"
  HOME="$HR" KB_SEMANTIC_HOME="$HR/semantic" "$clone/install.sh" "$@" > "$out" 2>&1
}
no_refresh () { # output file
  sleep 1
  [[ ! -e "$STUB_DIR/calls" ]] && ! grep -q 'semantic index' "$1"
}

# Given
# setup above: a home with a venv whose refresh blocks until it is released
# When
# captured through a pipe: a child that kept it open would hold the capture
captured=$(rm -f "$STUB_DIR"/*; HOME="$HR" KB_SEMANTIC_HOME="$HR/semantic" "$CR/install.sh" 2>&1) || fail 'install.sh failed with a semantic venv'
# Then
check 'semantic refresh: install.sh returns while the refresh still runs' test ! -e "$STUB_DIR/done"
check 'semantic refresh: the refresh is started' wait_for "$STUB_DIR/calls"
check 'semantic refresh: it indexes this clone' grep -qF -- "--kb-root $CR/kb " "$STUB_DIR/calls"
check 'semantic refresh: the output says it runs in the background' grep -q 'semantic index: refresh started in the background' <<< "$captured"
: > "$STUB_DIR/release"
check 'semantic refresh: the background child ends' refresh_over "$HR"

# Given
# setup above: the same owning home and venv
# When
semantic_run "$CR" "$TMP/sem-dry.out" --dry-run || fail 'dry run failed with a semantic venv'
# Then
check 'semantic refresh: a dry run starts none' no_refresh "$TMP/sem-dry.out"

# Given
# setup above: a second clone, which does not own the install
# When
semantic_run "$HR/other/Code/shell/mnemosyne" "$TMP/sem-other.out" || fail 'second clone install.sh failed with a semantic venv'
# Then
check 'semantic refresh: a clone that does not own the install starts none' no_refresh "$TMP/sem-other.out"

# Given
rm -f "$STUB_DIR"/*
: > "$STUB_DIR/fail"
: > "$STUB_DIR/release"
# When
rc=0; HOME="$HR" KB_SEMANTIC_HOME="$HR/semantic" "$CR/install.sh" > "$TMP/sem-fail.out" 2>&1 || rc=$?
# Then
check 'semantic refresh: a failing refresh leaves install.sh successful' test "$rc" -eq 0
check 'semantic refresh: the failing child ends' refresh_over "$HR"

# Given
rm -f "$STUB_DIR"/*
# When
rc=0; HOME="$HR" KB_SEMANTIC_HOME="$HR/semantic" KB_HEALTH_PYTHON="$HR/no-such-python" "$CR/install.sh" > "$TMP/sem-nopy.out" 2>&1 || rc=$?
# Then
check 'semantic refresh: without its python, install.sh still succeeds' test "$rc" -eq 0
check 'semantic refresh: without its python, it warns and names the command' grep -q "WARN.*semantic index not refreshed.*$CR/kb/search-kb.sh --refresh-semantic" "$TMP/sem-nopy.out"
unset STUB_DIR

# Overlays: ~/.config/mnemosyne/overlays/<name> mirrors this repo's layout and only adds to it.
make_overlay () { # home, name: an overlay repo outside the clone, linked into overlays/
  local src="$1/overlay-src/$2"
  mkdir -p "$1/.config/mnemosyne/overlays" "$src/global" "$src/skills/$2-skill" "$src/adapters/claude/agents" \
    "$src/adapters/claude/rules" "$src/adapters/claude/references" "$src/adapters/claude/scripts" \
    "$src/adapters/claude/workflows" "$src/adapters/claude/hooks"
  echo "# $2 instructions" > "$src/global/AGENTS.md"
  echo "# $2 skill" > "$src/skills/$2-skill/SKILL.md"
  local kind
  for kind in agents rules references; do echo "$2" > "$src/adapters/claude/$kind/$2-$kind.md"; done
  echo "$2" > "$src/adapters/claude/scripts/$2.sh"
  echo "$2" > "$src/adapters/claude/workflows/$2.js"
  ln -s "$src" "$1/.config/mnemosyne/overlays/$2"
}
real_dir () { [[ -d "$1" && ! -L "$1" ]]; }
same_file () { cmp -s "$1" "$2"; }
BASE_SKILL=$(basename "$(dirname "$(git -C "$ROOT" ls-files 'skills/*/SKILL.md' | head -n 1)")")
BASE_AGENT=implementer.md

echo '== overlays: none means today'
HZ="$TMP/nooverlay"
new_home "$HZ"
mkdir -p "$HZ/.config/mnemosyne/overlays"
run_install "$HZ" "$TMP/nooverlay.out"
CZ=$(cd "$HZ/Code/shell/mnemosyne" && pwd -P)
for d in agents rules references scripts workflows hooks; do expect_link "$HZ/.claude/$d" "$CZ/adapters/claude/$d"; done
expect_link "$HZ/.claude/settings.json" "$CZ/adapters/claude/settings.json"
expect_link "$HZ/.claude/mcp.json" "$CZ/adapters/claude/mcp.json"
expect_link "$HZ/.mcp.json" "$CZ/adapters/claude/mcp.json"
check 'no overlay: no generator state' absent "$HZ/.config/mnemosyne/state"

echo '== overlays: links and generated config'
HV="$TMP/overlay"
new_home "$HV"
run_install "$HV" "$TMP/overlay0.out"
CV=$(cd "$HV/Code/shell/mnemosyne" && pwd -P)
CVA="$CV/adapters/claude"
make_overlay "$HV" extra
make_overlay "$HV" zeta
OV="$HV/.config/mnemosyne/overlays"
EX="$HV/overlay-src/extra"
mkdir -p "$EX/skills/$BASE_SKILL"
echo 'clash' > "$EX/skills/$BASE_SKILL/SKILL.md"
echo 'clash' > "$EX/adapters/claude/agents/$BASE_AGENT"
echo 'first' > "$EX/adapters/claude/rules/shared.md"
echo 'second' > "$HV/overlay-src/zeta/adapters/claude/rules/shared.md"
cat > "$EX/adapters/claude/settings.json" <<'EOF'
{
  "model": "sonnet",
  "env": {"EXTRA_VAR": "1"},
  "permissions": {"allow": ["Bash(extra *)", "Bash(~/.claude/kb/*)"], "deny": ["Bash(extra-deny)"], "ask": ["Bash(extra-ask)"]},
  "autoMode": {"environment": ["only this"]},
  "statusLine": {"command": "node $HOME/.config/mnemosyne/overlays/extra/adapters/claude/hooks/line.js"},
  "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "extra-stop"}]}]}
}
EOF
cat > "$HV/overlay-src/zeta/adapters/claude/settings.json" <<'EOF'
{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "zeta-stop"}]}]}, "permissions": {"allow": ["Bash(zeta *)"]}}
EOF
echo '{"mcpServers": {"extra": {"command": "extra-mcp"}}}' > "$EX/adapters/claude/mcp.json"

before=$(snapshot "$HV")
run_install "$HV" "$TMP/overlay-dry.out" --dry-run
if [[ "$before" == "$(snapshot "$HV")" ]]; then pass 'overlay: dry run changes nothing'; else fail 'overlay: dry run changed the home'; fi
check 'overlay: dry run lists the directory conversion' grep -q 'would replace our symlink .*/agents' "$TMP/overlay-dry.out"
check 'overlay: dry run lists the generated settings' grep -q 'would write .*/.claude/settings.json' "$TMP/overlay-dry.out"
check 'overlay: dry run reports no false conflict' bash -c '! grep -q "exists and is not a symlink" "$1"' _ "$TMP/overlay-dry.out"

run_install "$HV" "$TMP/overlay1.out"
for d in skills agents rules references scripts workflows; do check "overlay: $d is a real directory" real_dir "$HV/.claude/$d"; done
for d in hooks startup tests; do expect_link "$HV/.claude/$d" "$CVA/$d"; done
check 'overlay: statusline still resolves' test -f "$HV/.claude/hooks/statusline.js"
expect_link "$HV/.claude/skills/$BASE_SKILL" "$CV/skills/$BASE_SKILL"
expect_link "$HV/.claude/agents/$BASE_AGENT" "$CVA/agents/$BASE_AGENT"
expect_link "$HV/.claude/skills/extra-skill" "$OV/extra/skills/extra-skill"
for kind in agents rules references; do expect_link "$HV/.claude/$kind/extra-$kind.md" "$OV/extra/adapters/claude/$kind/extra-$kind.md"; done
expect_link "$HV/.claude/scripts/zeta.sh" "$OV/zeta/adapters/claude/scripts/zeta.sh"
expect_link "$HV/.claude/workflows/zeta.js" "$OV/zeta/adapters/claude/workflows/zeta.js"
expect_link "$HV/.claude/rules/overlay-extra.md" "$OV/extra/global/AGENTS.md"
expect_link "$HV/.claude/rules/shared.md" "$OV/extra/adapters/claude/rules/shared.md"
check 'overlay: a skill clash warns, base wins' grep -q "$OV/extra/skills/$BASE_SKILL is not linked" "$TMP/overlay1.out"
check 'overlay: an agent clash warns, base wins' grep -q "$OV/extra/adapters/claude/agents/$BASE_AGENT is not linked" "$TMP/overlay1.out"
check 'overlay: a clash between overlays warns' grep -q "$OV/zeta/adapters/claude/rules/shared.md is not linked" "$TMP/overlay1.out"
check 'overlay: nothing was written into the clone' test ! -e "$CVA/rules/extra-rules.md"

S="$HV/.claude/settings.json"
check 'overlay: settings.json is a regular file' test ! -L "$S" -a -f "$S"
check 'merge: allow is the union, without duplicates' jq -e '.permissions.allow == ["Bash(~/.claude/scripts/*)","Bash(~/.claude/kb/*)","Bash(extra *)","Bash(zeta *)"]' "$S"
check 'merge: deny and ask are unions' jq -e '(.permissions.deny | index("Bash(sudo *)") != null and index("Bash(extra-deny)") != null) and (.permissions.ask | index("Bash(extra-ask)") != null and length > 1)' "$S"
check 'merge: hooks concatenate per event in overlay order' jq -e '[.hooks.Stop[].hooks[].command] == ["extra-stop","zeta-stop"]' "$S"
check 'merge: objects merge deeply' jq -e '.env.EXTRA_VAR == "1" and .env.CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH == "2" and .statusLine.type == "command"' "$S"
check 'merge: scalars and other arrays replace' jq -e '.model == "sonnet" and .autoMode.environment == ["only this"]' "$S"
for f in "$HV/.claude/mcp.json" "$HV/.mcp.json"; do
  check "merge: $f has both servers" jq -e '.mcpServers.extra.command == "extra-mcp" and (.mcpServers | length > 1)' "$f"
  check "merge: $f is a regular file" test ! -L "$f"
done
check 'overlay: public settings.json is byte-identical' same_file "$ROOT/adapters/claude/settings.json" "$CVA/settings.json"
check 'overlay: public mcp.json is byte-identical' same_file "$ROOT/adapters/claude/mcp.json" "$CVA/mcp.json"

before=$(snapshot "$HV")
run_install "$HV" "$TMP/overlay2.out"
if [[ "$before" == "$(snapshot "$HV")" ]]; then pass 'overlay: second run changes nothing'; else fail 'overlay: second run changed the home'; fi
check 'overlay: second run sees no drift' bash -c '! grep -q "was edited" "$1"' _ "$TMP/overlay2.out"

echo '== overlays: drift'
jq '.theme = "light"' "$S" > "$TMP/drift.json" && cat "$TMP/drift.json" > "$S"
run_install "$HV" "$TMP/drift.out"
check 'drift: warns' grep -q 'settings.json was edited after it was generated' "$TMP/drift.out"
check 'drift: the live file is left alone' same_file "$TMP/drift.json" "$S"
rm "$S"
run_install "$HV" "$TMP/drift2.out"
check 'drift: deleting the file regenerates it' jq -e '.theme != "light" and .model == "sonnet"' "$S"

echo '== overlays: an unavailable overlay changes nothing'
mv "$EX" "$EX.away"
before=$(snapshot "$HV")
: > "$FAKE_CLAUDE_LOG"
mkdir -p "$HV/.local/state/mnemosyne/sync"
touch "$HV/.local/state/mnemosyne/sync/install-needed"
before=$(snapshot "$HV")
rc=0; HOME="$HV" "$CV/install.sh" > "$TMP/unavailable.out" 2>&1 || rc=$?
check 'unavailable overlay: the install stops with its own exit code' test "$rc" -eq 3
check 'unavailable overlay: no success message' bash -c '! grep -q "mnemosyne installed" "$1"' _ "$TMP/unavailable.out"
check 'unavailable overlay: install-needed stays' test -f "$HV/.local/state/mnemosyne/sync/install-needed"
rc=0; HOME="$HV" "$CVA/install.sh" > "$TMP/unavailable-claude.out" 2>&1 || rc=$?
check 'unavailable overlay: the Claude installer alone stops too' test "$rc" -eq 3
cp -R "$CV" "$HV/adopter"
rc=0; HOME="$HV" "$HV/adopter/install.sh" --adopt > "$TMP/unavailable-adopt.out" 2>&1 || rc=$?
check 'unavailable overlay: --adopt stops' test "$rc" -eq 3
check 'unavailable overlay: --adopt leaves the alias' test "$(cat "$HV/.config/mnemosyne/root")" = "$CV"
rm -rf "$HV/adopter"
if [[ "$before" == "$(snapshot "$HV")" ]]; then pass 'unavailable overlay: ~/.claude is unchanged'; else fail 'unavailable overlay: the home changed'; fi
check 'unavailable overlay: warns' grep -q "overlay $OV/extra points at $EX, which is missing" "$TMP/unavailable.out"
check 'unavailable overlay: no plugin command runs' test ! -s "$FAKE_CLAUDE_LOG"
mv "$EX.away" "$EX"

echo '== overlays: base and overlay items come and go'
mkdir -p "$CV/skills/extra-skill"
echo '# base now' > "$CV/skills/extra-skill/SKILL.md"
rm "$HV/overlay-src/zeta/adapters/claude/agents/zeta-agents.md"
run_install "$HV" "$TMP/churn.out"
expect_link "$HV/.claude/skills/extra-skill" "$CV/skills/extra-skill"
check 'churn: the link of a removed overlay item is dropped' absent "$HV/.claude/agents/zeta-agents.md"
rm -rf "$CV/skills/extra-skill"
run_install "$HV" "$TMP/churn2.out"
expect_link "$HV/.claude/skills/extra-skill" "$OV/extra/skills/extra-skill"

echo '== overlays: exclude'
echo mine > "$HV/.claude/references/mine.md"
printf '# comment\n\nplugins\nskills/%s\nagents/%s\n' "$BASE_SKILL" "$BASE_AGENT" > "$EX/adapters/claude/exclude"
printf 'agents/test-runner.md\nreferences/mine.md\nhooks/statusline.js\nrules/no-such.md\n' > "$HV/overlay-src/zeta/adapters/claude/exclude"
before=$(snapshot "$HV")
run_install "$HV" "$TMP/exclude-dry.out" --dry-run
if [[ "$before" == "$(snapshot "$HV")" ]]; then pass 'exclude: dry run changes nothing'; else fail 'exclude: dry run changed the home'; fi
: > "$FAKE_CLAUDE_LOG"
run_install "$HV" "$TMP/exclude.out"
check 'exclude: no claude plugin command runs' test ! -s "$FAKE_CLAUDE_LOG"
check 'exclude: says plugins are excluded' grep -q 'plugins excluded by an overlay' "$TMP/exclude.out"
expect_link "$HV/.claude/skills/$BASE_SKILL" "$OV/extra/skills/$BASE_SKILL"
expect_link "$HV/.claude/agents/$BASE_AGENT" "$OV/extra/adapters/claude/agents/$BASE_AGENT"
check 'exclude: union across overlays' absent "$HV/.claude/agents/test-runner.md"
check 'exclude: no clash warning for an excluded name' bash -c '! grep -q "/extra/skills/$2 is not linked" "$1"' _ "$TMP/exclude.out" "$BASE_SKILL"
check 'exclude: a real file stays' test "$(cat "$HV/.claude/references/mine.md")" = mine
check 'exclude: an unknown kind warns' grep -q 'unknown exclude entry: hooks/statusline.js' "$TMP/exclude.out"
check 'exclude: a name the base lacks warns' grep -q 'unknown exclude entry: rules/no-such.md' "$TMP/exclude.out"
rm "$EX/adapters/claude/exclude" "$HV/overlay-src/zeta/adapters/claude/exclude"
run_install "$HV" "$TMP/unexclude.out"
expect_link "$HV/.claude/skills/$BASE_SKILL" "$CV/skills/$BASE_SKILL"
expect_link "$HV/.claude/agents/test-runner.md" "$CVA/agents/test-runner.md"

echo '== overlays: removed again'
rm "$OV/extra" "$OV/zeta"
run_install "$HV" "$TMP/removed.out"
check 'removed: overlay skill link is gone' absent "$HV/.claude/skills/extra-skill"
check 'removed: overlay instructions link is gone' absent "$HV/.claude/rules/overlay-extra.md"
for d in agents scripts workflows; do expect_link "$HV/.claude/$d" "$CVA/$d"; done
check 'removed: a directory holding your own file stays per item' real_dir "$HV/.claude/references"
expect_link "$HV/.claude/references/$(basename "$(ls "$CVA"/references/*.md | head -n 1)")" "$(ls "$CVA"/references/*.md | head -n 1)"
if [[ "$(uname -s)" == Darwin ]]; then expect_link "$HV/.claude/skills" "$CV/skills"; fi
expect_link "$HV/.claude/settings.json" "$CVA/settings.json"
expect_link "$HV/.claude/mcp.json" "$CVA/mcp.json"
expect_link "$HV/.mcp.json" "$CVA/mcp.json"
check 'removed: generator state is gone' absent "$HV/.config/mnemosyne/state/claude-settings.json"

echo '== overlays: foreign links are left alone'
HG="$TMP/overlay-foreign"
new_home "$HG"
make_overlay "$HG" extra
echo '{}' > "$HG/overlay-src/extra/adapters/claude/settings.json"
mkdir -p "$TMP/foreign-agents" "$TMP/foreign-rules"
echo '{}' > "$TMP/foreign-settings.json"
ln -s "$TMP/foreign-agents" "$HG/.claude/agents"
ln -s "$TMP/foreign-rules" "$HG/.claude/rules"
ln -s "$TMP/foreign-settings.json" "$HG/.claude/settings.json"
MNEMOSYNE_CLAUDE_BIN="$TMP/no-such-claude" run_install "$HG" "$TMP/foreign.out"
check 'foreign: agents link stays' test "$(readlink "$HG/.claude/agents")" = "$TMP/foreign-agents"
check 'foreign: nothing is linked into foreign directories' bash -c '[[ -z "$(ls -A "$1")$(ls -A "$2")" ]]' _ "$TMP/foreign-agents" "$TMP/foreign-rules"
check 'foreign: settings link stays' test "$(readlink "$HG/.claude/settings.json")" = "$TMP/foreign-settings.json"
check 'foreign: settings target is unchanged' test "$(cat "$TMP/foreign-settings.json")" = '{}'
check 'foreign: warns for the directory' grep -q 'agents is a symlink that is not ours' "$TMP/foreign.out"
check 'foreign: warns for settings' grep -q 'settings.json is a symlink to .*not generated' "$TMP/foreign.out"

echo '== overlays: another clone owns the install'
HW="$TMP/overlay-other"
new_home "$HW"
make_overlay "$HW" extra
echo '{}' > "$HW/overlay-src/extra/adapters/claude/settings.json"
mkdir -p "$HW/.config/mnemosyne" "$TMP/other-clone3/kb"
fake_clone "$TMP/other-clone3"
echo "$TMP/other-clone3" > "$HW/.config/mnemosyne/root"
run_install "$HW" "$TMP/overlay-other.out"
check 'other owner: no overlay links' absent "$HW/.claude/agents"
check 'other owner: nothing generated' absent "$HW/.claude/settings.json"

echo '== overlays: --adopt moves per-item links'
HU="$TMP/overlay-adopt"
new_home "$HU"
make_overlay "$HU" extra
echo '{"model": "sonnet"}' > "$HU/overlay-src/extra/adapters/claude/settings.json"
run_install "$HU" "$TMP/adopt0.out"
cp -R "$HU/Code/shell/mnemosyne" "$HU/second"
CU2=$(cd "$HU/second" && pwd -P)
HOME="$HU" "$CU2/install.sh" --adopt > "$TMP/adopt1.out" 2>&1 || fail 'overlay --adopt failed'
expect_link "$HU/.claude/agents/$BASE_AGENT" "$CU2/adapters/claude/agents/$BASE_AGENT"
expect_link "$HU/.claude/skills/$BASE_SKILL" "$CU2/skills/$BASE_SKILL"
expect_link "$HU/.claude/skills/extra-skill" "$HU/.config/mnemosyne/overlays/extra/skills/extra-skill"
check 'adopt: generated settings are still current' jq -e '.model == "sonnet"' "$HU/.claude/settings.json"

echo '== overlays: --adopt converts directory links of the previous clone'
HJ="$TMP/overlay-adopt-dirs"
new_home "$HJ"
run_install "$HJ" "$TMP/adoptdirs0.out"
cp -R "$HJ/Code/shell/mnemosyne" "$HJ/second"
CJ2=$(cd "$HJ/second" && pwd -P)
make_overlay "$HJ" extra
HOME="$HJ" "$CJ2/install.sh" --adopt > "$TMP/adoptdirs1.out" 2>&1 || fail 'overlay --adopt over directory links failed'
for d in agents skills; do check "adopt: $d becomes a real directory" real_dir "$HJ/.claude/$d"; done
expect_link "$HJ/.claude/agents/$BASE_AGENT" "$CJ2/adapters/claude/agents/$BASE_AGENT"
expect_link "$HJ/.claude/skills/extra-skill" "$HJ/.config/mnemosyne/overlays/extra/skills/extra-skill"

echo '== a private repo with kb/search-kb.sh is not a mnemosyne clone'
HP="$TMP/private-repo"
new_home "$HP"
PR="$HP/dots"
run_install "$HP" "$TMP/private0.out"
rm -rf "$HP/.claude/CLAUDE.md" "$HP/.claude/agents" "$HP/.claude/settings.json" "$HP/.claude/skills"
mkdir -p "$PR/kb" "$PR/skills/$BASE_SKILL" "$PR/adapters/claude/agents" "$HP/.claude/skills"
touch "$PR/kb/search-kb.sh" "$PR/adapters/claude/CLAUDE.md"
echo '{}' > "$PR/adapters/claude/settings.json"
ln -s "$PR/adapters/claude/CLAUDE.md" "$HP/.claude/CLAUDE.md"
ln -s "$PR/adapters/claude/agents" "$HP/.claude/agents"
ln -s "$PR/adapters/claude/settings.json" "$HP/.claude/settings.json"
ln -s "$PR/skills/$BASE_SKILL" "$HP/.claude/skills/$BASE_SKILL"
: > "$FAKE_CLAUDE_LOG"
run_install "$HP" "$TMP/private-dry.out" --dry-run
check 'foreign settings: dry run says the plugin step is skipped' grep -q 'plugin step skipped' "$TMP/private-dry.out"
check 'foreign settings: dry run promises no plugin install' bash -c '! grep -q "would add the marketplace" "$1"' _ "$TMP/private-dry.out"
run_install "$HP" "$TMP/private.out"
check 'private repo: CLAUDE.md link stays' test "$(readlink "$HP/.claude/CLAUDE.md")" = "$PR/adapters/claude/CLAUDE.md"
check 'private repo: agents link stays' test "$(readlink "$HP/.claude/agents")" = "$PR/adapters/claude/agents"
check 'private repo: skill link stays' test "$(readlink "$HP/.claude/skills/$BASE_SKILL")" = "$PR/skills/$BASE_SKILL"
check 'private repo: settings link stays' test "$(readlink "$HP/.claude/settings.json")" = "$PR/adapters/claude/settings.json"
check 'foreign settings: the target is not written' test "$(cat "$PR/adapters/claude/settings.json")" = '{}'
check 'foreign settings: no plugin command runs' test ! -s "$FAKE_CLAUDE_LOG"

echo '== only links in the overlay layout are ours'
HY="$TMP/overlay-layout"
new_home "$HY"
make_overlay "$HY" extra
mkdir -p "$HY/.claude/skills" "$HY/overlay-src/extra/notes"
touch "$HY/overlay-src/extra/notes/mine"
ln -s "$HY/.config/mnemosyne/overlays/extra/notes/mine" "$HY/.claude/skills/my-note"
ln -s "$HY/.config/mnemosyne/overlays/extra/notes/gone" "$HY/.claude/skills/my-dangling"
run_install "$HY" "$TMP/layout.out"
check 'layout: a hand-made link into an overlay stays' test -L "$HY/.claude/skills/my-note"
check 'layout: a hand-made dangling link into an overlay stays' test -L "$HY/.claude/skills/my-dangling"

echo '== a directory emptied by excludes goes back to a link'
HE="$TMP/overlay-emptied"
new_home "$HE"
run_install "$HE" "$TMP/emptied0.out"
CE=$(cd "$HE/Code/shell/mnemosyne" && pwd -P)
mkdir -p "$HE/.config/mnemosyne/overlays/extra/adapters/claude"
for f in "$CE"/adapters/claude/workflows/*; do echo "workflows/$(basename "$f")"; done > "$HE/.config/mnemosyne/overlays/extra/adapters/claude/exclude"
run_install "$HE" "$TMP/emptied1.out"
check 'emptied: workflows is an empty real directory' bash -c '[[ -d "$1" && ! -L "$1" && -z "$(ls -A "$1")" ]]' _ "$HE/.claude/workflows"
rm -rf "$HE/.config/mnemosyne/overlays/extra"
run_install "$HE" "$TMP/emptied2.out"
expect_link "$HE/.claude/workflows" "$CE/adapters/claude/workflows"

echo '== malformed overlay JSON on a fresh machine keeps the base config'
HB="$TMP/overlay-badjson"
new_home "$HB"
make_overlay "$HB" extra
echo '{ nope' > "$HB/overlay-src/extra/adapters/claude/settings.json"
run_install "$HB" "$TMP/badjson.out"
CB=$(cd "$HB/Code/shell/mnemosyne" && pwd -P)
expect_link "$HB/.claude/settings.json" "$CB/adapters/claude/settings.json"
check 'bad JSON: warns' grep -q 'not readable JSON' "$TMP/badjson.out"

echo '== a real skills directory gets per-skill links without an overlay'
HR="$TMP/realskills"
new_home "$HR"
mkdir -p "$HR/.claude/skills"
run_install "$HR" "$TMP/realskills.out"
CR=$(cd "$HR/Code/shell/mnemosyne" && pwd -P)
expect_link "$HR/.claude/skills/$BASE_SKILL" "$CR/skills/$BASE_SKILL"

# The whole codex section runs twice: with a Python (the full install) and without one (the AGENTS.md fallback).
cx_agents () { # clone, home
  if [[ "$CXMODE" == full ]]; then echo "$2/.config/mnemosyne/state/codex/out/AGENTS.md"; else echo "$1/adapters/codex/AGENTS.md"; fi
}
codex_sections () {
local TMP="$TMP/codex-$CXMODE"
mkdir -p "$TMP/codexbin"
echo "== codex mode: $CXMODE"
echo '== codex: dry run, install, second run'
DOT=.agents
codex_home () { # home: a copy of the repo and an empty Codex home; sets CX to the clone
  make_home "$1"
  mkdir -p "$1/.codex"
  CX=$(cd "$1/Code/shell/mnemosyne" && pwd -P)
}
codex_run () { # home, output file, extra args: the adapter alone
  local home="$1" out="$2"; shift 2
  HOME="$home" "$home/Code/shell/mnemosyne/adapters/codex/install.sh" "$@" > "$out" 2>&1
}
codex_ends_installed () { # label, output file
  check "codex: $1: ends with the success line" bash -c 'tail -n 1 "$1" | grep -q "OK.*codex configuration installed"' _ "$2"
}
codex_not_installed () { # label, output file
  check "codex: $1: no success line" bash -c '! grep -q "codex configuration installed" "$1"' _ "$2"
  check "codex: $1: warns that it is not fully installed" grep -q 'WARN.*codex configuration not fully installed (see above)' "$2"
}
HX="$TMP/codex1"
codex_home "$HX"
before=$(snapshot "$HX")
codex_run "$HX" "$TMP/cx-dry.out" --dry-run || fail 'codex dry run failed'
if [[ "$before" == "$(snapshot "$HX")" ]]; then pass 'codex: dry run changes nothing'; else fail 'codex: dry run changed the filesystem'; fi
check 'codex: dry run prints would link' grep -qF "would link $HX/.codex/AGENTS.md -> $(cx_agents "$CX" "$HX")" "$TMP/cx-dry.out"
HOME="$HX" "$CX/install.sh" > "$TMP/cx-run1.out" 2>&1 || fail 'install.sh failed with a Codex home'
expect_link "$HX/.codex/AGENTS.md" "$(cx_agents "$CX" "$HX")"
for skill in "$CX"/skills/*/SKILL.md; do
  skill="${skill%/SKILL.md}"
  expect_link "$HX/$DOT/skills/$(basename "$skill")" "$skill"
done
before=$(snapshot "$HX/$DOT"; snapshot "$HX/.codex")
codex_run "$HX" "$TMP/cx-run2.out" || fail 'codex second run failed'
check 'codex: second run changes nothing' test "$before" = "$(snapshot "$HX/$DOT"; snapshot "$HX/.codex")"
check 'codex: second run has no WARN but the no-Python one' bash -c '! grep -v "no Python 3.11" "$1" | grep -q WARN' _ "$TMP/cx-run2.out"
if [[ "$CXMODE" == full ]]; then
  CXO="$HX/.config/mnemosyne/state/codex/out"
  expect_link "$HX/.codex/hooks.json" "$CXO/hooks.json"
  expect_link "$HX/.codex/rules/mnemosyne.rules" "$CXO/rules/default.rules"
  expect_link "$HX/.codex/agents/implementer.toml" "$CXO/agents/implementer.toml"
  expect_link "$HX/$DOT/skills/lang-python" "$CXO/agents-skills/lang-python"
  check 'codex: config.toml is a real file' test -f "$HX/.codex/config.toml" -a ! -L "$HX/.codex/config.toml"
else
  check 'codex: no Python: no hooks, rules or config' test ! -e "$HX/.codex/hooks.json" -a ! -e "$HX/.codex/rules" -a ! -e "$HX/.codex/config.toml"
  check 'codex: no Python: says what is missing' grep -q 'WARN.*hooks, rules, agents and config.toml are not installed' "$TMP/cx-run2.out"
fi
check 'codex: adapter AGENTS.md is far below the 32 KiB cap' test "$(wc -c < "$ROOT/adapters/codex/AGENTS.md")" -lt 4096

echo '== codex: files and links that are already there'
HY="$TMP/codex2"
codex_home "$HY"
mkdir -p "$HY/$DOT/skills/deslop"
echo theirs > "$HY/$DOT/skills/deslop/SKILL.md"
echo mine > "$HY/.codex/AGENTS.md"
touch "$HY/.codex/AGENTS.override.md"
ln -s /gone/other/thing "$HY/$DOT/skills/rex"
ln -s "/gone/old/$DOT/other" "$HY/$DOT/skills/pickup"
ln -s /gone/clone/skills/checkpoint "$HY/$DOT/skills/checkpoint"
ln -s "$CX/skills/removed-skill" "$HY/$DOT/skills/removed-skill"
codex_run "$HY" "$TMP/cx-keep.out" || fail 'codex install failed beside foreign entries'
codex_ends_installed 'skipped foreign entries' "$TMP/cx-keep.out"
check 'codex: a plain AGENTS.md is moved aside with its content' test "$(cat "$HY/.codex/AGENTS.md.pre-mnemosyne")" = mine
expect_link "$HY/.codex/AGENTS.md" "$(cx_agents "$CX" "$HY")"
check 'codex: warns of AGENTS.override.md' grep -q 'WARN.*AGENTS.override.md exists' "$TMP/cx-keep.out"
check 'codex: a foreign skill dir stays' test "$(cat "$HY/$DOT/skills/deslop/SKILL.md")" = theirs -a ! -L "$HY/$DOT/skills/deslop"
check 'codex: a foreign skill dir warns' grep -qF "$HY/$DOT/skills/deslop exists and is not a symlink" "$TMP/cx-keep.out"
check 'codex: a foreign dangling link stays' test "$(readlink "$HY/$DOT/skills/rex")" = /gone/other/thing
check 'codex: a dangling link below another tool old dir stays' test "$(readlink "$HY/$DOT/skills/pickup")" = "/gone/old/$DOT/other"
expect_link "$HY/$DOT/skills/checkpoint" "$CX/skills/checkpoint"
check 'codex: the link of a removed skill is dropped' test ! -L "$HY/$DOT/skills/removed-skill"
rm "$HY/.codex/AGENTS.md"
ln -s /gone/other/AGENTS.md "$HY/.codex/AGENTS.md"
codex_run "$HY" "$TMP/cx-foreign.out" || fail 'codex install failed with a foreign AGENTS.md link'
codex_ends_installed 'a foreign AGENTS.md link' "$TMP/cx-foreign.out"
check 'codex: a foreign AGENTS.md link stays' test "$(readlink "$HY/.codex/AGENTS.md")" = /gone/other/AGENTS.md
check 'codex: a foreign AGENTS.md link warns' grep -qF "AGENTS.md is a symlink to /gone/other/AGENTS.md" "$TMP/cx-foreign.out"
rm "$HY/.codex/AGENTS.md"
echo again > "$HY/.codex/AGENTS.md"
codex_run "$HY" "$TMP/cx-again.out" || fail 'codex install failed with a second plain AGENTS.md'
check 'codex: an older backup is not overwritten' test "$(cat "$HY/.codex/AGENTS.md.pre-mnemosyne")" = mine
check 'codex: the new backup has a timestamp' test "$(cat "$HY"/.codex/AGENTS.md.pre-mnemosyne.*)" = again

echo '== codex: CODEX_HOME, no Codex, a codex command without a home'
HZ="$TMP/codex3"
make_home "$HZ"
CZ=$(cd "$HZ/Code/shell/mnemosyne" && pwd -P)
before=$(snapshot "$HZ")
codex_run "$HZ" "$TMP/cx-none.out" || fail 'codex install failed with no Codex'
check 'codex: no-op without a home or a command' test "$before" = "$(snapshot "$HZ")"
check 'codex: says skipped' grep -q 'codex not set up, skipped' "$TMP/cx-none.out"
mkdir -p "$TMP/codexbin"
printf '#!/bin/sh\n' > "$TMP/codexbin/codex"
chmod +x "$TMP/codexbin/codex"
before=$(snapshot "$HZ")
PATH="$TMP/codexbin:$PATH" codex_run "$HZ" "$TMP/cx-cmd-dry.out" --dry-run || fail 'codex dry run failed with a command'
check 'codex: dry run with a command creates nothing' test "$before" = "$(snapshot "$HZ")"
PATH="$TMP/codexbin:$PATH" codex_run "$HZ" "$TMP/cx-cmd.out" || fail 'codex install failed with a command'
expect_link "$HZ/.codex/AGENTS.md" "$(cx_agents "$CZ" "$HZ")"
HW="$TMP/codex4"
make_home "$HW"
CW=$(cd "$HW/Code/shell/mnemosyne" && pwd -P)
mkdir -p "$TMP/codex-elsewhere"
CODEX_HOME="$TMP/codex-elsewhere" codex_run "$HW" "$TMP/cx-env.out" || fail 'codex install failed with CODEX_HOME'
expect_link "$TMP/codex-elsewhere/AGENTS.md" "$(cx_agents "$CW" "$HW")"
check 'codex: CODEX_HOME leaves the default home alone' test ! -e "$HW/.codex"

echo '== codex: a git clone links only its tracked skills'
HG="$TMP/codex-git"
codex_home "$HG"
mkdir -p "$CX/skills/deslop/nested"
echo x > "$CX/skills/deslop/nested/SKILL.md"
git -C "$CX" init -q
git -C "$CX" add -A
mkdir -p "$CX/skills/aws-x" "$CX/skills/ignored-x"
echo x > "$CX/skills/aws-x/SKILL.md"
echo x > "$CX/skills/ignored-x/SKILL.md"
echo 'skills/ignored-x/' >> "$CX/.git/info/exclude"
rm -rf "$CX/skills/rex"
codex_run "$HG" "$TMP/cx-git.out" || fail 'codex install failed in a git clone'
expect_link "$HG/$DOT/skills/deslop" "$CX/skills/deslop"
for skill in aws-x ignored-x nested rex; do
  check "codex: $skill is not linked" test ! -e "$HG/$DOT/skills/$skill" -a ! -L "$HG/$DOT/skills/$skill"
done

echo '== codex: a skills path that is not a directory, or leads into a clone'
HB="$TMP/codex-bad"
codex_home "$HB"
mkdir -p "$HB/$DOT"
echo x > "$HB/$DOT/skills"
rc=0; HOME="$HB" "$CX/install.sh" > "$TMP/cx-bad.out" 2>&1 || rc=$?
check 'codex: the root install still succeeds' test "$rc" -eq 0
check 'codex: warns that the skills path is not a directory' grep -q 'WARN.*is not a directory: skills not linked' "$TMP/cx-bad.out"
check 'codex: the file stays' test "$(cat "$HB/$DOT/skills")" = x
expect_link "$HB/.codex/AGENTS.md" "$(cx_agents "$CX" "$HB")"
rm -rf "$HB/$DOT"
ln -s /gone/nowhere "$HB/$DOT"
rc=0; codex_run "$HB" "$TMP/cx-dangling.out" || rc=$?
check 'codex: a dangling skills parent warns and succeeds' bash -c '[[ "$1" -eq 0 ]] && grep -q "is not a directory" "$2"' _ "$rc" "$TMP/cx-dangling.out"
rm "$HB/$DOT"
mkdir "$HB/$DOT"
ln -s "$CX/skills" "$HB/$DOT/skills"
before=$(snapshot "$CX/skills")
codex_run "$HB" "$TMP/cx-into.out" || fail 'codex install failed with a skills dir inside a clone'
check 'codex: a skills dir inside a clone is left alone' test "$before" = "$(snapshot "$CX/skills")"
check 'codex: says it is inside a clone' grep -q 'is inside a mnemosyne clone: skills not linked' "$TMP/cx-into.out"

echo '== codex: another clone owns the install, then --adopt'
HA="$TMP/codex-adopt"
codex_home "$HA"
CA="$CX"
mkdir -p "$HA/Code/b"
git -C "$ROOT" ls-files -co --exclude-standard -z | (cd "$ROOT" && cpio -pdm0 "$HA/Code/b" 2>/dev/null)
CB=$(cd "$HA/Code/b" && pwd -P)
mkdir -p "$HA/.config/mnemosyne"
echo "$CA" > "$HA/.config/mnemosyne/root"
echo mine > "$HA/.codex/AGENTS.md"
before=$(snapshot "$HA/.codex")
HOME="$HA" "$CB/adapters/codex/install.sh" > "$TMP/cx-other.out" 2>&1 || fail 'codex install failed from a clone that is not the owner'
check 'codex: not the owner, the plain AGENTS.md stays' test "$before" = "$(snapshot "$HA/.codex")"
check 'codex: not the owner, no skills dir is created' test ! -e "$HA/$DOT"
rm -r "$HA/.codex"
PATH="$TMP/codexbin:$PATH" HOME="$HA" "$CB/adapters/codex/install.sh" > "$TMP/cx-other2.out" 2>&1 || fail 'codex install failed from a clone that is not the owner, with a command'
check 'codex: not the owner, no Codex home is created' test ! -e "$HA/.codex" -a ! -e "$HA/$DOT"
mkdir "$HA/.codex"
HOME="$HA" "$CA/install.sh" > "$TMP/cx-first.out" 2>&1 || fail 'install.sh failed for the first clone'
HOME="$HA" "$CB/install.sh" > "$TMP/cx-second.out" 2>&1 || fail 'install.sh failed for the second clone'
expect_link "$HA/.codex/AGENTS.md" "$(cx_agents "$CA" "$HA")"
expect_link "$HA/$DOT/skills/deslop" "$CA/skills/deslop"
HOME="$HA" "$CB/install.sh" --adopt > "$TMP/cx-adopt.out" 2>&1 || fail 'install.sh --adopt failed'
expect_link "$HA/.codex/AGENTS.md" "$(cx_agents "$CB" "$HA")"
if [[ "$CXMODE" == full ]]; then
  check 'codex: adopted: the config names the new clone' grep -qF "$CB/" "$HA/.codex/config.toml"
  check 'codex: adopted: the config names nothing of the old clone' bash -c '! grep -qF "$1/" "$2"' _ "$CA" "$HA/.codex/config.toml"
fi
expect_link "$HA/$DOT/skills/deslop" "$CB/skills/deslop"

echo '== codex: a directory that cannot be written does not stop the root install'
codex_root_run () { # home, output file; rc is the exit code
  rc=0; HOME="$1" "$1/Code/shell/mnemosyne/install.sh" > "$2" 2>&1 || rc=$?
}
codex_root_done () { # label, home, output file
  check "codex: $1: the root install exits 0" test "$rc" -eq 0
  check "codex: $1: the root install finishes" grep -q 'mnemosyne installed' "$3"
  check "codex: $1: the alias file is written" test "$(cat "$2/.config/mnemosyne/root")" = "$CX"
}
if [[ "$(id -u)" -eq 0 ]]; then
  echo '  skipped: running as root, permissions do not apply'
else
  HR="$TMP/codex-ro-home"
  codex_home "$HR"
  echo mine > "$HR/.codex/AGENTS.md"
  chmod 555 "$HR/.codex"
  codex_root_run "$HR" "$TMP/cx-ro-home.out"
  chmod 755 "$HR/.codex"
  codex_root_done 'read-only home' "$HR" "$TMP/cx-ro-home.out"
  check 'codex: read-only home: the plain AGENTS.md stays' test "$(cat "$HR/.codex/AGENTS.md")" = mine -a ! -L "$HR/.codex/AGENTS.md"
  check 'codex: read-only home: warns' grep -q 'WARN.*could not move .*AGENTS.md not linked' "$TMP/cx-ro-home.out"
  codex_not_installed 'read-only home' "$TMP/cx-ro-home.out"
  check 'codex: read-only home: claims no move or link' bash -c '! grep -q "moved existing\|\.codex/AGENTS\.md -> " "$1"' _ "$TMP/cx-ro-home.out"

  HS1="$TMP/codex-ro-skills"
  codex_home "$HS1"
  mkdir -p "$HS1/$DOT/skills"
  chmod 555 "$HS1/$DOT/skills"
  codex_root_run "$HS1" "$TMP/cx-ro-skills.out"
  chmod 755 "$HS1/$DOT/skills"
  codex_root_done 'read-only skills' "$HS1" "$TMP/cx-ro-skills.out"
  check 'codex: read-only skills: one warning' test "$(grep -c 'WARN.*is not writable: skills not linked' "$TMP/cx-ro-skills.out")" = 1
  check 'codex: read-only skills: no per-skill line' bash -c '! grep -qF "$1/" "$2"' _ "$HS1/$DOT/skills" "$TMP/cx-ro-skills.out"
  expect_link "$HS1/.codex/AGENTS.md" "$(cx_agents "$CX" "$HS1")"
  codex_not_installed 'read-only skills' "$TMP/cx-ro-skills.out"

  ln -s "$CX/skills/deslop" "$HS1/$DOT/skills/deslop"
  chmod 555 "$HS1/$DOT/skills"
  codex_root_run "$HS1" "$TMP/cx-ro-skills2.out"
  chmod 755 "$HS1/$DOT/skills"
  check 'codex: read-only skills: a correct link is ok' grep -qF "$HS1/$DOT/skills/deslop: ok, already linked" "$TMP/cx-ro-skills2.out"

  HF="$TMP/codex-ro-foreign"
  codex_home "$HF"
  codex_run "$HF" "$TMP/cx-ro-foreign0.out" || fail 'codex install failed before the read-only foreign case'
  rm "$HF/$DOT/skills/deslop" "$HF/$DOT/skills/rex"
  mkdir "$HF/$DOT/skills/deslop"
  ln -s /gone/other/thing "$HF/$DOT/skills/rex"
  chmod 555 "$HF/$DOT/skills"
  codex_run "$HF" "$TMP/cx-ro-foreign.out" || fail 'codex install failed with foreign entries in a read-only skills dir'
  chmod 755 "$HF/$DOT/skills"
  check 'codex: read-only foreign: a dir gets the skip warning' grep -qF "WARN"$'\033'"[0m ] $HF/$DOT/skills/deslop exists and is not a symlink; skipped" "$TMP/cx-ro-foreign.out"
  check 'codex: read-only foreign: a link gets the skip warning' grep -qF "$HF/$DOT/skills/rex is a symlink to /gone/other/thing, not $CX/skills/rex; skipped" "$TMP/cx-ro-foreign.out"
  check 'codex: read-only foreign: no failure warning' bash -c '! grep -q "is not writable" "$1"' _ "$TMP/cx-ro-foreign.out"
  codex_ends_installed 'read-only foreign' "$TMP/cx-ro-foreign.out"
  check 'codex: read-only foreign: the entries stay' test -d "$HF/$DOT/skills/deslop" -a ! -L "$HF/$DOT/skills/deslop" -a "$(readlink "$HF/$DOT/skills/rex")" = /gone/other/thing

  HQ="$TMP/codex-ro-dangling"
  codex_home "$HQ"
  codex_run "$HQ" "$TMP/cx-ro-dangling0.out" || fail 'codex install failed before the read-only dangling case'
  ln -s "$CX/skills/removed-skill" "$HQ/$DOT/skills/removed-skill"
  chmod 555 "$HQ/$DOT/skills"
  codex_run "$HQ" "$TMP/cx-ro-dangling.out" || fail 'codex install failed with a dangling link in a read-only skills dir'
  chmod 755 "$HQ/$DOT/skills"
  check 'codex: read-only dangling: warns' grep -qF "could not remove dangling link $HQ/$DOT/skills/removed-skill: $HQ/$DOT/skills is not writable" "$TMP/cx-ro-dangling.out"
  check 'codex: read-only dangling: no skill is pending' bash -c '! grep -q "skills not linked" "$1"' _ "$TMP/cx-ro-dangling.out"
  codex_not_installed 'read-only dangling' "$TMP/cx-ro-dangling.out"
  check 'codex: read-only dangling: the warning is the last line' bash -c 'tail -n 1 "$1" | grep -q "WARN.*codex configuration not fully installed"' _ "$TMP/cx-ro-dangling.out"
  check 'codex: read-only dangling: the link stays' test "$(readlink "$HQ/$DOT/skills/removed-skill")" = "$CX/skills/removed-skill"
fi

echo '== codex: a failed AGENTS.md link puts the plain file back'
HL="$TMP/codex-ln-fails"
codex_home "$HL"
echo mine > "$HL/.codex/AGENTS.md"
mkdir -p "$TMP/lnbin"
printf '#!/bin/sh\nfor last; do :; done\n[ "$last" = "%s" ] && exit 1\nexec "%s" "$@"\n' "$HL/.codex/AGENTS.md" "$(command -v ln)" > "$TMP/lnbin/ln"
chmod +x "$TMP/lnbin/ln"
PATH="$TMP/lnbin:$PATH" codex_root_run "$HL" "$TMP/cx-ln.out"
codex_root_done 'failed link' "$HL" "$TMP/cx-ln.out"
check 'codex: failed link: the plain AGENTS.md is back' test "$(cat "$HL/.codex/AGENTS.md")" = mine -a ! -L "$HL/.codex/AGENTS.md"
check 'codex: failed link: no backup is left' test -z "$(find "$HL/.codex" -name '*.pre-mnemosyne*')"
check 'codex: failed link: warns' grep -q 'WARN.*could not link .*/.codex/AGENTS.md' "$TMP/cx-ln.out"
codex_not_installed 'failed link' "$TMP/cx-ln.out"

echo '== codex: a failed operation is reported in the last line'
fail_shim () { # dir, tool, path: a tool in dir that fails when its last argument is that path
  mkdir -p "$1"
  printf '#!/bin/sh\nfor last; do :; done\n[ "$last" = "%s" ] && exit 1\nexec "%s" "$@"\n' "$3" "$(command -v "$2")" > "$1/$2"
  chmod +x "$1/$2"
}
codex_failed_run () { # label, home, shim dir, warning text
  local out="$3.out" rc=0
  PATH="$3:$PATH" codex_run "$2" "$out" || rc=$?
  check "codex: $1: exits 0" test "$rc" -eq 0
  check "codex: $1: warns" grep -qF "$4" "$out"
  codex_not_installed "$1" "$out"
  check "codex: $1: the warning is the last line" bash -c 'tail -n 1 "$1" | grep -q "WARN.*codex configuration not fully installed"' _ "$out"
}
HK="$TMP/codex-relink"
codex_home "$HK"
mkdir -p "$HK/.config/mnemosyne"
echo "$CX" > "$HK/.config/mnemosyne/root"
fake_clone "$TMP/other-clone"
ln -s "$TMP/other-clone/adapters/codex/AGENTS.md" "$HK/.codex/AGENTS.md"
fail_shim "$TMP/shim-relink" ln "$HK/.codex/AGENTS.md"
codex_failed_run 'failed relink' "$HK" "$TMP/shim-relink" "could not relink $HK/.codex/AGENTS.md"
check 'codex: failed relink: the old link stays' test "$(readlink "$HK/.codex/AGENTS.md")" = "$TMP/other-clone/adapters/codex/AGENTS.md"

HP="$TMP/codex-replace"
codex_home "$HP"
ln -s /gone/clone/adapters/codex/AGENTS.md "$HP/.codex/AGENTS.md"
fail_shim "$TMP/shim-replace" ln "$HP/.codex/AGENTS.md"
codex_failed_run 'failed replace' "$HP" "$TMP/shim-replace" "could not replace dangling link $HP/.codex/AGENTS.md"
check 'codex: failed replace: the old link stays' test "$(readlink "$HP/.codex/AGENTS.md")" = /gone/clone/adapters/codex/AGENTS.md

HM="$TMP/codex-rm"
codex_home "$HM"
mkdir -p "$HM/$DOT/skills"
ln -s "$CX/skills/removed-skill" "$HM/$DOT/skills/removed-skill"
fail_shim "$TMP/shim-rm" rm "$HM/$DOT/skills/removed-skill"
codex_failed_run 'failed rm' "$HM" "$TMP/shim-rm" "could not remove dangling link $HM/$DOT/skills/removed-skill"
check 'codex: failed rm: the old link stays' test "$(readlink "$HM/$DOT/skills/removed-skill")" = "$CX/skills/removed-skill"

HC="$TMP/codex-mkdir-home"
make_home "$HC"
fail_shim "$TMP/shim-mkdir-home" mkdir "$HC/.codex"
cp "$TMP/codexbin/codex" "$TMP/shim-mkdir-home/codex"
codex_failed_run 'failed mkdir of the Codex home' "$HC" "$TMP/shim-mkdir-home" "could not create $HC/.codex: AGENTS.md not linked"
check 'codex: failed mkdir of the Codex home: none is created' test ! -e "$HC/.codex"

HD="$TMP/codex-mkdir-skills"
codex_home "$HD"
fail_shim "$TMP/shim-mkdir-skills" mkdir "$HD/$DOT/skills"
codex_failed_run 'failed mkdir of the skills dir' "$HD" "$TMP/shim-mkdir-skills" "could not create $HD/$DOT/skills: skills not linked"
check 'codex: failed mkdir of the skills dir: none is created' test ! -e "$HD/$DOT/skills"

echo '== codex: a private repo with kb/search-kb.sh is not a mnemosyne clone'
HV1="$TMP/codex-private-repo"
codex_home "$HV1"
mkdir -p "$HV1/dots/kb" "$HV1/dots/adapters/codex" "$HV1/$DOT/kb"
touch "$HV1/dots/kb/search-kb.sh" "$HV1/dots/adapters/codex/AGENTS.md" "$HV1/$DOT/kb/search-kb.sh"
ln -s "$HV1/dots/adapters/codex/AGENTS.md" "$HV1/.codex/AGENTS.md"
# Given
# setup above: a foreign repo owns the AGENTS.md link, and the skills parent has its own kb/search-kb.sh
# When
codex_run "$HV1" "$TMP/cx-private.out" || fail 'codex install failed beside a private repo'
# Then
check 'codex: private repo: its AGENTS.md link stays' test "$(readlink "$HV1/.codex/AGENTS.md")" = "$HV1/dots/adapters/codex/AGENTS.md"
expect_link "$HV1/$DOT/skills/deslop" "$CX/skills/deslop"
}
CXMODE=full
codex_sections
# A python that cannot import tomllib and is otherwise the real one.
mkdir -p "$TMP/nopy"
REAL_PYTHON=$(python3 -c 'import sys; print(sys.executable)')
for name in python3 python3.11 python3.12 python3.13 python3.14; do
  printf '#!/bin/sh\ncase "$*" in *"import tomllib"*) exit 1 ;; esac\nexec "%s" "$@"\n' "$REAL_PYTHON" > "$TMP/nopy/$name"
  chmod +x "$TMP/nopy/$name"
done
FULL_PATH="$PATH"
export PATH="$TMP/nopy:$PATH"
CXMODE=nopython
CDX_PYTHON='' codex_sections
export PATH="$FULL_PATH"

echo '== codex: the private store arrives later in the same install, then moves with --adopt'
CXMODE=full
HK1="$TMP/codex-store"
make_home "$HK1"
mkdir -p "$HK1/.codex" "$HK1/.config/mnemosyne" "$HK1/Code/b"
echo "$TMP/private.git" > "$HK1/.config/mnemosyne/private-url"
KA=$(cd "$HK1/Code/shell/mnemosyne" && pwd -P)
git -C "$ROOT" ls-files -co --exclude-standard -z | (cd "$ROOT" && cpio -pdm0 "$HK1/Code/b" 2>/dev/null)
KB2=$(cd "$HK1/Code/b" && pwd -P)
# Given
# setup above: the store is absent until kb/install.sh, which runs after the Codex adapter, clones it
# When
HOME="$HK1" "$KA/install.sh" > "$TMP/store1.out" 2>&1 || fail 'install.sh failed with a private-url and a Codex home'
cp "$HK1/.codex/config.toml" "$TMP/store1.toml" || fail 'no config.toml after the fresh install'
HOME="$HK1" "$KA/install.sh" > "$TMP/store2.out" 2>&1 || fail 'second install.sh failed with a private store'
# Then
check 'codex: store: kb/private was cloned' test -f "$KA/kb/private/note.md"
check 'codex: store: the config names the store' grep -qF "$KA/kb/private" "$TMP/store1.toml"
check 'codex: store: a rerun leaves config.toml' cmp "$TMP/store1.toml" "$HK1/.codex/config.toml"
# When
HOME="$HK1" "$KB2/install.sh" --adopt > "$TMP/store3.out" 2>&1 || fail 'install.sh --adopt failed with a private store'
cp "$HK1/.codex/config.toml" "$TMP/store3.toml"
HOME="$HK1" "$KB2/install.sh" > "$TMP/store4.out" 2>&1 || fail 'install.sh failed after --adopt'
# Then
check 'codex: store: moved to the new clone' test -f "$KB2/kb/private/note.md"
check 'codex: store: the config names the new store' grep -qF "$KB2/kb/private" "$TMP/store3.toml"
check 'codex: store: a rerun after --adopt leaves config.toml' cmp "$TMP/store3.toml" "$HK1/.codex/config.toml"

echo '== codex and opencode: a missing overlay stops the root install before either'
HV2="$TMP/codex-no-overlay"
codex_home "$HV2"
mkdir -p "$HV2/.config/opencode" "$HV2/.config/mnemosyne/overlays"
ln -s /gone/overlay "$HV2/.config/mnemosyne/overlays/extra"
# Given
# setup above: both harness homes exist and one overlay link is dangling
before=$(snapshot "$HV2")
# When
codex_root_run "$HV2" "$TMP/cx-no-overlay.out"
# Then
check 'missing overlay: the root install exits 3' test "$rc" -eq 3
check 'missing overlay: codex and opencode homes are unchanged' test "$before" = "$(snapshot "$HV2")"

echo '== opencode: the user keeps opencode.json, ours holds only plugins and deny rules'
jsonc_check () { # jq filter
  grep -v '^[[:space:]]*//' "$ROOT/adapters/opencode/opencode.jsonc" | jq -e "$1"
}
check 'opencode.jsonc has only $schema, agents and plugins' jsonc_check 'keys == ["$schema", "agents", "plugins"]'
check 'opencode.jsonc agents: only plan and review, only permissions' jsonc_check '.agents | keys == ["plan", "review"] and all(.[]; keys == ["permissions"])'
check 'opencode.jsonc agents: the deny rules' jsonc_check '.agents | map_values(.permissions) == ({plan: ["edit", "shell"], review: ["edit", "shell", "subagent", "webfetch", "todowrite"]} | map_values(map({action: ., resource: "*", effect: "deny"})))'

HOC="$TMP/oc-clone"
make_home "$HOC"
OC=$(cd "$HOC/Code/shell/mnemosyne" && pwd -P)
oc_home () { # home: an opencode config dir, installed from $OC
  mkdir -p "$1/.config/opencode"
}
oc_run () { # home, output file, install.sh args...
  local home="$1" out="$2"; shift 2
  HOME="$home" MNEMOSYNE_OWNER_ROOT="${OC_OWNER-}" "$OC/adapters/opencode/install.sh" "$@" > "$out" 2>&1 || fail "opencode install failed in $home"
}
oc_link_ours () { ln -s "$OC/adapters/opencode/opencode.json" "$1/.config/opencode/opencode.json"; }
plain_file () { # path, content
  [[ -f "$1" && ! -L "$1" && "$(cat "$1")" == "$2" ]]
}

H="$TMP/oc-user"; oc_home "$H"; C="$H/.config/opencode"
echo '{"update":"disable"}' > "$C/opencode.json"
cp "$C/opencode.json" "$TMP/oc-user.json"
oc_run "$H" "$TMP/oc-user.out"
check 'opencode: a regular opencode.json is byte-identical' cmp -s "$C/opencode.json" "$TMP/oc-user.json"
check 'opencode: it is still a regular file' test ! -L "$C/opencode.json"
check 'opencode: no backup of it is made' test -z "$(find "$C" -name 'opencode.json.pre-*')"
expect_link "$C/plugins/mnemosyne" "$OC/adapters/opencode/plugin"
expect_link "$C/opencode.jsonc" "$OC/adapters/opencode/opencode.jsonc"

H="$TMP/oc-restore"; oc_home "$H"; C="$H/.config/opencode"
oc_link_ours "$H"
echo mine > "$C/opencode.json.pre-mnemosyne"
before=$(snapshot "$H")
oc_run "$H" "$TMP/oc-restore-dry.out" --dry-run
check 'opencode: dry run of a release changes nothing' test "$before" = "$(snapshot "$H")"
check 'opencode: dry run says would restore' grep -qF "would restore $C/opencode.json.pre-mnemosyne to $C/opencode.json" "$TMP/oc-restore-dry.out"
oc_run "$H" "$TMP/oc-restore.out"
check 'opencode: .pre-mnemosyne is restored' plain_file "$C/opencode.json" mine
check 'opencode: the restored backup is gone' test ! -e "$C/opencode.json.pre-mnemosyne"
check 'opencode: the repo file is not written through the link' cmp -s "$ROOT/adapters/opencode/opencode.json" "$OC/adapters/opencode/opencode.json"
before=$(snapshot "$H")
oc_run "$H" "$TMP/oc-restore2.out"
check 'opencode: second run after a release changes nothing' test "$before" = "$(snapshot "$H")"

H="$TMP/oc-oldname"; oc_home "$H"; C="$H/.config/opencode"
oc_link_ours "$H"
echo oldest > "$C/opencode.json.pre-agent-home"
oc_run "$H" "$TMP/oc-oldname.out"
check 'opencode: .pre-agent-home alone is restored' plain_file "$C/opencode.json" oldest

H="$TMP/oc-many"; oc_home "$H"; C="$H/.config/opencode"
oc_link_ours "$H"
echo oldest > "$C/opencode.json.pre-agent-home"
echo plain > "$C/opencode.json.pre-mnemosyne"
echo first > "$C/opencode.json.pre-mnemosyne.20260101000000"
echo newest > "$C/opencode.json.pre-mnemosyne.20260202000000"
oc_run "$H" "$TMP/oc-many.out"
check 'opencode: the newest backup is restored' plain_file "$C/opencode.json" newest
check 'opencode: the other backups stay' test "$(cat "$C/opencode.json.pre-agent-home" "$C/opencode.json.pre-mnemosyne" "$C/opencode.json.pre-mnemosyne.20260101000000" | tr '\n' ' ')" = 'oldest plain first '
check 'opencode: the other backups are named' grep -q "other backups left in place:.*pre-agent-home.*pre-mnemosyne .*20260101000000" "$TMP/oc-many.out"

H="$TMP/oc-nobackup"; oc_home "$H"; C="$H/.config/opencode"
oc_link_ours "$H"
before=$(snapshot "$H")
oc_run "$H" "$TMP/oc-nobackup-dry.out" --dry-run
check 'opencode: dry run of a removal changes nothing' test "$before" = "$(snapshot "$H")"
check 'opencode: dry run says would remove' grep -qF "would remove link $C/opencode.json" "$TMP/oc-nobackup-dry.out"
oc_run "$H" "$TMP/oc-nobackup.out"
check 'opencode: our link without a backup is removed' test ! -e "$C/opencode.json" -a ! -L "$C/opencode.json"

H="$TMP/oc-foreign"; oc_home "$H"; C="$H/.config/opencode"
echo theirs > "$TMP/oc-theirs.json"
ln -s "$TMP/oc-theirs.json" "$C/opencode.json"
echo mine > "$C/opencode.json.pre-mnemosyne"
echo theirs > "$C/opencode.jsonc"
mkdir -p "$C/plugins/other"
echo x > "$C/plugins/other/index.js"
oc_run "$H" "$TMP/oc-foreign.out"
check 'opencode: a foreign opencode.json link stays' test "$(readlink "$C/opencode.json")" = "$TMP/oc-theirs.json"
check 'opencode: its backup stays' plain_file "$C/opencode.json.pre-mnemosyne" mine
check 'opencode: a foreign opencode.jsonc stays' plain_file "$C/opencode.jsonc" theirs
check 'opencode: no backup of the jsonc' test -z "$(find "$C" -name 'opencode.jsonc.*')"
for name in cc-safety-net envsitter-guard opencode-notify; do
  check "opencode: hint for $name" grep -qF "opencode plugin add $name" "$TMP/oc-foreign.out"
done
check 'opencode: hint to copy the agents block' grep -qF "copy the \"agents\" block from $OC/adapters/opencode/opencode.jsonc" "$TMP/oc-foreign.out"
check 'opencode: a foreign plugin is untouched' plain_file "$C/plugins/other/index.js" x
expect_link "$C/plugins/mnemosyne" "$OC/adapters/opencode/plugin"

H="$TMP/oc-plugfile"; oc_home "$H"; C="$H/.config/opencode"
echo x > "$C/plugins"
oc_run "$H" "$TMP/oc-plugfile.out"
check 'opencode: a plugins file stays' plain_file "$C/plugins" x
check 'opencode: a plugins file warns' grep -q 'WARN.*plugins is not a directory' "$TMP/oc-plugfile.out"
expect_link "$C/opencode.jsonc" "$OC/adapters/opencode/opencode.jsonc"
check 'opencode: no hint for our own jsonc' bash -c '! grep -q "plugin add" "$1"' _ "$TMP/oc-plugfile.out"

H="$TMP/oc-stale"; oc_home "$H"; C="$H/.config/opencode"
ln -s /gone/old-clone/adapters/opencode/opencode.json "$C/opencode.json"
echo mine > "$C/opencode.json.pre-mnemosyne"
oc_run "$H" "$TMP/oc-stale.out"
check 'opencode: a dangling old-clone link is released' plain_file "$C/opencode.json" mine

H="$TMP/oc-oldlayout"; oc_home "$H"; C="$H/.config/opencode"
ln -s /gone/dotfiles/opencode/.opencode/opencode.json "$C/opencode.json"
echo mine > "$C/opencode.json.pre-mnemosyne"
oc_run "$H" "$TMP/oc-oldlayout.out"
check 'opencode: a dangling old dotfiles link is released' plain_file "$C/opencode.json" mine

# The user's own dangling link into the old default dir is not ours to delete.
theirs="$TMP/${DOT}/my/opencode.json"
H="$TMP/oc-dotlink"; oc_home "$H"; C="$H/.config/opencode"
ln -s "$theirs" "$C/opencode.json"
oc_run "$H" "$TMP/oc-dotlink.out"
check 'opencode: a foreign dangling link stays' test "$(readlink "$C/opencode.json")" = "$theirs"
echo mine > "$C/opencode.json.pre-mnemosyne"
oc_run "$H" "$TMP/oc-dotlink2.out"
check 'opencode: a foreign dangling link stays beside a backup' test "$(readlink "$C/opencode.json")" = "$theirs"
check 'opencode: and the backup is not consumed' plain_file "$C/opencode.json.pre-mnemosyne" mine

LIVE="$TMP/oc-live-clone"
mkdir -p "$LIVE/kb" "$LIVE/adapters/opencode"
fake_clone "$LIVE"
echo theirs > "$LIVE/adapters/opencode/opencode.json"
H="$TMP/oc-takeover"; oc_home "$H"; C="$H/.config/opencode"
ln -s "$LIVE/adapters/opencode/opencode.json" "$C/opencode.json"
echo mine > "$C/opencode.json.pre-mnemosyne"
before=$(snapshot "$H")
OC_OWNER="$LIVE" oc_run "$H" "$TMP/oc-takeover-other.out"
check 'opencode: a live clone that owns keeps its link' test "$before" = "$(snapshot "$H")"
OC_OWNER="$OC" oc_run "$H" "$TMP/oc-takeover.out"
check 'opencode: a taken-over live clone link is released' plain_file "$C/opencode.json" mine
check 'opencode: and it is a regular file' test ! -L "$C/opencode.json"
check 'opencode: the other clone is not written through' plain_file "$LIVE/adapters/opencode/opencode.json" theirs

H="$TMP/oc-norepofile"; oc_home "$H"; C="$H/.config/opencode"
oc_link_ours "$H"
mv "$OC/adapters/opencode/opencode.json" "$TMP/oc-repo.json"
oc_run "$H" "$TMP/oc-norepofile.out"
mv "$TMP/oc-repo.json" "$OC/adapters/opencode/opencode.json"
check 'opencode: the link is released with the repo file gone' test ! -L "$C/opencode.json"

H="$TMP/oc-other"; oc_home "$H"; C="$H/.config/opencode"
oc_link_ours "$H"
echo mine > "$C/opencode.json.pre-mnemosyne"
before=$(snapshot "$H")
OC_OWNER="$TMP/other-clone2" oc_run "$H" "$TMP/oc-other.out"
check 'opencode: another root owns: nothing changes' test "$before" = "$(snapshot "$H")"

H="$TMP/oc-skills"; oc_home "$H"; C="$H/.config/opencode"
mkdir -p "$C/skills/deslop"
echo theirs > "$C/skills/deslop/SKILL.md"
ln -s "$OC/adapters/opencode/skills/removed-skill" "$C/skills/removed-skill"
ln -s /gone/other/thing "$C/skills/foreign-link"
oc_run "$H" "$TMP/oc-skills.out"
check 'opencode: a real skills dir stays one' test -d "$C/skills" -a ! -L "$C/skills"
for skill in "$OC"/adapters/opencode/skills/*; do
  [[ "${skill##*/}" == deslop ]] || expect_link "$C/skills/${skill##*/}" "$skill"
done
check 'opencode: a foreign skill of the same name stays' plain_file "$C/skills/deslop/SKILL.md" theirs
check 'opencode: a dangling link to a removed skill is dropped' test ! -L "$C/skills/removed-skill"
check 'opencode: a foreign dangling skill link stays' test -L "$C/skills/foreign-link"
before=$(snapshot "$H")
oc_run "$H" "$TMP/oc-skills2.out"
check 'opencode: second run with a real skills dir changes nothing' test "$before" = "$(snapshot "$H")"
if [[ "$(id -u)" != 0 ]]; then
  H="$TMP/oc-rodir"; oc_home "$H"; C="$H/.config/opencode"
  mkdir -p "$C/skills"
  chmod 555 "$C/skills"
  oc_run "$H" "$TMP/oc-rodir.out"
  chmod 755 "$C/skills"
  check 'opencode: an unwritable skills dir warns' grep -q 'WARN.*is not writable: skills not linked' "$TMP/oc-rodir.out"
  check 'opencode: and the install goes on' grep -q 'opencode configuration installed' "$TMP/oc-rodir.out"

  H="$TMP/oc-roplug"; oc_home "$H"; C="$H/.config/opencode"
  mkdir -p "$C/plugins"
  chmod 555 "$C/plugins"
  oc_run "$H" "$TMP/oc-roplug-dry.out" --dry-run
  oc_run "$H" "$TMP/oc-roplug.out"
  chmod 755 "$C/plugins"
  for out in oc-roplug-dry oc-roplug; do
    check "opencode: $out warns" grep -q 'WARN.*plugins is not writable: mnemosyne plugin not linked' "$TMP/$out.out"
  done
  check 'opencode: unwritable plugins: no plugin link' test ! -L "$C/plugins/mnemosyne"
  for f in AGENTS.md settings.json opencode.jsonc; do expect_link "$C/$f" "$OC/adapters/opencode/$f"; done
  for d in skills snippet learnings; do expect_link "$C/$d" "$OC/adapters/opencode/$d"; done

  rmdir "$C/plugins"
  chmod 555 "$C"
  oc_run "$H" "$TMP/oc-noplug-dry.out" --dry-run
  oc_run "$H" "$TMP/oc-noplug.out"
  chmod 755 "$C"
  for out in oc-noplug-dry oc-noplug; do
    check "opencode: $out warns" grep -q 'WARN.*opencode is not writable: mnemosyne plugin not linked' "$TMP/$out.out"
    check "opencode: $out goes on" grep -q 'opencode configuration installed' "$TMP/$out.out"
  done
fi

echo '== opencode plugin content'
if [[ -z "$NODE" ]]; then
  echo '  node not installed, skipped'
else
  P="$TMP/oc-plugin"
  mkdir -p "$P/node_modules/@opencode/plugin"
  cp "$ROOT/adapters/opencode/plugin/index.js" "$P/index.js"
  echo '{"type":"module"}' > "$P/package.json"
  echo '{"type":"module","exports":"./index.js"}' > "$P/node_modules/@opencode/plugin/package.json"
  echo 'export const Plugin = { define: (plugin) => plugin };' > "$P/node_modules/@opencode/plugin/index.js"
  cat > "$P/check.js" <<'EOF'
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import plugin from "./index.js";

const [name, configPath] = process.argv.slice(2);
const sentinel = { action: "sentinel", resource: "*", effect: "allow" };
const userMcp = { type: "local", command: ["mine"] };

async function run(servers) {
  const agents = {};
  let model;
  await plugin.setup({
    agent: { transform: async (fn) => fn({ update: (id, apply) => apply((agents[id] ??= { permissions: [sentinel] })) }) },
    model: { transform: async (fn) => fn({ default: { set: (providerID, id) => (model = providerID + "/" + id) } }) },
    mcp: { transform: async (fn) => fn({ get: (key) => servers.get(key), set: (key, value) => servers.set(key, value) }) },
  });
  return { agents, model, servers };
}

const { agents, model, servers } = await run(new Map());
if (name === "shape") {
  assert.equal(plugin.id, "mnemosyne");
  assert.deepEqual(Object.keys(agents).sort(), ["build", "plan", "review"]);
  for (const agent of Object.values(agents)) assert.deepEqual(agent.permissions[0], sentinel);
} else if (name === "config-denies") {
  const source = readFileSync(configPath, "utf8").replace(/^\s*\/\/.*$/gm, "");
  for (const [id, { permissions }] of Object.entries(JSON.parse(source).agents)) {
    assert.deepEqual(permissions, agents[id].permissions.filter((rule) => rule.effect === "deny"), id);
  }
} else if (name === "user-mcp") {
  const kept = await run(new Map([["aws-mcp", userMcp]]));
  assert.equal(kept.servers.get("aws-mcp"), userMcp);
} else {
  // Parity with the V1 opencode.json; drop this block when that file goes.
  const config = JSON.parse(readFileSync(configPath, "utf8"));
  const action = (key) => ({ bash: "shell", task: "subagent" })[key] ?? key;
  if (name === "model") assert.equal(model, config.model);
  else if (name === "mcp") assert.deepEqual(servers.get("aws-mcp").command, config.mcp["aws-mcp"].command);
  else {
    const want = config.agent[name];
    const got = agents[name];
    assert.equal(got.description, want.description);
    assert.equal(got.mode, want.mode);
    assert.equal(got.model.providerID + "/" + got.model.id, want.model);
    assert.deepEqual(
      got.permissions.slice(1),
      Object.entries(want.permission).map(([key, effect]) => ({ action: action(key), resource: "*", effect })),
    );
  }
}
EOF
  for name in shape build plan review model mcp user-mcp; do
    check "opencode plugin: $name" "$NODE" "$P/check.js" "$name" "$ROOT/adapters/opencode/opencode.json"
  done
  check 'opencode plugin: opencode.jsonc repeats its deny rules' "$NODE" "$P/check.js" config-denies "$ROOT/adapters/opencode/opencode.jsonc"
fi

echo "Passed: $PASS, Failed: $FAIL"
[[ "$FAIL" -eq 0 ]]
