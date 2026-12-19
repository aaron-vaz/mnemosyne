#!/usr/bin/env bash
# Mechanical tests for the Claude Code mods (adapters/claude/mods/*): each
# plugin validates, its declared capabilities equal a pinned list exactly, the
# hooks code keeps $. and on( inside register.tsx, and `claude plugin test`
# passes. Skips with a named reason when claude is absent or older than 2.1.326.
# validate/test only: nothing here installs or enables a plugin.
set -euo pipefail
unset MNEMOSYNE_HOME
PASS=0; FAIL=0
ok()  { echo "PASS: $1"; PASS=$((PASS+1)); }
bad() { echo "FAIL: $1"; FAIL=$((FAIL+1)); }

MIN_VERSION="2.1.326"
MODS_DIR="${MODS_DIR:-$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/mods}"

if ! command -v claude >/dev/null 2>&1; then
  echo "SKIP: claude is not installed, so plugin validate and test cannot run"
  exit 0
fi
if ! command -v python3 >/dev/null 2>&1; then
  echo "SKIP: python3 is not installed, so the validate output cannot be parsed"
  exit 0
fi
VERSION=$(claude --version 2>/dev/null | grep -Eo '[0-9]+\.[0-9]+\.[0-9]+' | head -1 || true)
if [[ -z "$VERSION" ]]; then
  echo "SKIP: could not read the claude version"
  exit 0
fi
OLDEST=$(printf '%s\n%s\n' "$MIN_VERSION" "$VERSION" | sort -t. -k1,1n -k2,2n -k3,3n | head -1)
if [[ "$OLDEST" != "$MIN_VERSION" ]]; then
  echo "SKIP: claude $VERSION is older than $MIN_VERSION, which plugin validate and test need"
  exit 0
fi

TMPROOT=$(mktemp -d)
cleanup() { rm -rf "$TMPROOT"; }
trap cleanup EXIT

# Compares the module's uses with the expected capabilities, sorted. Prints
# one line per difference and exits 1 on any.
CHECK_PY='
import json, sys
doc = json.load(open(sys.argv[1]))
want = json.loads(sys.argv[2])
errors = []
if doc.get("success") is not True:
    errors.append("success is not true")
mods = [m for c in doc.get("contents", []) for m in c.get("modules", [])]
if len(mods) != 1:
    errors.append("expected exactly 1 module, got %d" % len(mods))
else:
    u = mods[0]["uses"]
    got = {
        "events": u["events"], "calls": u["calls"],
        "env_reads": u["env"]["reads"], "env_writes": u["env"]["writes"],
        "state_reads": ["%s/%s" % (r["plugin"], r["key"]) for r in u["state"]["reads"]],
        "state_writes": ["%s/%s" % (r["plugin"], r["key"]) for r in u["state"]["writes"]],
        "hosts_named": u["hosts"]["named"], "hosts_unread": u["hosts"]["unread"],
        "reg_command": u["registers"]["command"], "reg_tool": u["registers"]["tool"],
        "reg_agent": u["registers"]["agent"], "reg_unread": u["registers"]["unread"],
    }
    for k, v in got.items():
        if sorted(v) != sorted(want[k]):
            errors.append("%s: got %s, want %s" % (k, sorted(v), sorted(want[k])))
prov = doc.get("provides", {})
paths = [m.get("path") for m in prov.get("modules", [])]
if paths != ["hooks/register.tsx"]:
    errors.append("provides.modules: got %s" % paths)
for k, v in prov.items():
    if k != "modules" and v:
        errors.append("provides.%s is not empty: %s" % (k, v))
if doc.get("hosts", {}).get("named") or doc.get("hosts", {}).get("unread"):
    errors.append("top-level hosts are not empty")
for e in errors:
    print(e)
sys.exit(1 if errors else 0)
'

WANT_agents='{"events":["ui.render"],"calls":["clock.now"],"env_reads":[],"env_writes":[],"state_reads":[],"state_writes":[],"hosts_named":[],"hosts_unread":[],"reg_command":[],"reg_tool":[],"reg_agent":[],"reg_unread":[]}'
WANT_health='{"events":["command.run","session.start","ui.render"],"calls":["clock.every","clock.now","command.register","env.get","fs.read","fs.stat","state.get","state.set","ui.open","ui.resolve"],"env_reads":["HOME","KB_EVENTS_LOG","XDG_STATE_HOME"],"env_writes":[],"state_reads":["mnemosyne-health/insights","mnemosyne-health/showNever","mnemosyne-health/snapshot","mnemosyne-health/tab"],"state_writes":["mnemosyne-health/insights","mnemosyne-health/showNever","mnemosyne-health/snapshot","mnemosyne-health/tab"],"hosts_named":[],"hosts_unread":[],"reg_command":["mnemosyne"],"reg_tool":[],"reg_agent":[],"reg_unread":[]}'

for plugin in agents health; do
  dir="$MODS_DIR/$plugin"
  echo "=== $plugin ==="
  if [[ ! -d "$dir" ]]; then bad "$plugin: $dir is missing"; continue; fi

  out="$TMPROOT/$plugin.json"
  if claude plugin validate "$dir" --json >"$out" 2>"$TMPROOT/$plugin.err"; then
    ok "$plugin: claude plugin validate succeeds"
  else
    bad "$plugin: claude plugin validate failed: $(head -3 "$TMPROOT/$plugin.err")"
    continue
  fi

  want_var="WANT_$plugin"
  if diffs=$(python3 -c "$CHECK_PY" "$out" "${!want_var}" 2>&1); then
    ok "$plugin: validate uses equal the pinned capabilities"
  else
    bad "$plugin: capabilities differ: $diffs"
  fi

  # $. calls and on( registrations stay in register.tsx so the validator sees them all.
  stray=$(find "$dir/hooks" \( -name '*.ts' -o -name '*.tsx' \) ! -name 'register.tsx' ! -name '*.test.ts' ! -name '*.test.tsx' \
    -exec grep -nE '\$\.|(^|[^[:alnum:]_.])on\(' {} + 2>/dev/null | grep -vE '^[^:]+:[0-9]+:[[:space:]]*(//|\*|/\*)' || true)
  [[ -z "$stray" ]] && ok "$plugin: no \$. or on( outside register.tsx" || bad "$plugin: \$. or on( outside register.tsx: $stray"

  # The validate report lists bare event names, so pin the ui.render component filters from the source.
  want_comp_agents="AgentRow"
  want_comp_health="AbovePrompt Pane"
  want_comp_var="want_comp_$plugin"
  got_comp=$(grep -oE "component: '[A-Za-z]+'" "$dir/hooks/register.tsx" | sed "s/component: '//; s/'//" | sort | tr '\n' ' ' | sed 's/ $//')
  [[ "$got_comp" == "${!want_comp_var}" ]] && ok "$plugin: ui.render component filters are $got_comp" || bad "$plugin: ui.render components: got '$got_comp', want '${!want_comp_var}'"
  if [[ "$plugin" == health ]]; then
    grep -qE "^const PANE = 'mnemosyne-health'$" "$dir/hooks/register.tsx" \
      && grep -qE "component: 'Pane', requestId: PANE\b" "$dir/hooks/register.tsx" \
      && ok "health: Pane filter has requestId mnemosyne-health" || bad "health: Pane requestId is not pinned to mnemosyne-health"
  fi

  if claude plugin test "$dir" >"$TMPROOT/$plugin.test.out" 2>&1; then
    ok "$plugin: claude plugin test passes"
  else
    bad "$plugin: claude plugin test failed: $(tail -5 "$TMPROOT/$plugin.test.out")"
  fi
done

echo "=== all mods ==="
md=$(grep -rnE '<Markdown|import[^;]*\bMarkdown\b' "$MODS_DIR/health" --include='*.ts' --include='*.tsx' 2>/dev/null || true)
[[ -z "$md" ]] && ok "health: no Markdown element" || bad "health: Markdown element used: $md"
proc=$(grep -rnE '\$\.(process|http)\b' "$MODS_DIR" --include='*.ts' --include='*.tsx' 2>/dev/null || true)
[[ -z "$proc" ]] && ok "mods: no \$.process or \$.http" || bad "mods: \$.process or \$.http used: $proc"

echo ""
echo "Passed: $PASS  Failed: $FAIL"
[[ $FAIL -eq 0 ]]
