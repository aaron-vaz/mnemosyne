#!/usr/bin/env bash
# test-audit-kb.sh — smoke tests for audit-kb.sh.
# Copies the script into a temp KB with fixture entries/ and private/, so the real
# KB and its audit log are never touched.
# Usage: bash test-audit-kb.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# The script reads this from the environment; a shell that exports it would point
# the test at the real private store.
unset KB_PRIVATE_DIR PLAN_MAX_BYTES
# false exits non-zero, so the audit skips its Python context-budget step.
export KB_HOOK_PYTHON=false

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# write_entry PATH TYPE [extra frontmatter line]; PATH is relative to the KB
write_entry() {
  local path="$KB/$1" slug
  slug=$(basename "$1" .md)
  mkdir -p "$(dirname "$path")"
  {
    printf -- '---\nname: %s\ndescription: desc of %s\ntype: %s\nstatus: active\ntags: [demo]\n' "$slug" "$slug" "$2"
    [[ -z "${3:-}" ]] || echo "$3"
    printf -- '---\n\nbody\n'
  } > "$path"
}

# A clean KB: one entry per store folder kind, plus files that are not entries.
new_kb() {
  KB="$WORK/$1"
  mkdir -p "$KB/entries" "$KB/private/sources"
  cp "$SCRIPT_DIR/audit-kb.sh" "$KB/audit-kb.sh"
  write_entry entries/rules/a.md feedback
  write_entry private/projects/demo/b.md project
  echo "# Store guide" > "$KB/private/AGENTS.md"
  echo "# Source material" > "$KB/private/sources/c.md"
}

# Sets OUT and RC
audit() {
  RC=0
  OUT=$(bash "$KB/audit-kb.sh" "$@" 2>&1) || RC=$?
}

FAILURES=0
TESTS=0

# check NAME CONDITION...; every CONDITION is a [[ ]] expression over OUT and RC
check() {
  local name="$1" condition
  shift
  TESTS=$((TESTS + 1))
  for condition in "$@"; do
    if ! eval "[[ $condition ]]"; then
      FAILURES=$((FAILURES + 1))
      echo "FAIL $name"
      echo "     not true: $condition | rc=$RC | got: $OUT"
      return 0
    fi
  done
  echo "ok   $name"
}

new_kb clean
audit
check "audit: clean layout exits 0" \
  '$RC -eq 0' \
  '$OUT != *"MISSING METADATA"*' \
  '$OUT == *"Duplicate slugs (FAILS audit): 0"*' \
  '$OUT == *"Unfiled entries (warning only): 0"*' \
  '$OUT == *"Misfiled entries (warning only): 0"*'

new_kb duplicate
write_entry private/archive/rules/a.md feedback
write_entry private/archive/projects/demo/b.md project
# kb/archive is outside both stores.
write_entry archive/private/a.md project
audit
check "audit: duplicate slug fails" \
  '$RC -eq 1' \
  '$OUT == *"DUPLICATE SLUG: a (entries/rules/a.md, private/archive/rules/a.md)"*' \
  '$OUT == *"DUPLICATE SLUG: b (private/projects/demo/b.md, private/archive/projects/demo/b.md)"*' \
  '$OUT == *"Duplicate slugs (FAILS audit): 2"*'

new_kb unfiled
write_entry private/d.md feedback
audit
check "audit: unfiled warns" \
  '$RC -eq 0' \
  '$OUT == *"UNFILED: d.md [private]"*' \
  '$OUT == *"Unfiled entries (warning only): 1"*' \
  '$OUT != *"MISFILED:"*'

new_kb misfiled
write_entry private/projects/demo/e.md feedback
write_entry entries/rules/f.md project
audit
check "audit: misfiled warns" \
  '$RC -eq 0' \
  '$OUT == *"MISFILED: projects/demo/e.md [private]"*' \
  '$OUT == *"MISFILED: rules/f.md"*' \
  '$OUT == *"Misfiled entries (warning only): 2"*'

new_kb stale
write_entry private/projects/demo/g.md project "expires: 2000-01-01"
audit --apply
check "audit: --apply marks stale in a subfolder" \
  '$RC -eq 0' \
  '-f "$KB/private/projects/demo/g.md"' \
  '"$(grep "^status:" "$KB/private/projects/demo/g.md")" == "status: stale"'

check "audit: --apply leaves no backup file" \
  '-z "$(find "$KB" -name "*.bak")"' \
  '"$(grep -c "^status: stale" "$KB/private/projects/demo/g.md")" == "1"'

# GNU sed variant: a PATH dir whose sed is gsed. Skipped when gsed is absent.
GSED=$(command -v gsed || true)
if [[ -z "$GSED" ]]; then
  echo "skip --apply with GNU sed: gsed not found"
else
  mkdir -p "$WORK/gnubin"
  ln -sf "$GSED" "$WORK/gnubin/sed"
  new_kb stale-gnu
  write_entry private/projects/demo/g.md project "expires: 2000-01-01"
  RC=0
  OUT=$(PATH="$WORK/gnubin:$PATH" bash "$KB/audit-kb.sh" --apply 2>&1) || RC=$?
  check "audit: --apply works with GNU sed" \
    '$RC -eq 0' \
    '"$(grep "^status:" "$KB/private/projects/demo/g.md")" == "status: stale"' \
    '-z "$(find "$KB" -name "*.bak")"'
fi

# plan_body PATH LINE...; appends lines to a type: plan entry
plan_body() {
  local path="$1"
  shift
  write_entry "$path" plan
  printf '%s\n' "$@" >> "$KB/$path"
}

pad=$(printf '%2000s' '' | tr ' ' x)

new_kb plan-size
plan_body entries/projects/demo/big-pub.md "## Resume point" "" "phase: done" "## Log" "$pad"
plan_body private/projects/demo/big-priv.md "## Resume point" "" "phase: done" "## Log" "$pad"
plan_body private/projects/demo/small.md "## Resume point" "" "phase: done"
write_entry private/projects/demo/big-note.md project
echo "$pad" >> "$KB/private/projects/demo/big-note.md"
RC=0
OUT=$(PLAN_MAX_BYTES=1000 bash "$KB/audit-kb.sh" 2>&1) || RC=$?
check "audit: oversized plans warn in both stores" \
  '$RC -eq 0' \
  '$OUT == *"OVERSIZED plan: projects/demo/big-pub.md"* ' \
  '$OUT == *"OVERSIZED plan: projects/demo/big-priv.md [private]"*' \
  '$OUT != *"OVERSIZED plan: projects/demo/small.md"*' \
  '$OUT != *"OVERSIZED plan: projects/demo/big-note.md"*' \
  '$OUT == *"Oversized plan entries (> 1000 bytes, warning only): 2"*'

audit
check "audit: default plan limit is 40960 bytes" \
  '$OUT == *"Oversized plan entries (> 40960 bytes, warning only): 0"*'

new_kb plan-resume
plan_body private/projects/demo/none.md "## Context"
plan_body private/projects/demo/fenced.md '```' "## Resume point" '```'
plan_body private/projects/demo/bad.md "## Resume point (today)" "" "phase: coding"
plan_body private/projects/demo/words.md "## Resume point" "" "phase: pr (waiting)"
plan_body private/projects/demo/nophase.md "## Resume point" "" "next: x" "## Log" "phase: coding"
plan_body private/projects/demo/empty.md "## Resume point" "" "phase:"
plan_body private/projects/demo/valid.md "## Resume point" "" "phase:implementation"
audit
check "audit: plan without a resume block warns" \
  '$RC -eq 0' \
  '$OUT == *"NO RESUME BLOCK: projects/demo/none.md [private]"*' \
  '$OUT == *"NO RESUME BLOCK: projects/demo/fenced.md [private]"*' \
  '$OUT == *"Plan entries with no ## Resume point (warning only): 2"*'
check "audit: only a phase outside the writer's list warns" \
  '$RC -eq 0' \
  '$OUT == *"UNPARSEABLE PHASE: projects/demo/bad.md [private]"*' \
  '$OUT == *"UNPARSEABLE PHASE: projects/demo/words.md [private]"*' \
  '$OUT != *"PHASE: projects/demo/nophase.md"*' \
  '$OUT != *"PHASE: projects/demo/empty.md"*' \
  '$OUT != *"PHASE: projects/demo/valid.md"*' \
  '$OUT == *"Resume blocks with an unparseable phase (warning only): 2"*'

OUT="$(grep '^VALID_PHASES=' "$SCRIPT_DIR/audit-kb.sh" || true)"
RC=0
check "audit: phase list matches write-resume-block.sh" \
  '-n $OUT' \
  '$OUT == "$(grep "^VALID_PHASES=" "$SCRIPT_DIR/write-resume-block.sh")"'

# tagged PATH TYPE TAGS [status]
tagged() {
  write_entry "$1" "$2"
  sed "s/^tags: .*/tags: [$3]/;s/^status: .*/status: ${4:-active}/" "$KB/$1" > "$KB/$1.tmp"
  mv "$KB/$1.tmp" "$KB/$1"
}

# separator_entry DESC: a feedback entry whose name holds the field separator
separator_entry() {
  mkdir -p "$KB/private/rules"
  crafted="$KB/private/rules/sep.md"
  printf -- '---\nname: x\037project\ndescription: %s\ntype: feedback\nstatus: active\nexpires: 2000-01-01\ntags: [demo]\n---\n' "$1" > "$crafted"
  cp "$crafted" "$WORK/sep.orig"
}

new_kb separator-mark
separator_entry 1
audit --apply
check "audit: a separator byte cannot get the wrong file marked" \
  '"$(cmp "$crafted" "$WORK/sep.orig" 2>&1)" == ""' \
  '$RC -eq 0' \
  '$OUT != *"STALE:"*'

new_kb separator-exec
marker="$WORK/ran"
separator_entry "stale_count[\$(touch $marker)]"
audit --apply
check "audit: a separator byte cannot run a command" \
  '! -e "$marker"' \
  '$RC -eq 0'
rm -f "$marker"

new_kb non-utf8
write_entry private/projects/demo/g.md project "expires: 2000-01-01"
printf 'caf\351 \377\n' >> "$KB/private/projects/demo/g.md"
RC=0
OUT=$(LC_ALL=en_US.UTF-8 bash "$KB/audit-kb.sh" --apply 2>&1) || RC=$?
check "audit: --apply on a non-UTF-8 entry leaves no stray file" \
  '$RC -eq 0' \
  '"$(LC_ALL=C grep "^status:" "$KB/private/projects/demo/g.md")" == "status: stale"' \
  '"$(ls -A "$KB/private/projects/demo" | tr "\n" " ")" == "b.md g.md "'

# e with an acute accent: 1 character, 2 bytes.
accented() { printf "%$1s" '' | sed "s/ /$(printf '\303\251')/g"; }

new_kb long-desc
for n in 300 301; do
  write_entry "private/rules/d$n.md" feedback
  sed "s/^description: .*/description: $(accented "$n")/" "$KB/private/rules/d$n.md" > "$WORK/tmp"
  mv "$WORK/tmp" "$KB/private/rules/d$n.md"
done
audit
check "audit: long description counts characters" \
  '$RC -eq 0' \
  '$OUT == *"LONG DESCRIPTION: rules/d301.md [private]"*"301 chars (max 300)"*' \
  '$OUT != *"d300.md"*' \
  '$OUT == *"Long descriptions (> 300 chars, warning only): 1"*'

new_kb nested
mkdir -p "$KB/private/rules"
printf -- '---\nname: n\ndescription: desc\nmetadata:\n  type: feedback\n---\n' > "$KB/private/rules/n.md"
audit
check "audit: nested schema is reported" \
  '$RC -eq 1' \
  '$OUT == *"NESTED SCHEMA: rules/n.md [private]"*"found '\''feedback'\''"*' \
  '$OUT == *"invisible to --type):  1"*'

new_kb untagged
tagged private/rules/u.md feedback ''
audit
check "audit: untagged evergreen entry warns" \
  '$RC -eq 0' \
  '$OUT == *"UNTAGGED feedback: rules/u.md [private]"*' \
  '$OUT == *"trigger lookups): 1"*'

new_kb critical
write_entry private/rules/yes.md feedback "critical: yes"
write_entry private/rules/ok.md feedback 'critical: "true"'
audit
check "audit: invalid critical warns" \
  '$RC -eq 0' \
  '$OUT == *"INVALID CRITICAL: rules/yes.md [private]"*' \
  '$OUT != *"rules/ok.md"*' \
  '$OUT == *"(not true/false, warning only): 1"*'

days_ago() { date -v-"$1"d +%Y-%m-%d 2>/dev/null || date -d "$1 days ago" +%Y-%m-%d; }

new_kb prune
for n in 89 90 91; do
  tagged "private/projects/demo/p$n.md" project demo stale
  sed "s/^tags: .*/&\\
expires: $(days_ago "$n")/" "$KB/private/projects/demo/p$n.md" > "$WORK/tmp"
  mv "$WORK/tmp" "$KB/private/projects/demo/p$n.md"
done
audit
check "audit: prune only more than 90 days after expiry" \
  '$RC -eq 0' \
  '$OUT == *"PRUNE CANDIDATE: projects/demo/p91.md [private]"*' \
  '$OUT != *"p89.md"*' \
  '$OUT != *"p90.md"*' \
  '$OUT == *"Prune candidates:     1"*'

new_kb newline-name
plan_body "private/projects/demo/two"$'\n'"lines.md" "## Resume point" "" "phase: done"
plan_body private/projects/demo/z-big.md "## Resume point" "" "phase: done" "$pad"
RC=0
OUT=$(PLAN_MAX_BYTES=1000 bash "$KB/audit-kb.sh" 2>&1) || RC=$?
check "audit: a newline in a file name keeps plan sizes aligned" \
  '$OUT == *"OVERSIZED plan: projects/demo/z-big.md [private]"*' \
  '$OUT == *"(> 1000 bytes, warning only): 1"*'

new_kb dupes
tagged entries/rules/one.md feedback 'x, y'
tagged private/rules/two.md preference '"y", "x", z'
tagged private/rules/three.md user 'x, q, q'
tagged private/rules/old.md reference 'x, y' stale
tagged private/archive/rules/gone.md feedback 'x, y'
tagged private/projects/demo/proj.md project 'x, y'
# Missing metadata fails a plain audit, not this mode.
echo "body" > "$KB/private/rules/bare.md"
audit --feedback-dupes --apply
check "dupes: two shared tags pair across stores" \
  '$RC -eq 0' \
  '$OUT == *"rules/one.md"* ' \
  '$OUT == *"rules/two.md [private]"*' \
  '$OUT != *"three.md"*' \
  '$OUT != *"old.md"*' \
  '$OUT != *"gone.md"*' \
  '$OUT != *"proj.md"*' \
  '$OUT == *"entries scanned: 4"*' \
  '$OUT == *"Merge candidates (2+ shared tags): 1"*' \
  '$OUT != *"MISSING METADATA"*'

audit --no-private --feedback-dupes
check "dupes: --no-private" '$RC -eq 0' '$OUT == *"entries scanned: 2"*' '$OUT == *"(2+ shared tags): 0"*'
audit --feedback-dupes --only-private
check "dupes: --only-private" '$RC -eq 0' '$OUT == *"entries scanned: 2"*' '$OUT == *"(2+ shared tags): 0"*'
rm -rf "$KB/private"
audit --feedback-dupes --only-private
check "dupes: no store to scan" '$RC -eq 0' '$OUT == *"entries scanned: 0"*'

new_kb template
cp "$SCRIPT_DIR/write-resume-block.sh" "$KB/write-resume-block.sh"
plan="$KB/private/projects/demo/2026-01-02-plan.md"
sed 's/^name: ""/name: "2026-01-02-plan"/;s/^description: ""/description: "a plan"/' \
  "$SCRIPT_DIR/TEMPLATE-plan.md" > "$plan" 2>/dev/null || true
clean_plan=(
  '$RC -eq 0'
  '$OUT != *"OVERSIZED plan"*'
  '$OUT != *"NO RESUME BLOCK"*'
  '$OUT != *"UNPARSEABLE PHASE"*'
  '"$(grep -c "^type: plan$" "$plan")" == 1'
)
audit
check "template: a fresh plan passes" "${clean_plan[@]}"
printf 'phase: implementation\nupdated: 2026-01-02\n' | bash "$KB/write-resume-block.sh" "$plan" >/dev/null 2>&1 || true
audit
check "template: passes after write-resume-block.sh" "${clean_plan[@]}" \
  '"$(grep "^phase:" "$plan")" == "phase: implementation"' \
  '"$(grep "^## " "$plan" | tr "\n" "|")" == "## Resume point|## Context|## Decisions|## Open items|## Corrections|## Related|## Log|"'

echo ""
echo "$((TESTS - FAILURES))/$TESTS passed"
[[ $FAILURES -eq 0 ]]
