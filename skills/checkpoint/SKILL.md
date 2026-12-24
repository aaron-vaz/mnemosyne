---
name: checkpoint
description: Save current session state to a KB entry so work survives a context clear. Prints how to resume (in Claude Code, the /pickup command). Use when user says "checkpoint", "save state", before an expected context clear/compaction, at a natural milestone mid-task, or when a PreCompact hook reminder fires.
---

# Checkpoint

Dump current session state into a KB entry (disk, not conversation memory — survives context clear/compaction). No evaluation gate like `session-archiver` — checkpoint always writes, on request or nudge, mid-work.

## Workflow

### 1. Resolve project and slug

```bash
PROJECT="$(basename "$(git rev-parse --show-toplevel 2>/dev/null || pwd)")"
```

SLUG = kebab-case of the task/topic — from what the user named this turn if they gave one, else inferred from the current work (branch name, active goal). **No date in the filename** — a fixed name keeps the resume command printed at step 7 permanently valid, and turns the dedupe check in step 2 into an exact match instead of a fuzzy search.

Filename: `checkpoint-<PROJECT>-<SLUG>.md`

### 2. Prefer the feature's existing entry over a new file

Per AGENTS.md, a feature already worked on this session likely has a session-log KB entry ("one file, no duplication"). Check first:

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --project "$PROJECT" --include-plans --brief
```

If an entry for this exact feature/task exists, append a `## Checkpoint <timestamp>` section to **that** file instead (add `checkpoint` to its `tags:` if missing) — skip straight to step 4. For a large entry, read `<slug> --outline` and then only the parts you need. Only create a dedicated `checkpoint-*.md` file when no feature entry exists (ad hoc/exploratory session).

### 3. Otherwise, check for an existing checkpoint file (exact match only)

```bash
find -L ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/entries -name "checkpoint-$PROJECT-$SLUG.md" -print 2>/dev/null
```

The search includes archived entries, because slugs are unique across the archive too. If the path contains `/archive/`, do not append there and do not create a second file with that name: move it back to `projects/<folder>/` in the same store (ask the user first) and append, or pick a new SLUG.

If it prints a live path, append a new `## Checkpoint <timestamp>` section to it. **Never** resolve this with a keyword/tag search instead of the exact filename — `search-kb.sh`'s full-text fallback drops the `--tag` filter on a miss and can match into an unrelated, non-checkpoint KB entry; appending there corrupts it.

If it prints nothing: new file in **`${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private/projects/<folder>/`** (`mkdir -p` it first), with `<folder>` from the repo mapping in `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private/AGENTS.md`. Private is the default because session state routinely names repos/branches/internals; use `entries/projects/<folder>/` only if confirmed to name nothing employer- or private-product-specific. Filing rules: `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/AGENTS.md`.

### 4. Gather state

- **Repo/worktree — mandatory, absolute path** (`pwd` or `git rev-parse --show-toplevel`). A fresh session starts in an arbitrary CWD; without this, pickup can't find the work. If CWD isn't a git repo, record the path anyway and note "not a git repo."
- Branch: `git branch --show-current`
- Commit: `git rev-parse HEAD` (pickup compares against it)
- Working tree: full `git status --short` output (not just clean/dirty — pickup needs to know what's uncommitted)
- Task/goal — what's being done, why
- Decisions made and why (rejected alternatives if relevant)
- Files touched/created
- Next steps — ordered, concrete (this is what pickup executes)
- Blockers or open questions

### 5. Write the entry

New-file frontmatter:
```yaml
---
name: checkpoint-<project>-<slug>
description: <one-line: what this checkpoint covers>
type: project
tags: [checkpoint, <project>]
status: active
date: <YYYY-MM-DD>
---
```
`date:` is required, not optional — `search-kb.sh` builds its index date column, and pickup's recency-ordered listing, from this field. Without it the listing has no dates and no reliable ordering.

Body (new file, or a section appended to an existing one):
```markdown
## Checkpoint <YYYY-MM-DD HH:MM>

### Task
What's being done, why.

### State
Repo: <absolute path>
Branch: <branch>
Commit: <git rev-parse HEAD>
Working tree: <git status --short output, or "clean">

### Decisions
- Decision: rationale, alternatives rejected

### Files Touched
- path — what changed

### Next Steps
1. Concrete next action
2. ...

### Blockers
Open questions or "none".
```

### 6. Overwrite the resume point

On every checkpoint, after the `## Checkpoint` section is written, replace the entry's `## Resume point` block, the short current state a cold session reads first.

The script overwrites the whole block, so read the existing one first:

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh <slug> --all --section "Resume point"
```

Carry over every line that still holds, including fields the template below does not have (`pr:`, notes). Drop only what is no longer true. `No entry has a section matching 'Resume point'.` means there is none yet.

Pass the entry's file path and the body, without the `## Resume point` heading; the script adds the heading, and places a new block under the frontmatter. Never edit the block by hand.

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/write-resume-block.sh <entry-file> <<'EOF'
updated: <YYYY-MM-DD HH:MM>
branch: <branch>
worktree: <absolute path>
commit: <git rev-parse HEAD>
blocked-on: <blocker or none>
next:
1. <concrete next action>
EOF
```

The body holds no `## ` heading and is at most 40 lines. `phase:` is optional: add it only when one of `plan-review`, `worktree-setup`, `implementation`, `pre-commit`, `verification`, `commit`, `pr`, `done` is true of the work, else leave it out. If the script refuses, fix what it names and run it again.

### 7. Print pickup command

Print the form for the current harness as the last line of output, and nothing else on that line, so it copy-pastes clean.

In Claude Code, exactly this:

```
/pickup <filename-without-.md>
```
i.e. `/pickup checkpoint-<project>-<slug>` for a new dedicated file, or `/pickup <existing-entry-slug>` when appended to a feature entry.

In a harness where `/pickup` does not start a skill, use that harness's own skill invocation. If you do not know it, print this instead, with the same slug:

```
Use the pickup skill with <slug>
```

## Known limitation

Same slug checkpointed by two parallel sessions on the identical task can race on append (last write wins). Named-per-task files avoid the old global `current.md` collision, but don't add locking. Keep concurrent sessions on distinct slugs/subtasks.
