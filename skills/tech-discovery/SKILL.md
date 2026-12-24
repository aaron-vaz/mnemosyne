---
name: tech-discovery
description: Use when creating technical discovery documents for new features or system enhancements, before implementation.
---

# Tech Discovery Writing

## Overview

Automates creation of technical discovery documents by guiding through structured sections and producing consistent documentation.

**Core principle:** Separate design exploration from documentation.

## When to Use

Use when you need to create a tech discovery document from:
- A PRD or requirements document that needs technical elaboration
- A problem statement that needs solution exploration
- An existing system that needs enhancement
- A blank page (full questionnaire mode)

**When NOT to use:**
- Retrospective documentation (this is for planning before implementation)
- Simple feature specs
- Architecture decision records (different format)

## Standard Tech Discovery Template

```markdown
## Background
[Problem statement - what's broken or inefficient]
[Business motivation - why this matters]
[Current state and pain points]

## Problem Statement
[Key pain points as bullets]
[What needs to change]

## Requirements

#### General
[Cross-cutting requirements]

#### [Component/Area Name]
[Specific requirements for this component]

## Proposed Solution

[High-level architecture overview]

### [Component Name]
[Component description and responsibilities]
[Design points as bullets]

## Tasks

### [Component/Area Name]
* Task breakdown as bullets
* Each with its deliverable or outcome

## References
[Links to PRDs, related docs, diagrams]
```

**Formatting Conventions:**
- `##` for main sections, `###` for subsections, `####` for requirement categories
- Bullets for lists, requirements, tasks
- Tasks organized by component/area

## Workflow Steps

1. **Scaffold initial sections** — Background, Problem Statement, Requirements
2. **Present draft** — Show sections for review
3. **Explore architecture** — work through 2-3 design alternatives and their trade-offs with the user
4. **Document architecture** — Capture chosen design in Proposed Solution
5. **Generate Tasks** — Break down implementation by component (Proposed Solution and Tasks stay high-level: no code or line-by-line steps)
6. **Compile References** — Link to source docs

## Editing an Existing Document

1. List the claims that can be checked: commands, header formats, service names and tiers, library artifacts.
2. Verify them against the live source for the version the doc describes (clone and search the repo when you can). Search snippets can be stale or truncated, so use search to find the source.
3. Fix wrong facts before restructuring, and turn claims you cannot verify into open questions.

## Common Mistakes

| Mistake | Fix |
|---------|-----|
| Skipping architecture exploration | Always explore design alternatives before documenting |
| Missing Requirements before Solution | Complete Background/Problem/Requirements before architecture |
| Task list too vague | Break down by component, each task with a concrete outcome |
| Missing integration points | Document how components interact |
| Generic problem statement | Be specific about pain points and stakeholders |
| Inventing API / class / field names | Describe capabilities — leave concrete names to implementation |
| Misframing logic ownership | Be explicit whether a component is system of record, extension, enrichment, or workaround |
| Adding engineering preferences to "Proposed Solution" | Only include decisions the requirements/design explicitly produced |
| Conflating implementation tickets with feasibility | Open questions → "Investigate / spike" tasks, not implementation tasks |
| Silent legacy-path treatment | State explicitly whether legacy paths are preserved, removed, or deprecated |
| Trusting internal claims without verification | Check commands, header formats, service names and artifacts before finalising |
| No diagram links | Link whiteboards or architecture diagrams |
| Real class, method or file names, even accurate ones | Describe each component's responsibility and keep names for the implementation ticket. Ask if the altitude is unclear |
| Revision history in the body ("this supersedes the earlier draft") | Write a standalone current statement; put history in the version message |
| Guessing at a Confluence page's embedded image | If the tools return only a placeholder or filename, ask the user to paste the image |
| Narrow, centred Confluence tables or code blocks | In HTML format, add `data-layout="wide"` to wide tables, and remove `data-breakout` attributes from `<pre>` blocks that should sit flush left |

## Quick Reference

Read the reference for your starting point before scaffolding.

| Starting Point | Initial Sections | Focus | Reference |
|----------------|------------------|-------|-----------|
| PRD | Extract Background/Problem/Requirements | Architecture design | [extract-from-prd.md](extract-from-prd.md) |
| Problem | Guide Requirements gathering | Architecture design | [extract-from-problem.md](extract-from-problem.md) |
| Existing system | Analyze current + enhancement needs | Migration + enhancement design | [extract-from-system.md](extract-from-system.md) |
| Blank slate | Full questionnaire | Architecture design | [scaffold-blank.md](scaffold-blank.md) |
