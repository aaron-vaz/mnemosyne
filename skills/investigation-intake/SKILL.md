---
name: investigation-intake
description: "Use when starting any investigation, feasibility, spike, or research task — before reading code, running queries, or fanning out parallel searches. Symptoms you're about to skip this: opening files immediately, \"the questions are right in the ticket\", running queries before knowing what you're looking for."
---

# Investigation Intake

## Core Principle

**Understand before execute.** Jump to code without plan = wasted effort, rejected queries, re-derived KB answers. Clear ticket ≠ clear investigation path.

## Mandatory Steps (in order)

### 1. Read ticket + all linked docs

Fetch the ticket/issue. Follow every linked doc, design doc, related issue. Read all before anything else.

### 2. Check KB + prior context

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh <keyword> --brief
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --tag <relevant-tag> --brief
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --resume <ticket>    # where an earlier plan for this ticket stopped
```

`--resume` matches only `type: plan` entries; on a miss run `search-kb.sh <ticket> --all --include-plans --brief`. `--resume` matches substrings (`ABC-1` also returns `ABC-12`), and the fallback also returns entries that only mention the ticket, so check the ticket id of a result before you use it. `no match for "<ticket>" - listing all entries` on stderr means nothing was found: the rows listed with it are not results.

Surface anything relevant before you ask anything.

### 3. Close the open decisions

Do NOT form plan yet. Answer every fact question yourself from ticket, docs, code, config and KB: prior work, stated constraints, data limits. Look up only what frames the work; the investigation's own questions go into the step 4 plan.

A done state or constraint strength that the sources do not state (e.g. "use X": hard or a guess) is an open decision. A fact only the user has (deadline, budget) that lookup did not find may be asked, as a working assumption a plain "yes" accepts ("I assume no hard deadline. OK?").

Then ask the user only those facts and the decisions that remain. One per message, each with a recommended answer and its consequence, worded so a plain "yes" accepts it. Wait for the answer (silence is not approval), and follow up on what it opens.

No open decision → state goal and done state in one line, then go to step 4.

Ask the concrete version, not the category:
- **Done state:** "I deliver a written recommendation, not a working POC, so you get no running code. OK?"
- **Constraints:** "Ticket says 'use X'. I treat it as a starting guess and compare one alternative, which adds one step. OK?"
- **Blast radius:** "I stay read-only and do not touch prod, so write behaviour stays unverified. OK?"

Never ask "anything else I should know?" — name the specific gap.

### 4. Form ordered investigation plan

List each concrete question. For each: source (docs / config / code / search / live query) and why. Order cheapest-first (config and docs before code before live queries). Note dependencies.

### 5. Execute in order

Run only what plan calls for, in plan order.

## Red Flags — STOP, return to Step 1

- Opening 5+ files before writing one sentence of understanding
- Running queries before knowing what you're looking for
- Fetching repos without knowing specific thing you're looking for
- Skipping KB search because "this seems new"
- "The questions are right in the ticket, just go answer them"

## Rationalization Table

| Excuse | Reality |
|--------|---------|
| "The ticket is clear enough" | Clear ticket ≠ clear path. Ordering still matters. |
| "I'll understand as I read" | Unstructured reading = fragmented findings. |
| "Parallel fan-out is faster" | Fan-out without plan = noise. |
| "KB won't have this" | 2 seconds to check vs 20 minutes to re-derive. |
| "I'll propose once I have something" | User may redirect entirely. Close open decisions first — cheap. |

## KB Entry

After investigation, save KB entry (per AGENTS.md): problem statement, step-by-step investigation, every query with actual results, dead ends, root cause, fix, validation.
