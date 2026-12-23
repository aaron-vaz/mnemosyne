---
name: 2026-12-23-egm-plugin-evaluation
description: "google/elephant-goldfish-model (EGM) checked 2026-12-23: not installed, only its comprehension test went into adversarial-review. Open before anyone looks at EGM or a fresh-context design review plugin again."
type: knowledge
title: Elephant-Goldfish plugin evaluation
date: 2026-12-23
project: mnemosyne
tags: [mnemosyne, research, skills, adversarial-review, egm]
status: active
expires: 2027-06-30
---

## Context

Question: is Google's EGM plugin useful here? Source read only (README, Claude Code manifest and notes, the lite and review skills, some reviewer prompts). Nothing installed or run.

## Key Decisions

Not installed, because:

- Its skills set `disable-model-invocation: true`, so only the user starts them.
- It pauses after each review stage and each draft section.
- The reviewer checked uses `model: inherit`, against the different-model review rule.
- It writes design docs under `docs/designs/` by default.
- It overlaps the brainstorming, plan, grill and review skills already here.

Taken: the comprehension test (a fresh reader states what a document proposes and how the current system works), added to `skills/adversarial-review`.

## Outcome

Open option: it can review OpenSpec changes in place, so a trial on one real change in an OpenSpec repo would show its value better than a source read.
