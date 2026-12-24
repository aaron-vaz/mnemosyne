---
name: adversarial-review
description: Cross-model adversarial review at 3 gates — investigation, plan, architecture. Delegates to a different model to find blind spots. Advisory only — presents findings, never blocks autonomously.
---

# Adversarial Review

## Purpose

Uses a different model than the one doing the work to find blind spots before committing to implementation. Different models have different failure modes — a second perspective catches what the primary model misses.

## Gates

| Gate | Artifact | When |
|------|----------|------|
| 1 — Investigation | Root cause + fix proposal | Before writing fix |
| 2 — Plan | Implementation plan | Before first code |
| 3 — Architecture | Design doc / tech discovery | Before implementation |

**Default:** Gate 2 runs automatically after every non-trivial plan (multi-file changes, new abstractions, data migrations). Skip for trivial single-file edits. Gates 1 and 3 are on-demand. Run only the gates whose artifact exists.

## How to Invoke

### Step 1 — Build content string

**Gate 1:**
```
PROBLEM: <what broke and observed symptoms>
ROOT CAUSE: <concluded root cause>
EVIDENCE: <queries run, logs seen, code inspected>
FIX: <proposed fix>
```

**Gate 2:**
```
GOAL: <one sentence on what this change accomplishes>
KEY DECISIONS: <significant choices made and why>
STEPS: <ordered implementation steps>
FILES CHANGED: <files/modules affected>
RISKS NOTED: <risks already identified>
```

**Gate 3:**
```
PROBLEM: <what this design is solving>
SOLUTION: <proposed approach>
KEY DECISIONS: <choices made and why alternatives rejected>
FILES CHANGED: <what's being touched>
RISKS NOTED: <risks already identified>
OPEN QUESTIONS: <still unsure about>
```

**Comprehension test (Gates 2 and 3):** when the plan or design is a file, the artifact is its path: the reviewer reads the document itself, not only your summary of it. Add no explanation of the intent beyond the document. Gate 1 is unchanged.

### Step 2 — Delegate to adversarial reviewer

Write your own assessment (Step 3) before you start the reviewer.

Start a fresh reviewer on a different model with the harness's subagent tool, and give it this prompt:

```
You are an adversarial reviewer. Your job is to find what's wrong with this artifact. Be specific, be harsh, be constructive.

<artifact>
[content string from Step 1]
</artifact>

Gates 2 and 3 only: if the artifact is a file path, read that document. Before any critique, state from the document alone (a) what it proposes and (b) how the existing system works according to it. Read code only after that.

Find:
1. Assumptions that might be wrong
2. Edge cases not handled
3. Missing considerations
4. Risks not identified
5. Simpler alternatives that were overlooked

For each finding, give a severity (critical/major/minor), a concrete failure scenario, and a confidence (high/medium/low), and explain your reasoning.
```

In Claude Code, use the Agent tool:

```
Agent(
  description: "Adversarial review — Gate N",
  prompt: "<the prompt above>",
  model: "fable"
)
```

In a harness that cannot set the model per call, use a subagent configured with a different model, or run another agent CLI on a different model. A subagent with no model of its own can inherit yours: that is not a cross-model review.

**Model selection:**

Default reviewer in Claude Code: the `fable` tier. If `fable` did the work or is not available, use `opus`, then `sonnet`.

The rule: a **different model** from the one that did the work, not necessarily a bigger one. Never report a same-model review as a cross-model review.

### Step 3 — Independent assessment first, then compare

**Before running the reviewer**, write out your own assessment:
- What are the main risks?
- What assumptions might be wrong?
- What's missing?

Lock this assessment before you read any of the reviewer's output.

For Gates 2 and 3, first compare the reviewer's two paraphrases (what the document proposes, how the existing system works) with what you meant. A wrong or vague paraphrase means the document is unclear: treat it as a finding and fix the document. Do not explain it to the reviewer.

Then read the adversarial findings. For each finding, label it:
- **Accepted**: finding is valid, you agree
- **Rejected**: finding is incorrect or already addressed — explain why
- **Uncertain**: can't verify without more context — flag for user

Present both your independent assessment and the categorised adversarial findings to the user. Never adopt adversarial findings wholesale without evaluating them first.

Advisory only — never halt work autonomously. Present findings and let the user decide.

### Step 4 — Fail-open

| Outcome | Action |
|---------|--------|
| Review succeeds, findings present | Present findings |
| Review succeeds, findings empty | Note "Gate N passed — no issues found" |
| Review errors / model unavailable | Note "Gate N skipped — model unavailable", continue |
| Reviewer hangs or times out | Stop it, note "Gate N skipped — reviewer timed out", continue |
| No way to run a different model | Note "Gate N skipped — no different model", continue |

## Integration with Existing Skills

| Skill | Invoke after | Gate |
|-------|--------------|------|
| `investigation-intake` | Root cause confirmed | Gate 1 |
| Plan writing | Plan reviewed by user | Gate 2 |
| `tech-discovery` | Discovery doc drafted | Gate 3 |
