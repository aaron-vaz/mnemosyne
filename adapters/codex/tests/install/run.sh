#!/usr/bin/env bash
# Runs adapters/codex/install.sh from a copy of the clone in a fake HOME. Never touches the real one.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd -P)
REPO=$(cd "$HERE/../../../.." && pwd -P)
# shellcheck source=../../find-python.sh
source "$HERE/../../find-python.sh"
PY=$(codex_python) || { echo "FAIL: no Python with tomllib"; exit 1; }
PY=$("$PY" -I -c 'import sys; print(sys.executable)')

TMP=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$TMP"' EXIT
unset CODEX_HOME XDG_STATE_HOME CDX_PYTHON "${!MNEMOSYNE_@}"
export TMPDIR="$TMP" KB_EVENTS=off GIT_CONFIG_NOSYSTEM=1

# Codex's user skills live below this dir of HOME.
DOT=.agents
PASS=0 FAIL=0 SKIP=0
pass () { PASS=$((PASS + 1)); echo "  PASS: $1"; }
fail () { FAIL=$((FAIL + 1)); echo "  FAIL: $1"; }
skip () { SKIP=$((SKIP + 1)); echo "  SKIP: $1"; }
check () { local desc="$1"; shift; if "$@" >/dev/null 2>&1; then pass "$desc"; else fail "$desc"; fi; }
same () { if [[ "$2" == "$3" ]]; then pass "$1"; else fail "$1"; diff <(printf '%s\n' "$2") <(printf '%s\n' "$3") | head -20 || true; fi; }
links_to () { [[ -L "$1" && "$(readlink "$1")" == "$2" ]]; }
linked () { check "$1: ${2#"$H"/} links to ${3#"$H"/}" links_to "$2" "$3"; }
absent () { [[ ! -e "$1" && ! -L "$1" ]]; }
has () { check "$1" grep -qF -- "$2" "$3"; }
lacks () { if grep -qF -- "$2" "$3"; then fail "$1"; else pass "$1"; fi; }

TEMPLATE="$TMP/template"
mkdir -p "$TEMPLATE"
(cd "$REPO" && COPYFILE_DISABLE=1 tar --exclude ./.git --exclude ./kb/private --exclude __pycache__ -cf - .) | (cd "$TEMPLATE" && tar -xf -)

new_home () { # name: sets H, R (the clone), CH, ST (the state dir), SK
  H="$TMP/$1"
  R="$H/Code/shell/mnemosyne"
  CH="$H/.codex"
  ST="$H/.config/mnemosyne/state/codex"
  SK="$H/$DOT/skills"
  mkdir -p "$R" "$CH"
  cp -R "$TEMPLATE/." "$R/"
}
run () { # output name, args...: sets rc
  OUT="$TMP/$1.log"
  shift
  rc=0
  HOME="$H" "$R/adapters/codex/install.sh" "$@" >"$OUT" 2>&1 || rc=$?
}
ok () { if [[ "$rc" == 0 ]]; then pass "$1: exits 0"; else fail "$1: exits $rc"; tail -20 "$OUT"; fi; }
put () { mkdir -p "$(dirname "$1")"; printf '%s\n' "$2" >"$1"; }
everything () { find "$H" -ls | sed "s|$H|HOME|g" | LC_ALL=C sort; }
touched () { find "$CH" "$H/$DOT" -ls 2>/dev/null | sed "s|$H|HOME|g" | LC_ALL=C sort; }
# Names, link targets and file contents.
manifest () {
  local p
  (cd "$H" && find .codex "$DOT" | LC_ALL=C sort) | while IFS= read -r p; do
    if [[ -L "$H/$p" ]]; then printf 'L %s %s\n' "$p" "$(readlink "$H/$p")"
    elif [[ -f "$H/$p" ]]; then printf 'F %s %s\n' "$p" "$(cksum <"$H/$p")"
    else printf 'D %s\n' "$p"; fi
  done
}
toml () { # file, Python expression over c
  "$PY" -I -c 'import sys,tomllib; c=tomllib.load(open(sys.argv[1],"rb")); sys.exit(not eval(sys.argv[2]))' "$1" "$2"
}
parses () { # label: every TOML and JSON output of the home
  check "$1: every TOML and JSON output parses" "$PY" -I - "$ST/out" "$CH/config.toml" <<'PY'
import json, sys, tomllib
from pathlib import Path
out = Path(sys.argv[1])
files = [p for p in out.rglob("*") if p.suffix in (".toml", ".json") and p.is_file()]
files += [Path(sys.argv[2])] if Path(sys.argv[2]).exists() else []
assert files
for path in files:
    text = path.read_text()
    json.loads(text) if path.suffix == ".json" else tomllib.loads(text)
PY
}

echo '== fresh home, no overlay, no config.toml'
new_home plain
before=$(everything)
run plain-dry --dry-run; ok 'dry run'
same 'dry run changes nothing' "$before" "$(everything)"
has 'dry run says what it would link' "would link $CH/hooks.json -> $ST/out/hooks.json" "$OUT"
run plain; ok 'install'
has 'ends installed' 'codex configuration installed' "$OUT"
linked 'install' "$CH/AGENTS.md" "$ST/out/AGENTS.md"
linked 'install' "$CH/hooks.json" "$ST/out/hooks.json"
linked 'install' "$CH/rules/mnemosyne.rules" "$ST/out/rules/default.rules"
linked 'install' "$CH/agents/implementer.toml" "$ST/out/agents/implementer.toml"
linked 'install' "$SK/rex" "$R/skills/rex"
linked 'install' "$SK/lang-python" "$ST/out/agents-skills/lang-python"
check 'the user rules file is not touched' absent "$CH/rules/default.rules"
check 'config.toml is a real file' test -f "$CH/config.toml" -a ! -L "$CH/config.toml"
parses 'install'
before=$(touched)
run plain-again; ok 'second run'
same 'second run changes nothing' "$before" "$(touched)"
lacks 'second run has no WARN' WARN "$OUT"

echo '== dry run after an install changes nothing'
before=$(everything)
run plain-dry2 --dry-run; ok 'dry run'
same 'dry run after install changes nothing' "$before" "$(everything)"

echo '== --links-only'
new_home links
run links --links-only; ok '--links-only'
linked '--links-only' "$CH/hooks.json" "$ST/out/hooks.json"
check '--links-only writes no config.toml' absent "$CH/config.toml"

echo '== existing config.toml: model keys, projects and secrets are kept'
new_home existing
cat >"$CH/config.toml" <<'EOF'
model = "my-model"
model_reasoning_effort = "low"

[projects."/srv/work"]
trust_level = "trusted"

[mcp_servers.private]
command = "private-server"
env = { API_TOKEN = "s3cr3t-value" }
EOF
cp "$CH/config.toml" "$H/config.before"
run existing; ok 'install'
check 'model keys stay' toml "$CH/config.toml" 'c["model"]=="my-model" and c["model_reasoning_effort"]=="low"'
check 'projects stay' toml "$CH/config.toml" 'c["projects"]["/srv/work"]["trust_level"]=="trusted"'
check 'the MCP secret stays' toml "$CH/config.toml" 'c["mcp_servers"]["private"]["env"]["API_TOKEN"]=="s3cr3t-value"'
check 'the earlier config is backed up byte for byte' cmp "$H/config.before" "$ST/backups/config-1.toml"
lacks 'no secret in the output' s3cr3t-value "$OUT"
parses 'existing config'
cp "$CH/config.toml" "$H/config.after"
run existing-again; ok 'second run'
check 'second run leaves config.toml' cmp "$H/config.after" "$CH/config.toml"

echo '== overlay'
new_home overlay
O="$H/overlay-src"
mkdir -p "$H/.config/mnemosyne/overlays"
ln -s "$O" "$H/.config/mnemosyne/overlays/demo"
put "$O/adapters/codex/config.toml" '[mcp_servers.demo]
command = "demo-server"
args = ["${OVERLAY}/serve"]'
put "$O/adapters/claude/settings.json" '{"hooks":{"PreToolUse":[{"matcher":"Bash","hooks":[{"type":"command","command":"$HOME/.claude/hooks/demo-guard.sh"}]}]}}'
put "$O/adapters/codex/hook-map.json" '{"hooks":[{"id":"pre.demo","event":"PreToolUse","match":"demo-guard.sh","status":"portable","target":"hooks/demo-guard.sh"}]}'
put "$O/adapters/claude/hooks/demo-guard.sh" '#!/bin/sh
exit 0'
chmod +x "$O/adapters/claude/hooks/demo-guard.sh"
put "$O/adapters/claude/agents/helper.md" '---
name: helper
description: Helps with the demo.
model: sonnet
---

Help.'
put "$O/skills/demo-skill/SKILL.md" '---
name: demo-skill
description: A demo skill.
---

Demo.'
put "$O/skills/deslop/SKILL.md" '---
name: deslop
description: The overlay version.
---

Theirs.'
put "$O/adapters/claude/exclude" 'skills/deslop'
put "$O/adapters/codex/exclude" 'skills/rex # not here'
put "$O/adapters/codex/preamble.md" 'Demo preamble line.'
put "$O/adapters/codex/models.map" 'agent.helper=demo-model:high'
# A direct link from an earlier run without the overlay.
mkdir -p "$SK"
ln -s "$R/skills/rex" "$SK/rex"
ln -s "$R/skills/deslop" "$SK/deslop"
run overlay; ok 'install'
check 'MCP server' toml "$CH/config.toml" 'c["mcp_servers"]["demo"]["command"]=="demo-server"'
has 'hook' demo-guard.sh "$ST/out/hooks.json"
linked 'agent' "$CH/agents/helper.toml" "$ST/out/agents/helper.toml"
check 'models row' toml "$CH/agents/helper.toml" 'c["model"]=="demo-model"'
linked 'skill' "$SK/demo-skill" "$ST/out/agents-skills/demo-skill"
linked 'replaced skill' "$SK/deslop" "$ST/out/agents-skills/deslop"
check 'excluded skill: the earlier link is removed' absent "$SK/rex"
has 'preamble' 'Demo preamble line.' "$CH/AGENTS.md"
parses 'overlay'
before=$(touched)
run overlay-again; ok 'second run'
same 'second run changes nothing' "$before" "$(touched)"
rm "$H/.config/mnemosyne/overlays/demo"
run overlay-gone; ok 'overlay removed'
linked 'overlay removed' "$SK/deslop" "$R/skills/deslop"
linked 'overlay removed' "$SK/rex" "$R/skills/rex"
check 'overlay removed: its skill link is pruned' absent "$SK/demo-skill"
check 'overlay removed: its agent link is pruned' absent "$CH/agents/helper.toml"
check 'overlay removed: its MCP server is gone' toml "$CH/config.toml" '"demo" not in c.get("mcp_servers",{})'

echo '== a foreign hooks.json or rules link: no config; a foreign AGENTS.md link: config'
new_home foreign-hooks
ln -s /srv/other/hooks.json "$CH/hooks.json"
run foreign-hooks; ok 'install'
linked 'foreign hooks' "$CH/hooks.json" /srv/other/hooks.json
check 'foreign hooks: no config' absent "$CH/config.toml"
has 'foreign hooks: not fully installed' 'not fully installed' "$OUT"
run foreign-hooks-links --links-only
check '--links-only exits non-zero without the hooks' test "$rc" -ne 0
new_home foreign-rules
mkdir -p "$CH/rules"
ln -s /srv/other/x.rules "$CH/rules/mnemosyne.rules"
run foreign-rules; ok 'install'
check 'foreign rules: no config' absent "$CH/config.toml"
new_home foreign-agents
ln -s /srv/other/AGENTS.md "$CH/AGENTS.md"
run foreign-agents; ok 'install'
linked 'foreign AGENTS.md' "$CH/AGENTS.md" /srv/other/AGENTS.md
check 'foreign AGENTS.md: config is written' test -f "$CH/config.toml"

echo '== a plain hooks.json is moved aside'
new_home plain-hooks
echo '{"mine":1}' >"$CH/hooks.json"
run plain-hooks; ok 'install'
check 'moved aside with its content' test "$(cat "$CH/hooks.json.pre-mnemosyne")" = '{"mine":1}'
linked 'plain hooks' "$CH/hooks.json" "$ST/out/hooks.json"
has 'says that its hooks no longer run' 'its hooks no longer run' "$OUT"

echo '== another STATE spelling is ours'
new_home spelling
run spelling; ok 'install'
ln -s "$H" "$TMP/spelling-alias"
ln -sfn "$TMP/spelling-alias/.config/mnemosyne/state/codex/out/AGENTS.md" "$CH/AGENTS.md"
run spelling-again; ok 'second run'
linked 'other spelling is relinked' "$CH/AGENTS.md" "$ST/out/AGENTS.md"

echo '== old generated links'
old_fixture () {
  D="$H/dots/tooling/codex"
  put "$D/out/.cdx-generated" x
  put "$D/out/AGENTS.md" old
  put "$D/out/hooks.json" '{}'
  put "$D/out/rules/default.rules" '# old'
  put "$D/out/agents/old.toml" 'name = "old"'
  put "$D/out/agents-skills/rex/SKILL.md" old
  put "$D/out/agents-skills/old-only/SKILL.md" old
  mkdir -p "$CH/rules" "$CH/agents" "$SK"
  ln -s "$D/out/AGENTS.md" "$CH/AGENTS.md"
  ln -s "$D/out/hooks.json" "$CH/hooks.json"
  ln -s "$D/out/rules/default.rules" "$CH/rules/default.rules"
  ln -s "$D/out/agents/old.toml" "$CH/agents/old.toml"
  ln -s "$D/out/agents-skills/rex" "$SK/rex"
  ln -s "$D/out/agents-skills/old-only" "$SK/old-only"
  ln -s "$H/gone/codex/out/agents-skills/dead" "$SK/dead"
  ln -s "$H/elsewhere/out/thing" "$SK/foreign"
  put "$CH/config.toml" 'model = "my-model"'
}
new_home old
old_fixture
original=$(manifest)
run old; ok 'normal run'
same 'normal run leaves everything alone' "$original" "$(manifest)"
has 'says how to switch' "$R/adapters/codex/install.sh --replace-generated" "$OUT"
run old-links --links-only
check '--links-only exits non-zero beside old links' test "$rc" -ne 0
before=$(everything)
run old-dry --replace-generated --dry-run; ok 'replace dry run'
same 'replace dry run changes nothing' "$before" "$(everything)"
run old-replace --replace-generated; ok 'replace'
linked 'replace' "$CH/AGENTS.md" "$ST/out/AGENTS.md"
linked 'replace' "$CH/hooks.json" "$ST/out/hooks.json"
linked 'replace' "$SK/rex" "$R/skills/rex"
linked 'replace leaves a foreign link' "$SK/foreign" "$H/elsewhere/out/thing"
for gone in "$CH/rules/default.rules" "$CH/agents/old.toml" "$SK/old-only" "$SK/dead"; do
  check "replace removes ${gone#"$H"/}" absent "$gone"
done
check 'replace writes the config' toml "$CH/config.toml" 'c["model"]=="my-model" and "permissions" in c'
record=$(cat "$ST/replaced-links.tsv")
run old-replace2 --replace-generated; ok 'replace again'
same 'a second replace keeps the record' "$record" "$(cat "$ST/replaced-links.tsv")"
before=$(everything)
run old-restore-dry --restore-generated --dry-run; ok 'restore dry run'
same 'restore dry run changes nothing' "$before" "$(everything)"
run old-restore --restore-generated; ok 'restore'
same 'restore is byte for byte' "$original" "$(manifest)"
check 'the record is forgotten' absent "$ST/replaced-links.tsv"

echo '== --replace-generated interrupted half way, then rerun'
new_home interrupted
old_fixture
original=$(manifest)
mkdir -p "$TMP/killbin"
printf '#!/bin/sh\nfor last; do :; done\n[ "$last" = "%s" ] && { kill -TERM "$PPID"; exit 1; }\nexec "%s" "$@"\n' \
  "$CH/rules/mnemosyne.rules" "$(command -v ln)" >"$TMP/killbin/ln"
chmod +x "$TMP/killbin/ln"
PATH="$TMP/killbin:$PATH" run interrupted --replace-generated
check 'the run was interrupted' test "$rc" -ne 0
check 'it stopped half way' links_to "$CH/rules/default.rules" "$D/out/rules/default.rules"
run resumed --replace-generated; ok 'rerun'
linked 'rerun' "$CH/rules/mnemosyne.rules" "$ST/out/rules/default.rules"
run interrupted-restore --restore-generated; ok 'restore'
same 'restore after an interrupted replace is byte for byte' "$original" "$(manifest)"

echo '== restore keeps a file that has appeared since'
new_home appeared
old_fixture
run appeared --replace-generated; ok 'replace'
echo 'mine' >"$CH/rules/default.rules"
run appeared-restore --restore-generated; ok 'restore'
check 'the file stays' test "$(cat "$CH/rules/default.rules")" = mine
has 'the record keeps that row' "$CH/rules/default.rules" "$ST/replaced-links.tsv"

echo '== replace and restore twice, with a user edit between'
new_home twice
old_fixture
run twice --replace-generated; ok 'replace'
echo '[projects."/a"]' >>"$CH/config.toml"
run twice-restore --restore-generated; ok 'restore of an edited config'
has 'declined config: nothing restored' 'codex configuration: nothing restored' "$OUT"
lacks 'declined config: not called restored' 'configuration restored' "$OUT"
put "$CH/config.toml" 'model = "mine"'
cp "$CH/config.toml" "$H/config.user"
run twice-again --replace-generated; ok 'second replace'
run twice-restore2 --restore-generated; ok 'second restore'
check 'the latest config of the user comes back' cmp "$H/config.user" "$CH/config.toml"

echo '== the same when the restore kept a row'
new_home twice-left
old_fixture
run left --replace-generated; ok 'replace'
echo mine >"$CH/rules/default.rules"
echo '[projects."/a"]' >>"$CH/config.toml"
run left-restore --restore-generated; ok 'restore'
rm "$CH/rules/default.rules"
put "$CH/config.toml" 'model = "mine"'
cp "$CH/config.toml" "$H/config.user"
run left-again --replace-generated; ok 'second replace'
run left-restore2 --restore-generated; ok 'second restore'
check 'the latest config of the user comes back' cmp "$H/config.user" "$CH/config.toml"

echo '== a plain file that the replace moved aside comes back'
new_home moved
old_fixture
rm "$CH/hooks.json"
echo '{"mine":1}' >"$CH/hooks.json"
original=$(manifest)
run moved --replace-generated; ok 'replace'
run moved-restore-dry --restore-generated --dry-run; ok 'restore dry run'
has 'dry run names the move' "would move $CH/hooks.json.pre-mnemosyne back" "$OUT"
run moved-restore --restore-generated; ok 'restore'
same 'restore with a moved file is byte for byte' "$original" "$(manifest)"
run moved-nothing --restore-generated; ok 'restore again'
has 'no record: nothing restored' 'codex configuration: nothing restored' "$OUT"
lacks 'no record: not called restored' 'configuration restored' "$OUT"
run moved-again --replace-generated; ok 'replace'
rm "$CH/hooks.json"
echo '{"new":1}' >"$CH/hooks.json"
run moved-taken --restore-generated; ok 'restore'
check 'the newer file stays' test "$(cat "$CH/hooks.json")" = '{"new":1}'
has 'names where the earlier file is' "your earlier file stays at $CH/hooks.json.pre-mnemosyne" "$OUT"

echo '== the replace dry run lists what it would remove'
new_home preview
old_fixture
run preview --replace-generated --dry-run; ok 'replace dry run'
for gone in "$CH/rules/default.rules" "$CH/agents/old.toml" "$SK/old-only"; do
  has "dry run lists ${gone#"$H"/}" "would remove old generated link $gone" "$OUT"
done

echo '== rules and agents that are old directory links'
new_home dirlinks
old_fixture
rm -r "$CH/rules" "$CH/agents"
ln -s "$D/out/rules" "$CH/rules"
ln -s "$D/out/agents" "$CH/agents"
put "$D/out/agents/implementer.toml" 'name = "implementer"'
original=$(manifest)
generated=$(find "$D" -ls | LC_ALL=C sort)
run dirs-dry --replace-generated --dry-run; ok 'replace dry run'
lacks 'no false skip' 'skipped' "$OUT"
run dirs --replace-generated; ok 'replace'
check 'rules is a directory' test -d "$CH/rules" -a ! -L "$CH/rules"
linked 'directory link' "$CH/rules/mnemosyne.rules" "$ST/out/rules/default.rules"
linked 'directory link' "$CH/agents/implementer.toml" "$ST/out/agents/implementer.toml"
check 'config written' grep -q permissions "$CH/config.toml"
same 'nothing is written into the old directory' "$generated" "$(find "$D" -ls | LC_ALL=C sort)"
run dirs-restore --restore-generated; ok 'restore'
same 'restore of directory links is byte for byte' "$original" "$(manifest)"

echo '== a restore removes only the repo skill links that were added since'
new_home skills
old_fixture
ln -s "$R/skills/checkpoint" "$SK/checkpoint"
run skills --replace-generated; ok 'replace'
put "$R/skills/added-later/SKILL.md" '---
name: added-later
description: Added after the replace.
---

Later.'
run skills-normal; ok 'normal run'
linked 'added skill' "$SK/added-later" "$R/skills/added-later"
run skills-restore --restore-generated; ok 'restore'
linked 'a link from before stays' "$SK/checkpoint" "$R/skills/checkpoint"
check 'an added link is removed' absent "$SK/added-later"

echo '== a path the sandbox cannot take, or a relative state dir'
for name in 'br[x]' 'st*r' 'q?m'; do
  new_home "$name"
  before=$(everything)
  run glob; ok "refusal of $name"
  has "$name: says why" 'codex left alone, nothing changed' "$OUT"
  same "$name: nothing is changed" "$before" "$(everything)"
  run glob-links --links-only
  check "$name: --links-only exits non-zero" test "$rc" -ne 0
done
new_home relative
before=$(everything)
MNEMOSYNE_CODEX_STATE=relstate run relative; ok 'refusal of a relative state dir'
has 'relative state: says why' 'not an absolute path' "$OUT"
same 'relative state: nothing is changed' "$before" "$(everything)"

echo '== build failure'
new_home broken
old_fixture
original=$(manifest)
put "$H/.config/mnemosyne/overlays/bad/adapters/codex/config.toml" 'not = = toml'
run broken-old --replace-generated; ok 'failed build beside old links'
same 'failed build leaves the old links' "$original" "$(manifest)"
new_home broken-first
put "$H/.config/mnemosyne/overlays/bad/adapters/codex/config.toml" 'not = = toml'
run broken-first; ok 'failed build, no earlier out'
linked 'failed build, no earlier out' "$CH/AGENTS.md" "$R/adapters/codex/AGENTS.md"
check 'no config' absent "$CH/config.toml"
has 'not fully installed' 'not fully installed' "$OUT"
rm -r "$H/.config/mnemosyne/overlays"
run broken-fixed; ok 'build fixed'
linked 'build fixed' "$CH/AGENTS.md" "$ST/out/AGENTS.md"
cp "$CH/config.toml" "$H/config.before"
put "$H/.config/mnemosyne/overlays/bad/adapters/codex/config.toml" 'not = = toml'
before=$(touched)
run broken-later; ok 'failed build with an earlier out'
same 'the earlier links and config stay' "$before" "$(touched)"
check 'the earlier out stays' test -f "$ST/out/hooks.json"

mkdir -p "$TMP/nopy"
for name in python3 python3.11 python3.12 python3.13 python3.14; do
  printf '#!/bin/sh\ncase "$*" in *"import tomllib"*) exit 1 ;; esac\nexec "%s" "$@"\n' "$PY" >"$TMP/nopy/$name"
  chmod +x "$TMP/nopy/$name"
done
echo '== a second moved file of one path wins over the first'
for name in two later; do
  new_home "moved-$name"
  old_fixture
  rm "$CH/hooks.json" "$CH/rules/default.rules" "$CH/agents/old.toml" "$SK/rex" "$SK/old-only" "$SK/dead"
  put "$CH/hooks.json" '{"v":1}'
  run "$name" --replace-generated; ok 'replace'
  rm "$CH/hooks.json"
  put "$CH/hooks.json" '{"v":2}'
  run "$name-restore" --restore-generated; ok 'restore'
  if [[ "$name" == two ]]; then
    run "$name-again" --replace-generated; ok 'second replace'
  else
    rm "$CH/AGENTS.md"
    run "$name-again"; ok 'plain install'
  fi
  has "$name: names the older file" "your older file stays at $CH/hooks.json.pre-mnemosyne:" "$OUT"
  run "$name-restore2" --restore-generated; ok 'second restore'
  check "$name: the newest hooks come back" test "$(cat "$CH/hooks.json")" = '{"v":2}'
  check "$name: the older file is kept" test "$(cat "$CH/hooks.json.pre-mnemosyne")" = '{"v":1}'
done

# The links, the rendered output and the records of a restore.
kept () { manifest; find "$ST" -type f ! -name activate.lock -exec cksum {} + | LC_ALL=C sort; }
finish_steps () { sed -n 's/^    //p' "$OUT"; }

echo '== a declined restore keeps the hooks and rules, and its steps finish it'
new_home declined
old_fixture
rm "$CH/hooks.json" "$CH/rules/default.rules"
original=$(manifest)
run declined --replace-generated; ok 'replace'
echo '[projects."/a"]' >>"$CH/config.toml"
before=$(kept)
run declined-dry --restore-generated --dry-run; ok 'restore dry run'
has 'dry run: nothing restored' 'codex configuration: nothing restored' "$OUT"
lacks 'dry run: names no restore' 'would restore' "$OUT"
run declined-restore --restore-generated; ok 'restore'
same 'declined: links and records stay' "$before" "$(kept)"
check 'declined: the guards stay' test "$CH/hooks.json" -ef "$ST/out/hooks.json" -a "$CH/rules/mnemosyne.rules" -ef "$ST/out/rules/default.rules"
has 'declined: says why' 'config.toml was edited since the install' "$OUT"
has 'declined: last line' 'codex configuration: nothing restored' <(tail -1 "$OUT")
lacks 'default dirs: no variable in front of the command' 'CODEX_HOME=' "$OUT"
check 'the steps run' env HOME="$H" bash -ec "$(finish_steps)"
check 'the steps run a second time' env HOME="$H" bash -ec "$(finish_steps)"
check 'a second run keeps the copy of the edits' grep -qF '[projects."/a"]' "$CH"/config.toml.edited-*
rm "$CH"/config.toml.edited-*
same 'after the steps all is as before' "$original" "$(manifest)"

echo '== the printed steps carry a CODEX_HOME and a state dir that are not the defaults'
new_home moved-dirs
CH="$H/alt codex" ST="$H/alt state"
mkdir -p "$CH"
old_fixture
export CODEX_HOME="$CH" MNEMOSYNE_CODEX_STATE="$ST"
run dirs-replace --replace-generated; ok 'replace'
echo '[projects."/a"]' >>"$CH/config.toml"
run dirs-declined --restore-generated; ok 'restore'
unset CODEX_HOME MNEMOSYNE_CODEX_STATE
check 'the steps run' env HOME="$H" bash -ec "$(finish_steps)"
linked 'after the steps' "$CH/hooks.json" "$D/out/hooks.json"
check 'the record is gone' absent "$ST/replaced-links.tsv"

echo '== a restore that cannot put config.toml back restores nothing'
for name in nopy nobackup; do
  new_home "stuck-$name"
  old_fixture
  run "$name" --replace-generated; ok 'replace'
  [[ "$name" == nopy ]] || rm "$ST/backups/config-1.toml"
  before=$(kept)
  if [[ "$name" == nopy ]]; then
    PATH="$TMP/nopy:$PATH" run "$name-restore" --restore-generated
  else
    run "$name-restore" --restore-generated
  fi
  ok 'restore'
  same "$name: links and records stay" "$before" "$(kept)"
  has "$name: last line" 'codex configuration: nothing restored' <(tail -1 "$OUT")
done

echo '== a replace that finds its own config keeps the record of the earlier one'
new_home matches
old_fixture
rm "$CH/config.toml" "$CH/hooks.json" "$CH/rules/default.rules"
run matches-first; ok 'blocked install'
rm "$CH/AGENTS.md" "$CH/agents/old.toml" "$SK/old-only" "$SK/dead" "$SK/rex"
run matches-plain; ok 'plain install'
ln -s "$D/out/AGENTS.md" "$CH/agents/old.toml.link"
run matches --replace-generated; ok 'replace'
has 'nothing to rewrite' 'Config already matches' "$OUT"
run matches-restore --restore-generated; ok 'restore'
check 'the config from before the first write comes back' absent "$CH/config.toml"

echo '== no Python, then Python, then none again'
new_home nopython
PATH="$TMP/nopy:$PATH" run nopython; ok 'no Python'
linked 'no Python' "$CH/AGENTS.md" "$R/adapters/codex/AGENTS.md"
linked 'no Python' "$SK/rex" "$R/skills/rex"
check 'no Python: no hooks, config or rules' test ! -e "$CH/hooks.json" -a ! -e "$CH/config.toml" -a ! -e "$CH/rules"
check 'no Python: one warning' test "$(grep -c WARN "$OUT")" = 1
has 'no Python: names what is missing' 'hooks, rules, agents and config.toml are not installed' "$OUT"
PATH="$TMP/nopy:$PATH" run nopython-links --links-only
check 'no Python: --links-only exits non-zero' test "$rc" -ne 0
run python-back; ok 'Python appears'
linked 'Python appears' "$CH/AGENTS.md" "$ST/out/AGENTS.md"
check 'Python appears: config written' test -f "$CH/config.toml"
PATH="$TMP/nopy:$PATH" run python-gone; ok 'Python goes'
linked 'Python goes' "$CH/AGENTS.md" "$R/adapters/codex/AGENTS.md"
linked 'Python goes: the guards stay' "$CH/rules/mnemosyne.rules" "$ST/out/rules/default.rules"

echo '== a clone that does not own the install'
new_home other
put "$H/.config/mnemosyne/root" /srv/owner
before=$(everything)
for args in '' --links-only --replace-generated --restore-generated; do
  # shellcheck disable=SC2086
  run other $args
done
same 'not the owner: nothing is written' "$before" "$(everything)"

echo '== codex loads the merged config'
if ! command -v codex >/dev/null 2>&1; then
  skip 'codex not on PATH'
else
  new_home load
  run load; ok 'install'
  # The fake HOME is below this script's TMPDIR, which the sandbox would leave writable.
  mkdir -p "$TMP/codex-tmp"
  codex_in () { (cd "$R" && HOME="$H" CODEX_HOME="$CH" TMPDIR="$TMP/codex-tmp" codex "$@"); }
  check 'codex features list' codex_in features list
  writes () { codex_in sandbox -- /bin/sh -c ': >"$1"' sh "$1" >/dev/null 2>&1 || true; [[ -e "$1" ]]; }
  if writes "$ST/kb-cache/probe"; then
    pass 'sandbox: the KB cache is writable'
    if writes "$ST/out/probe"; then fail 'sandbox: the rendered config is writable'; else pass 'sandbox: the rendered config is not writable'; fi
  else
    skip 'the sandbox cannot run here'
  fi
fi

echo
echo "passed: $PASS failed: $FAIL skipped: $SKIP"
[[ "$FAIL" == 0 ]]
