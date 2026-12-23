# Custom Skills Reference

## INSTALLED SKILLS (24)

| Skill | Purpose | When to Use | Status |
|-------|---------|-------------|--------|
| adversarial-review | Cross-model review gates | After a plan, or before a fix or design is built | ✅ Shared |
| agents-md-validator | AGENTS.md validation | Validate structure, commands, paths, scoring | ✅ OpenCode compatible |
| checkpoint | Save session state | Before a context clear or at a milestone | ✅ Shared |
| conventional-commits | Commit messages | Every commit | ✅ Shared |
| deslop | Writing classifier | Before comments, PR text or KB entries | ✅ Shared |
| find-skills | Skill discovery | Find/install new skills for specific tasks | ✅ OpenCode compatible |
| graphify | Knowledge graph | Questions about a codebase or its relationships | ✅ Shared |
| grill-me | Plan interview | Stress-test a plan or design | ✅ Shared |
| investigation-intake | Investigation intake | Before an investigation or spike | ✅ Shared |
| jira-writing | Jira issues | Create issues from docs or notes | ✅ Shared |
| junior-review-walkthrough | Walkthrough of own work | Before handover for merge | ✅ Shared |
| jvm | Gradle/Maven builds | Build/test issues, Java version errors | ✅ Migrated to OpenCode |
| kotlin-review | Kotlin patterns | Review PRs, idiomatic patterns | ✅ Shared |
| learnings | Learnings management | Capture and manage corrections/preferences | ✅ OpenCode compatible |
| mac-handoff | Remote Mac handoff | iOS, Xcode or Swift work | ✅ Shared |
| mermaid-diagram-creator | Diagrams | Flowcharts, sequence, state, class, ER diagrams | ✅ OpenCode compatible |
| pickup | Resume a checkpoint | Continue saved work | ✅ Shared |
| rex | Rex CLI | Manage Rex tabs and panes | ✅ Shared |
| self-review | Self code review | After committing, staff-level review | ✅ Shared |
| session-archiver | Session archive | Archive context to the KB | ✅ Shared |
| skelly | Project scaffolding | Create a project from a template | ✅ Shared |
| skill-audit | Skill trimming | After adding skills, or periodically | ✅ Shared |
| tech-discovery | Tech discovery docs | Before a new feature is built | ✅ Shared |
| web-design-guidelines | UI guidelines review | Review UI code | ✅ Shared |

## SKILL INVOCATION

```bash
# Invoke skill directly
skill(name="kotlin-review")

# Use during delegation
task(category="quick", load_skills=["kotlin-review"], prompt="...")
```

## SKILL PRIORITY

**User-installed skills OVERRIDE built-in defaults** when domain matches.

Example:
- `jvm` skill → use over generic build commands
- `kotlin-review` skill → use over generic code review
- `react-best-practices` (in `extra-skills/`, not linked) → link it by hand first, see README

## WHEN TO LOAD SKILLS

| Task Pattern | Skills to Load |
|--------------|----------------|
| Kotlin code review | `kotlin-review` |
| Build/test JVM project | `jvm` |
| Self-review before PR | `self-review` |
| Create diagrams | `mermaid-diagram-creator` |
| Manage learnings | `learnings` |
| Validate AGENTS.md | `agents-md-validator` |

## SKILL VS BUILT-IN

| Domain | Use Skill | Or Built-In |
|--------|-----------|-------------|
| Git operations | — | Built-in git tools |
| JVM builds | `jvm` | Manual gradle/mvn commands |
| Code review | `kotlin-review` | General analysis |
| Diagrams | `mermaid-diagram-creator` | ASCII/text descriptions |