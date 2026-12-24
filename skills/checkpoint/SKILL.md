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
# the repo's name, also from a worktree; a bare foo.git gives foo
REPO="$(c="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || echo "$PWD/.git")"; case "${c##*/}" in (.*) c="${c%/*}";; esac; c="${c##*/}"; echo "${c%.git}")"
```

SLUG = kebab-case of the task/topic — from what the user named this turn if they gave one, else inferred from the current work (branch name, active goal). **No date in the filename** — a fixed name keeps the resume command printed at step 7 permanently valid, and turns the dedupe check in step 2 into an exact match instead of a fuzzy search.

Filename: `checkpoint-<PROJECT>-<SLUG>.md`

If a ticket id is known (the user named it, or the branch name carries it: `<type>/<ticket>-<slug>` or `<TICKET>-<slug>`), look for its plan entry, this repo's first:

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --type plan --project "<repo>" --brief <ticket>    # <repo> is the value of $REPO from step 1
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --type plan --brief <ticket>    # only if the first has no hit, as defined below
```

A hit counts only if its slug, tags or description holds that exact ticket id; rows listed after `no match for` are not hits. `--project` also matches names and descriptions, so read each hit's file: it is this repo's only if its `project:` field is `<repo>` or its resume block's `worktree:` is a checkout of this repo. Exactly one such hit: that entry is the target, so append to it (step 2) and go to step 4. Hits, but none or several for this repo: ask before you write to any. No hit: continue below.

### 2. Prefer the feature's existing entry over a new file

Per AGENTS.md, a feature already worked on this session likely has a session-log KB entry ("one file, no duplication"). Check first:

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --project "<repo>" --include-plans --brief    # <repo> is the value of $REPO from step 1
```

If an entry for this exact feature/task exists (check its `project:` field or `worktree:` path as in step 1 before you append or overwrite its resume block), append a `## Checkpoint <timestamp>` section to **that** file instead (add `checkpoint` to its `tags:` if missing) — skip straight to step 4. For a large entry, read `<slug> --outline` and then only the parts you need. Only create a dedicated `checkpoint-*.md` file when no feature entry exists (ad hoc/exploratory session).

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
- Live PR state, from the worktree that holds the branch (skip on a detached `HEAD`):
  ```bash
  gh pr list --head <branch> --state all --json number,title,state,isDraft,headRefOid,isCrossRepository
  ```
  `--head` also matches fork branches of the same name: ignore rows with `isCrossRepository: true` unless the work is from a fork.
  If `gh` is absent, the repo is not on GitHub or nothing is listed, say nothing about it and add no `pr:` line. Of several PRs, record the open one, else the newest. For a stack across repos, run it in each.

### 5. Write the entry

Never write a token, key, password or other credential value into the entry: record the name of the variable or file that holds it. Before writing, scan the drafted body and resume block for values, including in pasted commands, URLs and output.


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

Carry over every line that still holds, including fields the template below does not have (notes, for example). Drop only what is no longer true; a `pr:` line you could not re-check stays as it was. `No entry has a section matching 'Resume point'.` means there is none yet.

Pass the entry's file path and the body, without the `## Resume point` heading; the script adds the heading, and places a new block under the frontmatter. Never edit the block by hand.

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/write-resume-block.sh <entry-file> <<'EOF'
updated: <YYYY-MM-DD HH:MM>
branch: <branch>
worktree: <absolute path>
commit: <git rev-parse HEAD>
pr: #<N> <OPEN|CLOSED|MERGED> <draft|ready> head <headRefOid>
blocked-on: <blocker or none>
next:
1. <concrete next action>
EOF
```

The body holds no `## ` heading and is at most 40 lines. `pr:` is optional: omit it when there is no PR. A stack takes one line per repo, each ending with that repo's absolute path in parentheses. `phase:` is optional: add it only when one of `plan-review`, `worktree-setup`, `implementation`, `pre-commit`, `verification`, `commit`, `pr`, `done` is true of the work, else leave it out. If the script refuses, fix what it names and run it again.

### 7. Print pickup command

First confirm that the slug resolves to the entry you wrote and nothing else:

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh <slug> --all --brief
```

Expect exactly one row, with that slug. Otherwise (two rows: both stores hold the slug; `no match for`: it is not an entry's file name) fix that first, or tell the user and give the entry's file path.

Then print the form for the current harness as the last line of output, and nothing else on that line, so it copy-pastes clean.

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
