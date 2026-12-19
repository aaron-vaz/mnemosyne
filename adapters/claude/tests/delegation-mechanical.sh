#!/usr/bin/env bash
# Mechanical tests for the delegation setup: enforce-delegation.sh (main thread
# must not edit code) and the agent definitions. The subagent row now lives in
# the mnemosyne-agents mod (adapters/claude/mods/agents). Payload shape captured
# live on v2.1.285 (2026-09-30):
#   - PreToolUse carries agent_id/agent_type ONLY inside a subagent
set -uo pipefail
unset MNEMOSYNE_HOME
PASS=0; FAIL=0
ok()  { echo "PASS: $1"; PASS=$((PASS+1)); }
bad() { echo "FAIL: $1"; FAIL=$((FAIL+1)); }

HOOKS_DIR="${CLAUDE_HOOKS_DIR:-$HOME/.claude/hooks}"
AGENTS_DIR="${CLAUDE_AGENTS_DIR:-$HOME/.claude/agents}"

TMPROOT=$(mktemp -d)
cleanup() { rm -rf "$TMPROOT"; }
trap cleanup EXIT

edit_payload() {
  local tool="$1" path="$2" agent_id="${3:-}"
  if [[ -n "$agent_id" ]]; then
    jq -n --arg t "$tool" --arg p "$path" --arg a "$agent_id" \
      '{hook_event_name:"PreToolUse",tool_name:$t,tool_input:{file_path:$p},agent_id:$a,agent_type:"implementer"}'
  else
    jq -n --arg t "$tool" --arg p "$path" \
      '{hook_event_name:"PreToolUse",tool_name:$t,tool_input:{file_path:$p}}'
  fi
}

run_enforce() { bash "$HOOKS_DIR/enforce-delegation.sh"; }

echo "=== T1: enforce-delegation.sh denies main-thread code edits ==="
OUT=$(edit_payload Edit "/Users/someone/Code/app/src/Main.kt" | run_enforce)
if [[ "$(echo "$OUT" | jq -r '.hookSpecificOutput.permissionDecision' 2>/dev/null)" == "deny" ]] \
   && echo "$OUT" | jq -r '.hookSpecificOutput.permissionDecisionReason' | grep -q "impl-orchestrator"; then
  ok "T1a: main-thread Edit on code path denied, reason names impl-orchestrator"
else
  bad "T1a: expected deny naming impl-orchestrator, got: $OUT"
fi
echo "$OUT" | jq -r '.hookSpecificOutput.permissionDecisionReason' | grep -q "Bash file writes" \
  && ok "T1a2: reason forbids Bash-write workarounds" || bad "T1a2: reason must forbid Bash file-write workarounds"
OUT=$(edit_payload Write "/Users/someone/Code/app/README.md" | run_enforce)
[[ "$(echo "$OUT" | jq -r '.hookSpecificOutput.permissionDecision' 2>/dev/null)" == "deny" ]] \
  && ok "T1b: main-thread Write denied" || bad "T1b: expected deny, got: $OUT"
OUT=$(jq -n '{tool_name:"NotebookEdit",tool_input:{notebook_path:"/Users/someone/Code/nb.ipynb"}}' | run_enforce)
[[ "$(echo "$OUT" | jq -r '.hookSpecificOutput.permissionDecision' 2>/dev/null)" == "deny" ]] \
  && ok "T1c: main-thread NotebookEdit denied via notebook_path" || bad "T1c: expected deny, got: $OUT"

echo ""
echo "=== T2: enforce-delegation.sh allows subagents and exempt paths ==="
OUT=$(edit_payload Edit "/Users/someone/Code/app/src/Main.kt" "agent-abc123" | run_enforce)
[[ -z "$OUT" ]] && ok "T2a: subagent edit (agent_id present) allowed" || bad "T2a: expected silent allow, got: $OUT"
CLONE_ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
for p in "/Users/someone/.claude/agents/x.md" "$CLONE_ROOT/kb/private/x.md" "/tmp/scratch.txt" \
         "/private/var/folders/ab/cd/T/cc-XXXX/file.txt" "$CLONE_ROOT/adapters/claude/settings.json"; do
  OUT=$(edit_payload Write "$p" | run_enforce)
  [[ -z "$OUT" ]] && ok "T2b: exempt path allowed: $p" || bad "T2b: expected allow for $p, got: $OUT"
done
OUT=$(edit_payload Edit "/Users/someone/Code/app/src/Main.kt" | CC_MAIN_EDITS=1 run_enforce)
[[ -z "$OUT" ]] && ok "T2c: CC_MAIN_EDITS=1 bypass allowed" || bad "T2c: expected allow with bypass, got: $OUT"

# A `..` segment is applied after symlinks, so a root or temp prefix in front of it proves nothing.
for p in "$CLONE_ROOT/../y.kt" "$CLONE_ROOT/kb/missing/../y.kt" "$CLONE_ROOT/kb/.." "/tmp/../etc/y.kt" "/private/tmp/../../etc/y.kt" \
         "/Users/someone/proj/.claude/../src/Main.kt"; do
  OUT=$(edit_payload Write "$p" | run_enforce)
  [[ "$(echo "$OUT" | jq -r '.hookSpecificOutput.permissionDecision' 2>/dev/null)" == "deny" ]] \
    && ok "T2d: path that escapes through '..' denied: $p" || bad "T2d: expected deny for $p, got: $OUT"
done
for p in "$CLONE_ROOT/kb/../adapters/claude/settings.json" "/tmp/../tmp/scratch.txt"; do
  OUT=$(edit_payload Write "$p" | run_enforce)
  [[ -z "$OUT" ]] && ok "T2e: '..' that stays inside an exempt root allowed: $p" || bad "T2e: expected allow for $p, got: $OUT"
done

echo ""
echo "=== T3: enforce-delegation.sh resolves symlinked config dirs ==="
# Must live outside every temp-dir exemption, else this proves nothing.
SYMROOT=$(mktemp -d "$HOME/.deleg-symlink-test.XXXXXX")
mkdir -p "$SYMROOT/real/.claude/agents"
ln -s "$SYMROOT/real/.claude/agents" "$SYMROOT/link-agents"
OUT=$(edit_payload Write "$SYMROOT/link-agents/new.md" | run_enforce)
[[ -z "$OUT" ]] && ok "T3a: path through symlink into .claude allowed" || bad "T3a: expected allow, got: $OUT"
OUT=$(edit_payload Write "$SYMROOT/plain/new.md" | run_enforce)
[[ "$(echo "$OUT" | jq -r '.hookSpecificOutput.permissionDecision' 2>/dev/null)" == "deny" ]] \
  && ok "T3b: non-.claude path in same dir still denied" || bad "T3b: expected deny, got: $OUT"
rm -rf "$SYMROOT"

# The clone is reached through a stable link in a temp HOME kept outside every temp-dir exemption.
CLONE_REAL="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
LINKHOME=$(mktemp -d "$HOME/.deleg-stable-test.XXXXXX")
mkdir -p "$LINKHOME/.config/mnemosyne"
ln -s "$CLONE_REAL" "$LINKHOME/.config/mnemosyne/home"
OUT=$(edit_payload Write "$LINKHOME/.config/mnemosyne/home/adapters/claude/settings.json" | HOME="$LINKHOME" run_enforce)
[[ -z "$OUT" ]] && ok "T3c: edit under the clone through ~/.config/mnemosyne/home allowed" || bad "T3c: expected allow, got: $OUT"
OUT=$(edit_payload Write "$LINKHOME/proj/src/Main.kt" | HOME="$LINKHOME" run_enforce)
[[ "$(echo "$OUT" | jq -r '.hookSpecificOutput.permissionDecision' 2>/dev/null)" == "deny" ]] \
  && ok "T3e: code path beside the stable links still denied" || bad "T3e: expected deny, got: $OUT"
rm -rf "$LINKHOME"

echo ""
echo "=== T4: enforce-delegation.sh survives bad input ==="
OUT=$(echo 'not json' | run_enforce 2>&1); RC=$?
[[ $RC -eq 0 && -z "$OUT" ]] && ok "T4a: malformed stdin fails open" || bad "T4a: rc=$RC out=$OUT"
OUT=$(echo '' | run_enforce 2>&1); RC=$?
[[ $RC -eq 0 && -z "$OUT" ]] && ok "T4b: empty stdin fails open" || bad "T4b: rc=$RC out=$OUT"
OUT=$(jq -n '{tool_name:"Edit",tool_input:{}}' | run_enforce 2>&1); RC=$?
[[ $RC -eq 0 && -z "$OUT" ]] && ok "T4c: missing file_path fails open" || bad "T4c: rc=$RC out=$OUT"

echo ""
echo "=== T8: agent definitions are well-formed ==="
for agent in impl-orchestrator implementer quick-editor scout test-runner change-reviewer; do
  f="$AGENTS_DIR/$agent.md"
  if [[ ! -f "$f" ]]; then bad "T8: missing $f"; continue; fi
  name=$(awk '/^---$/{n++; next} n==1 && /^name:/{sub(/^name:[[:space:]]*/,""); print; exit}' "$f")
  model=$(awk '/^---$/{n++; next} n==1 && /^model:/{sub(/^model:[[:space:]]*/,""); print; exit}' "$f")
  [[ "$name" == "$agent" ]] && ok "T8a: $agent name matches filename" || bad "T8a: $agent name is '$name'"
  # haiku is for the read-only workers only (scout, test-runner); anything that edits or reviews uses a larger tier
  case "$agent:$model" in
    scout:haiku|test-runner:haiku) ok "T8b: $agent is a read-only worker on $model" ;;
    *:opus|*:sonnet|*:fable) ok "T8b: $agent uses a tier alias ($model)" ;;
    *) bad "T8b: $agent model '$model' must be opus|sonnet|fable (haiku only for scout and test-runner)" ;;
  esac
done
ORCH_TOOLS=$(awk '/^---$/{n++; next} n==1 && /^tools:/{print; exit}' "$AGENTS_DIR/impl-orchestrator.md")
[[ "$ORCH_TOOLS" == *Agent* && "$ORCH_TOOLS" != *Edit* && "$ORCH_TOOLS" != *Write* ]] \
  && ok "T8c: orchestrator can spawn but cannot edit" || bad "T8c: orchestrator tools wrong: $ORCH_TOOLS"
for worker in implementer quick-editor scout test-runner change-reviewer; do
  TOOLS=$(awk '/^---$/{n++; next} n==1 && /^tools:/{print; exit}' "$AGENTS_DIR/$worker.md")
  [[ -n "$TOOLS" && "$TOOLS" != *Agent* ]] && ok "T8d: $worker has explicit tools and no Agent (no runaway nesting)" || bad "T8d: $worker tools wrong: '$TOOLS'"
done
# T8e: every definition carries the turn-budget section and names its own maxTurns,
# so a limit change in the frontmatter cannot silently leave a stale number behind
for agent in impl-orchestrator implementer quick-editor scout test-runner change-reviewer; do
  f="$AGENTS_DIR/$agent.md"
  [[ -f "$f" ]] || continue
  turns=$(awk '/^---$/{n++; next} n==1 && /^maxTurns:/{sub(/^maxTurns:[[:space:]]*/,""); print; exit}' "$f")
  if [[ -z "$turns" ]]; then bad "T8e: $agent has no maxTurns"; continue; fi
  if ! grep -q '^## Turn budget and handoff$' "$f"; then bad "T8e: $agent lacks the '## Turn budget and handoff' section"; continue; fi
  section=$(awk '/^## Turn budget and handoff$/{on=1; next} /^## /{on=0} on' "$f")
  [[ "$section" == *"You have $turns turns"* ]] \
    && ok "T8e: $agent states its $turns-turn limit in the budget section" \
    || bad "T8e: $agent budget section must say 'You have $turns turns' (maxTurns is $turns)"
  [[ "$section" == *"subagent-turn-budget-and-handoff.md"* ]] \
    && ok "T8e: $agent budget section points at the standard" \
    || bad "T8e: $agent budget section must point at references/subagent-turn-budget-and-handoff.md"
done
[[ -f "$HOME/.claude/references/subagent-turn-budget-and-handoff.md" ]] \
  && ok "T8f: the turn-budget standard exists" || bad "T8f: references/subagent-turn-budget-and-handoff.md missing"

echo ""
echo "Passed: $PASS  Failed: $FAIL"
[[ $FAIL -eq 0 ]]
