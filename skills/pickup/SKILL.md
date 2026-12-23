---
name: pickup
description: Resume session state saved by the checkpoint skill. Use when the user asks to resume a checkpoint. Pass the slug printed at checkpoint time (in Claude Code, e.g. "/pickup checkpoint-myrepo-auth-refactor"). With no slug, lists active checkpoints to choose from.
---

# Pickup

Restore state from a `checkpoint` skill KB entry and resume work.

## Workflow

### 1. No slug given

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --tag checkpoint --brief
```
(`--status active` is the default filter — done checkpoints are excluded automatically.) List results (date, slug, description), ask the user which to resume.

### 2. Load the entry

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh <slug> --all --full
```

If that misses (entry moved/renamed), find the file in both stores, then read the path it prints. The pattern also matches a partial/fragment slug. The `grep`s keep only live entries (store top, `rules/`, `projects/<name>/`):
```bash
find -L ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/entries -name '.git' -prune -o -type f -name "*<slug>*.md" -print |
  grep -E '/kb/(private|entries)/((rules|projects/[^./][^/]*)/)?[^./][^/]*\.md$' |
  grep -vE '/(AGENTS|README)\.md$'
```

### 3. Verify before touching anything

Read the entry's `Repo:` path. If it differs from CWD, confirm with the user before `cd`-ing there — changing directory is a session-level move, not implied by a resume request.

Compare current state against what was recorded. `Commit:` is the one in the latest `## Checkpoint` section:
```bash
git branch --show-current
git status --short
git stash list    # stashed work is not lost
# Only with a recorded `Commit:` hash
git merge-base --is-ancestor <commit> HEAD && echo ancestor || echo rewritten
git log --oneline <commit>..HEAD
git diff --stat <commit>    # commits and uncommitted changes
# Only without one: commits since the latest `## Checkpoint <timestamp>` heading (date-only heading: add 00:00)
git log --oneline --name-only --since='<YYYY-MM-DD HH:MM>'
```

A path in the recorded `Working tree:` list is expected to be dirty, but its content is unverified: read it against the Next Steps before you act on it.

Classify the difference before you stop:

- **Stop** for a different branch, rewritten history (the recorded commit is not an ancestor of `HEAD`), lost uncommitted work (now in neither the working tree, a commit nor a stash), a listed path that contradicts the Next Steps, or any change that touches files or premises of the Next Steps or Decisions.
- **No recorded commit:** stop on any observed difference in branch or working tree, or if the commits since the checkpoint touch files or premises of the Next Steps or Decisions. Always say in one line that the commit baseline is unverified, and that `git log --since` filters by commit date: a commit made before the checkpoint but pulled or merged in after it is not listed. Do not pick a diff base from dates or the reflog.
- **Otherwise, proceed** to step 4, and report any difference in one line. Examples: new commits on the recorded branch (by this or another session) that leave the Next Steps premises true, a fast-forward, unrelated untracked files.

On a stop, show what's recorded vs. what's actually there. Ask how to proceed with one recommended action and its consequence, so a plain "yes" accepts it. Do not resume Next Steps or treat Decisions as settled — a drifted premise can make the recorded next step wrong or destructive.

### 4. Resume

Summarize Task, State, Decisions, Next Steps, Blockers back to the user. Resume from the first Next Steps item. Treat Decisions as settled — don't re-litigate them without new information.

### 5. Keep it current

Append progress to the **same** entry (new `## Checkpoint <timestamp>` section) rather than creating a new one, so a later pickup of that slug (in Claude Code, `/pickup <slug>`) still finds one coherent file. When all Next Steps are done, set the entry's `status: done` — this excludes it from `search-kb.sh`'s default active-only listing (step 1's no-slug case) without deleting the record.
