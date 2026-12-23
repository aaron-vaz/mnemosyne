---
name: skills-work-in-any-harness
description: Every skill must work in any agent harness (Claude Code, OpenCode, others): one harness-neutral source, with harness tool names only as examples or behind a fallback, and no drifting per-harness copies. Apply when writing or changing a skill.
type: feedback
tags: [skills, harness, opencode, claude-code, standing-rule]
status: active
---

Skills must work with any harness.

**Why:** Per-harness copies drift: fixes made to one copy do not reach the others.

**How to apply:**
- Write the step as an action first; name a harness tool or slash command only with a fallback for harnesses that lack it.
- Do not put a model name of one provider in shared skill frontmatter.
- When you change a skill, find its copies (`git ls-files '*/SKILL.md'`) and keep them in step, or replace them with a link to the shared source.

Related: [[agents-md-is-the-canonical-ai-doc]]
