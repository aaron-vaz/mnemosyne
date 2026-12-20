#!/usr/bin/env bash
# Mechanical tests for the Claude Code mods (adapters/claude/mods/*): each
# plugin validates, its declared capabilities equal a pinned list exactly, the
# hooks code keeps $. and on( inside register.tsx, the only write is the marks
# file, the only prompt is the fixed Investigate text, the icon constant equals
# docs/assets/mnemosyne.svg, and `claude plugin test`
# passes. The file pins run without claude; the claude steps skip with a named reason when claude is absent or older than 2.1.326.
# validate/test only: nothing here installs or enables a plugin.
set -euo pipefail
unset MNEMOSYNE_HOME
PASS=0; FAIL=0
ok()  { echo "PASS: $1"; PASS=$((PASS+1)); }
bad() { echo "FAIL: $1"; FAIL=$((FAIL+1)); }

MIN_VERSION="2.1.326"
MODS_DIR="${MODS_DIR:-$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/mods}"

finish() {
  echo ""
  echo "Passed: $PASS  Failed: $FAIL"
  [[ $FAIL -eq 0 ]]
  exit $?
}

if ! command -v python3 >/dev/null 2>&1; then
  echo "SKIP: python3 is not installed, so the pins and the validate output cannot be checked"
  exit 0
fi

echo "=== file pins ==="
HOOKS_FILES=$(find "$MODS_DIR" \( -name '*.ts' -o -name '*.tsx' \) ! -name '*.test.ts' ! -name '*.test.tsx' -path '*/hooks/*' 2>/dev/null)
md=$(grep -rnE '<Markdown|import[^;]*\bMarkdown\b' "$MODS_DIR/health" --include='*.ts' --include='*.tsx' 2>/dev/null || true)
[[ -z "$md" ]] && ok "health: no Markdown element" || bad "health: Markdown element used: $md"
proc=$(grep -rnE '\$\.(process|http)\b' "$MODS_DIR" --include='*.ts' --include='*.tsx' 2>/dev/null || true)
[[ -z "$proc" ]] && ok "mods: no \$.process or \$.http" || bad "mods: \$.process or \$.http used: $proc"
# The only file a mod writes is the marks file (register.test.tsx is the real guard; these pins catch the common spellings): every write passes marksPath(...), and no other fs change or prompt call exists.
writes=$(grep -rnE '\$\.fs\.write\(' "$MODS_DIR" --include='*.ts' --include='*.tsx' 2>/dev/null | grep -vE '\.test\.tsx?:' || true)
stray_writes=$(printf '%s\n' "$writes" | grep -vE '^$|\$\.fs\.write\(marksPath\(' || true)
[[ -n "$writes" && -z "$stray_writes" ]] && ok "health: the only \$.fs.write passes marksPath(...)" || bad "health: a \$.fs.write does not pass marksPath(...) (or none found): $stray_writes"
# Spellings that dodge the call pin: spaced call, bracket access, alias, destructuring of fs from $.
dodge=""
if [[ -n "$HOOKS_FILES" ]]; then
  dodge=$(printf '%s\n' "$HOOKS_FILES" | xargs grep -nE '\.fs\.write[[:space:]]+\(|fs\[[[:space:]]*["'"'"']write["'"'"']|=[[:space:]]*\$\.fs\.write|\$\.fs\[|\$\[[[:space:]]*["'"'"']fs["'"'"']|(const|let|var)[[:space:]]*\{[^}]*\bfs\b[^}]*\}[[:space:]]*=[[:space:]]*\$|(const|let|var)[[:space:]]+[A-Za-z_]+[[:space:]]*=[[:space:]]*\$\.fs[[:space:]]*(;|$)|\{[^}]*\bfs\b[^}]*\}[[:space:]]*=[[:space:]]*\$|\bfs[[:space:]]*\}?[[:space:]]*:[[:space:]]*\$' 2>/dev/null || true)
fi
[[ -z "$dodge" ]] && ok "mods: no aliased, spaced, bracketed or destructured fs.write" || bad "mods: an fs.write dodge spelling: $dodge"
other=$(grep -rnE '\$\.(fs\.(remove|rename|copy)|prompt)' "$MODS_DIR" --include='*.ts' --include='*.tsx' 2>/dev/null | grep -vE '\.test\.tsx?:' | grep -vE '\$\.prompt\.submit\(' || true)
[[ -z "$other" ]] && ok "mods: no \$.fs.remove, rename, copy or \$.prompt call besides prompt.submit" || bad "mods: forbidden call: $other"
# The only prompt a mod sends is the fixed Investigate text: exactly one call site, and its text comes from investigateText.
subs=$(grep -rnE '\$\.prompt\.submit' "$MODS_DIR" --include='*.ts' --include='*.tsx' 2>/dev/null | grep -vE '\.test\.tsx?:' || true)
sub_count=$(printf '%s\n' "$subs" | grep -cE '\$\.prompt\.submit\(' || true)
stray_subs=$(printf '%s\n' "$subs" | grep -vE '^$|\$\.prompt\.submit\(\{ text, consent: ' || true)
text_src=$(grep -rnE '(const|let) text = ' "$MODS_DIR/health/hooks/register.tsx" || true)
text_count=$(printf '%s\n' "$text_src" | grep -c . || true)
[[ "$sub_count" == 1 && -z "$stray_subs" && "$text_count" == 1 && "$text_src" == *"= investigateText("* ]] && ok "health: the only \$.prompt.submit sends investigateText(...)" || bad "health: need exactly one \$.prompt.submit whose text is investigateText(...): calls=$sub_count stray=$stray_subs text=$text_src"
# docs/assets/mnemosyne.svg is the source of the icon: the TS constant must equal it byte for byte.
if python3 -I -c '
import re, sys
src = open(sys.argv[1]).read()
m = re.search(r"ICON_SVG =\s*\x27(.*)\x27\n", src)
if not m or m.group(1).replace("\\n", "\n") != open(sys.argv[2]).read():
    sys.exit(1)
' "$MODS_DIR/health/hooks/icon.ts" "$MODS_DIR/../../../docs/assets/mnemosyne.svg"; then
  ok "health: ICON_SVG equals docs/assets/mnemosyne.svg"
else
  bad "health: ICON_SVG differs from docs/assets/mnemosyne.svg"
fi
# REASON_FIX in the pane must equal the FIX table in kb/health/html.py, entry for entry.
if diffs=$(python3 -I -c '
import ast, re, sys
tree = ast.parse(open(sys.argv[1]).read())
fix = {}
for node in tree.body:
    if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "FIX" for t in node.targets):
        fix = ast.literal_eval(node.value)
src = open(sys.argv[2]).read()
block = re.search(r"export const REASON_FIX[^=]*=\s*\{(.*?)\n\}", src, re.S)
ts = dict(re.findall(r"^\s*\x27([a-z0-9-]+)\x27:\s*\x27([^\x27]*)\x27,?\s*$", block.group(1) if block else "", re.M))
errors = []
if not fix or not ts:
    errors.append("a table is empty (python %d, ts %d)" % (len(fix), len(ts)))
for k in sorted(set(fix) | set(ts)):
    if fix.get(k) != ts.get(k):
        errors.append("%s: html.py %r, health.tsx %r" % (k, fix.get(k), ts.get(k)))
print("\n".join(errors))
sys.exit(1 if errors else 0)
' "$MODS_DIR/../../../kb/health/html.py" "$MODS_DIR/health/hooks/tabs/health.tsx" 2>&1); then
  ok "health: REASON_FIX equals kb/health/html.py FIX"
else
  bad "health: REASON_FIX differs from kb/health/html.py FIX: $diffs"
fi

# REASON_FIX must name exactly the reason codes health.REASON_TEXT can emit: a code without a fix shows the default command.
if diffs=$(python3 -I -c '
import ast, re, sys
tree = ast.parse(open(sys.argv[1]).read())
codes = set()
for node in tree.body:
    if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "REASON_TEXT" for t in node.targets):
        codes = set(ast.literal_eval(node.value))
src = open(sys.argv[2]).read()
block = re.search(r"export const REASON_FIX[^=]*=\s*\{(.*?)\n\}", src, re.S)
ts = set(re.findall(r"^\s*\x27([a-z0-9-]+)\x27:", block.group(1) if block else "", re.M))
errors = []
if not codes or not ts:
    errors.append("a table is empty (python %d, ts %d)" % (len(codes), len(ts)))
for k in sorted(codes - ts):
    errors.append("%s: in health.REASON_TEXT, not in REASON_FIX" % k)
for k in sorted(ts - codes):
    errors.append("%s: in REASON_FIX, not in health.REASON_TEXT" % k)
print("\n".join(errors))
sys.exit(1 if errors else 0)
' "$MODS_DIR/../../../kb/health/health.py" "$MODS_DIR/health/hooks/tabs/health.tsx" 2>&1); then
  ok "health: REASON_FIX keys equal health.REASON_TEXT keys"
else
  bad "health: REASON_FIX keys differ from health.REASON_TEXT: $diffs"
fi

# The pane's enums and caps in data.ts must match what kb/learn/review_queue.py exports.
if diffs=$(python3 -I -c '
import os, re, sys
root = sys.argv[1]
sys.path[:0] = [os.path.join(root, "kb", "learn"), os.path.join(root, "kb")]
import review_queue as q
src = open(sys.argv[2]).read()
def array(name):
    m = re.search(r"export const %s = \[([^\]]*)\]" % name, src)
    return tuple(re.findall(r"\x27([^\x27]*)\x27", m.group(1))) if m else None
m = re.search(r"QUEUE_LIMITS = \{([^}]*)\}", src)
caps = {k: int(v) for k, v in re.findall(r"(\w+):\s*(\d+)", m.group(1))} if m else {}
want = {"SOURCES": ("session", "monitor"), "VERDICTS": ("keep", "revise", "unjudged"), "STORES": ("public", "private"),
        "KINDS": ("new", "update", "shorten", "retag", "rewrite", "merge", "prune", "gap")}
errors = []
for name, expected in want.items():
    if array(name) != expected:
        errors.append("%s: expected %r, data.ts %r" % (name, expected, array(name)))
flags = array("FLAGS")
if flags is None or set(flags) != {"leak", "judge_leak", "dup_suspect", "needs_terminal", "entry_changed", "new_tag", "mark_stale"}:
    errors.append("FLAGS: data.ts %r" % (flags,))
exact = {"items": q.MAX_ITEMS, "diffLines": q.MAX_DIFF_LINES, "quotes": q.MAX_QUOTES, "quote": q.MAX_QUOTE, "fields": q.MAX_FIELDS}
atleast = {"diffLine": q.MAX_DIFF_LINE, "numbers": q.MAX_NUMBERS, "title": q.MAX_TITLE, "note": q.MAX_NOTE,
           "reasonText": q.MAX_REASON_TEXT, "fieldText": q.MAX_FIELD_TEXT}
for k, v in exact.items():
    if caps.get(k) != v:
        errors.append("QUEUE_LIMITS.%s: review_queue %r, data.ts %r" % (k, v, caps.get(k)))
for k, v in atleast.items():
    if caps.get(k) is None or caps[k] < v:
        errors.append("QUEUE_LIMITS.%s: data.ts %r below review_queue %r" % (k, caps.get(k), v))
print("\n".join(errors))
sys.exit(1 if errors else 0)
' "$MODS_DIR/../../.." "$MODS_DIR/health/hooks/data.ts" 2>&1); then
  ok "health: data.ts enums and caps match kb/learn/review_queue.py"
else
  bad "health: data.ts differs from kb/learn/review_queue.py: $diffs"
fi

if ! command -v claude >/dev/null 2>&1; then
  echo "SKIP: claude is not installed, so plugin validate and test cannot run"
  finish
fi
VERSION=$(claude --version 2>/dev/null | grep -Eo '[0-9]+\.[0-9]+\.[0-9]+' | head -1 || true)
if [[ -z "$VERSION" ]]; then
  echo "SKIP: could not read the claude version"
  finish
fi
OLDEST=$(printf '%s\n%s\n' "$MIN_VERSION" "$VERSION" | sort -t. -k1,1n -k2,2n -k3,3n | head -1)
if [[ "$OLDEST" != "$MIN_VERSION" ]]; then
  echo "SKIP: claude $VERSION is older than $MIN_VERSION, which plugin validate and test need"
  finish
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
WANT_health='{"events":["command.run","session.start","ui.render"],"calls":["clock.every","clock.now","command.register","env.get","fs.read","fs.stat","fs.write","prompt.submit","state.get","state.set","ui.copy","ui.open","ui.resolve"],"env_reads":["HOME","KB_EVENTS_LOG","XDG_STATE_HOME"],"env_writes":[],"state_reads":["mnemosyne-health/doneAt","mnemosyne-health/insights","mnemosyne-health/markError","mnemosyne-health/marks","mnemosyne-health/queue","mnemosyne-health/queueFilter","mnemosyne-health/queueSel","mnemosyne-health/reportPath","mnemosyne-health/showNever","mnemosyne-health/snapshot","mnemosyne-health/tab"],"state_writes":["mnemosyne-health/doneAt","mnemosyne-health/insights","mnemosyne-health/markError","mnemosyne-health/marks","mnemosyne-health/queue","mnemosyne-health/queueFilter","mnemosyne-health/queueSel","mnemosyne-health/reportPath","mnemosyne-health/showNever","mnemosyne-health/snapshot","mnemosyne-health/tab"],"hosts_named":[],"hosts_unread":[],"reg_command":["mnemosyne"],"reg_tool":[],"reg_agent":[],"reg_unread":[]}'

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

echo ""
echo "Passed: $PASS  Failed: $FAIL"
[[ $FAIL -eq 0 ]]
