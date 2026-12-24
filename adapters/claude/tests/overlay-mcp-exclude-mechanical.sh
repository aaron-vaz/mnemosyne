#!/usr/bin/env bash
# Mechanical tests for "mcp/<server>" lines in an overlay's adapters/claude/exclude. Runs a temp copy of the
# installer in a fake home; the real home and claude are never touched.
set -uo pipefail
PASS=0; FAIL=0
ok()  { echo "PASS: $1"; PASS=$((PASS+1)); }
bad() { echo "FAIL: $1"; FAIL=$((FAIL+1)); }
check() { local name="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$name"; else bad "$name"; fi; }

SELF_DIR="$(cd -P "$(dirname "$0")" && pwd)"
REPO="$(cd -P "$SELF_DIR/../../.." && pwd)"
TMPROOT="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$TMPROOT"' EXIT

unset CLAUDE_CONFIG_DIR XDG_CONFIG_HOME XDG_STATE_HOME MNEMOSYNE_HOME MNEMOSYNE_OWNER_ROOT MNEMOSYNE_DRY_RUN MNEMOSYNE_ADOPT
export MNEMOSYNE_CLAUDE_BIN="$TMPROOT/no-claude"

COPY="$TMPROOT/clone"
mkdir -p "$COPY/adapters" "$COPY/kb"
mkdir "$COPY/adapters/claude"
# Only what the settings and mcp.json paths read: the other directories would be linked item by item on every run.
for f in install.sh gen-config.py overlay-lib.sh link-items.sh settings.json CLAUDE.md; do
  cp "$REPO/adapters/claude/$f" "$COPY/adapters/claude/$f"
done
cp "$REPO/kb/clone.sh" "$COPY/kb/clone.sh"
cat > "$COPY/adapters/claude/mcp.json" <<'EOF'
{"mcpServers": {"alpha": {"command": "alpha"}, "beta": {"command": "beta"}}}
EOF
cp "$COPY/adapters/claude/mcp.json" "$TMPROOT/base.json"
BASE="$COPY/adapters/claude/mcp.json"

H=""; OV=""; A=""; B=""
new_home() { # name
  H="$TMPROOT/$1"
  OV="$H/.config/mnemosyne/overlays/extra"
  mkdir -p "$H/.claude" "$OV/adapters/claude"
  A="$H/.claude/mcp.json"
  B="$H/.mcp.json"
}
install() { HOME="$H" bash "$COPY/adapters/claude/install.sh" "$@" > "$TMPROOT/out" 2>&1; }
exclude() { printf '%s\n' "$@" > "$OV/adapters/claude/exclude"; }
overlay_mcp() { echo '{"mcpServers": {"gamma": {"command": "gamma"}}}' > "$OV/adapters/claude/mcp.json"; }
servers() { python3 -c 'import json,sys; print(",".join(sorted(json.load(open(sys.argv[1]))["mcpServers"])))' "$1" 2>/dev/null; }
both_serve() { # label, expected servers
  local f
  for f in "$A" "$B"; do
    if [[ -f "$f" && ! -L "$f" && "$(servers "$f")" == "$2" ]]; then ok "$1: ${f#"$H"/} is generated with $2"
    else bad "$1: ${f#"$H"/} has '$(servers "$f")', want generated with $2"; fi
  done
}
both_linked() { # label
  local f
  for f in "$A" "$B"; do
    if [[ -L "$f" && "$(readlink "$f")" == "$BASE" ]]; then ok "$1: ${f#"$H"/} links to the base"
    else bad "$1: ${f#"$H"/} is not the link to the base"; fi
  done
}
snapshot() { (cd "$H" && find . -print | sort && find . -type l -exec sh -c 'for l; do echo "$l $(readlink "$l")"; done' _ {} + | sort && find . -type f -exec cksum {} + | sort); }
said() { grep -q -- "$1" "$TMPROOT/out"; }

echo '== exclude with no overlay mcp.json, from a linked state'
new_home plain
install
both_linked 'before'
exclude 'mcp/beta  # not on this machine'
before="$(snapshot)"
install --dry-run
check 'dry run from links: home unchanged' test "$before" = "$(snapshot)"
check 'dry run from links: says it would write' said "would write $B "
check 'dry run from links: no would link for mcp files' bash -c '! grep -q "would link .*mcp\.json" "$1"' _ "$TMPROOT/out"
install
both_serve 'exclude' alpha
check 'the base is not written through the old links' cmp -s "$BASE" "$TMPROOT/base.json"
check 'settings.json stays a link' test -L "$H/.claude/settings.json"
check 'a valid entry is not reported unknown' bash -c '! grep -Eq "unknown exclude entry|no such server" "$1"' _ "$TMPROOT/out"
before="$(snapshot)"
install
check 'second run changes nothing' test "$before" = "$(snapshot)"
check 'second run sees no drift' bash -c '! grep -q "was edited" "$1"' _ "$TMPROOT/out"
rm "$OV/adapters/claude/exclude"
install
both_linked 'exclude removed'

echo '== dry run in a fresh home'
new_home fresh
exclude mcp/beta
before="$(snapshot)"
install --dry-run
check 'dry run fresh: home unchanged' test "$before" = "$(snapshot)"
check 'dry run fresh: says it would write' said "would write $B "
check 'dry run fresh: no would link for mcp files' bash -c '! grep -q "would link .*mcp\.json" "$1"' _ "$TMPROOT/out"

echo '== a server an overlay adds'
new_home added
overlay_mcp
exclude mcp/gamma mcp/alpha
install
both_serve 'overlay server excluded' beta
rm "$OV/adapters/claude/exclude"
install
both_serve 'exclude removed, overlay mcp.json stays' alpha,beta,gamma

echo '== unknown name'
new_home unknown
exclude mcp/nope
install; rc=$?
check 'unknown name: install succeeds' test "$rc" -eq 0
check 'unknown name: warns' said 'mcp/nope: no such server'
both_serve 'unknown name' alpha,beta
exclude 'mcp/'
install
check 'empty name is reported unknown' said 'unknown exclude entry: mcp/'

echo '== a foreign ~/.mcp.json link'
new_home foreign
echo '{"mine": true}' > "$TMPROOT/mine.json"
ln -s "$TMPROOT/mine.json" "$H/.mcp.json"
exclude mcp/beta
install
check 'foreign link stays' test "$(readlink "$B")" = "$TMPROOT/mine.json"
check 'foreign target is untouched' test "$(cat "$TMPROOT/mine.json")" = '{"mine": true}'
check 'foreign link warns' said 'not ours; not generated'

echo '== an unreadable overlay config does not bring the server back'
new_home broken
exclude mcp/beta
echo 'not json' > "$OV/adapters/claude/mcp.json"
install
check 'generation failed: no link to the base' test ! -e "$A" -a ! -e "$B"

echo
echo "$PASS passed, $FAIL failed"
[[ "$FAIL" -eq 0 ]]
