---
name: jira-writing
description: Use when creating Jira issues from tech docs, meeting notes, one-liners, or bug reports.
---

# Jira Writing

## Your Jira Format

**Title Pattern:**
- With tag: `[Tag] Action verb + description` (for epics, backend-only, frontend-only features)
- Without tag: `Action verb + description`

**Body Structure:**
```markdown
## **Background**
[Business context, why it matters, integration points - REQUIRED]

## **Tech hints** (optional)
[Implementation details, architecture decisions, bullet points]

## **Acceptance Criteria**
[Concrete outcomes as bullet points - REQUIRED]

## **Reference** (optional)
[Links to related docs, tech discoveries, specs]
```

**Formatting Conventions:**
- Section headers: `## **Header**` (double asterisks for bold)
- Bullet points where appropriate
- Links: `[Text](URL)`
- Tech hints: Note-style bullets, can be incomplete sentences

## Extraction Workflows

### From Tech Discovery Document

**When:** You have a tech discovery Confluence page or detailed technical spec

**Command:** "Create Jira from tech doc: [link or paste content]"

**Process:** follow [extract-tech-doc.md](extract-tech-doc.md).

## Workflow Steps

1. **Identify the input type**
2. **Extract/build sections** - Background (required), Acceptance Criteria (required), Tech hints (optional), Reference (optional)
3. **Present draft** - Show formatted Jira body for review
4. **Get title** - Suggest tag if applicable, get user approval
5. **User reviews** - Make changes if needed
6. **Create Jira** - Use the Jira tools available. Without them, give the user the approved draft to paste.

## Jira Creation Settings

**Default values** — read the Cloud ID and project key from `~/.localrc`
(machine-specific, untracked); this repo is public, so they don't live here:
- Cloud ID: `$JIRA_CLOUD_ID`
- Project: `$JIRA_PROJECT_KEY` (can be overridden per issue)
- Issue type: `Story` (can be changed to Task, Bug, Epic)
- Assignee: Unset (uses project default)

**What this skill WON'T do:**
- Won't auto-post without approval — this applies to issue creation, comments, AND transitions
- Won't guess at missing required sections
- Won't change your writing style

**Draft-first rule for ALL Jira writes:**
Before calling `addCommentToJiraIssue`, `transitionJiraIssue`, `editJiraIssue`, or `createJiraIssue`:
1. Show the user exactly what will be posted/changed
2. Wait for explicit approval
3. Only then call the tool

## Writing to the Jira server

Jira servers and MCP tools differ in field ids, required fields, formatting and workflows. Take those from your local instructions. With none, copy the fields from a recent sibling ticket, never guess a field id or value, and read the issue back after each write to confirm nothing was dropped.

## Quick Reference

| Input Type | Required Sections | Optional Sections | Tag Suggestion |
|------------|------------------|-------------------|----------------|
| Tech doc | Background, AC | Tech hints, Reference | Check for backend/frontend/epic |
| Meeting notes | Background, AC | Tech hints, Reference | Based on discussion scope |
| One-liner | Background, AC | Tech hints, Reference | Based on expanded context |
| Bug report | Background, AC | Tech hints, Reference | Usually no tag |
