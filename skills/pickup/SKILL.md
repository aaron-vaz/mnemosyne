---
name: pickup
description: Resume session state saved by the checkpoint skill. Use when the user asks to resume a checkpoint. Pass the slug printed at checkpoint time (in Claude Code, e.g. "/pickup checkpoint-myrepo-auth-refactor"). With no slug, lists active checkpoints to choose from.
---

# Pickup

Restore state from a `checkpoint` skill KB entry and resume work.

## Workflow

### 1. No slug given

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --tag checkpoint --include-plans --brief
```
(`--status active` is the default filter — done checkpoints are excluded automatically.) List results (date, slug, description), ask the user which to resume.

### 2. Load the entry

Given a slug, read the current state first, then only as much of the entry as you need:

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh <slug> --all --section "Resume point"
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh <slug> --all --outline    # size, and each "## " heading with its line number
```

- Small entry (the outline header shows under 40KB): `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh <slug> --all --full`.
- Large entry: `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh <slug> --all --section "Checkpoint <timestamp>"`, with the last `## Checkpoint` heading from the outline; `--head N` gives the opening lines.
- `No entry has a section matching 'Resume point'.` means the entry has no resume block. It is not a miss.

Given a ticket id or words instead of a slug:

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh --resume <ticket>                        # matches type: plan entries only
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/search-kb.sh <ticket> --all --include-plans --brief   # when --resume matches no plan
```

`--resume` matches substrings (`ABC-1` also returns `ABC-12`), and the fallback also returns entries that only mention the ticket, so check the ticket id of a result before you use it. `no match for "<ticket>" - listing all entries` on stderr means nothing was found: the rows listed with it are not results.

A slug is a miss (entry moved or renamed) only when the output is that of an unknown slug: `no match for "<slug>" - listing all entries` on stderr, or `===` headers that name other entries. Then find the file in both stores and read the path it prints. The pattern also matches a partial/fragment slug. The `grep`s keep only live entries (store top, `rules/`, `projects/<name>/`):
```bash
find -L ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/entries -name '.git' -prune -o -type f -name "*<slug>*.md" -print |
  grep -E '/kb/(private|entries)/((rules|projects/[^./][^/]*)/)?[^./][^/]*\.md$' |
  grep -vE '/(AGENTS|README)\.md$'
```

### 3. Verify before touching anything

The recorded state is in the latest `## Checkpoint` section and in the resume block. With no checkpoint section, use the block's `worktree:`, `branch:`, `commit:`, `updated:`, `blocked-on:` and `next:` for `Repo:`, `Branch:`, `Commit:`, the checkpoint time, Blockers and Next Steps. When both exist and differ, the newer one wins (the block's `updated:` against the heading's timestamp). `pr:` lines are only in the block.

Read the entry's `Repo:` path. If it differs from CWD, confirm with the user before `cd`-ing there — changing directory is a session-level move, not implied by a resume request.

If the recorded path no longer exists, it is a stop (below): run no git comparison from another checkout in its place, but still check the PR from any checkout of the same repo. Otherwise compare current state against what was recorded:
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

For each recorded `pr:` line, from the repo it names (default `Repo:`, or another checkout of that repo if the path is gone):
```bash
gh pr view <N> --json state,isDraft,headRefOid,mergedAt
```
A merged or closed PR, a moved head or a missing worktree is drift: say which recorded lines are now wrong. If `gh` is absent or fails, say the PR state is unverified and go on; that alone is not drift.

A path in the recorded `Working tree:` list is expected to be dirty, but its content is unverified: read it against the Next Steps before you act on it.

Classify the difference before you stop:

- **Stop** for a different branch, rewritten history (the recorded commit is not an ancestor of `HEAD`), lost uncommitted work (now in neither the working tree, a commit nor a stash), a listed path that contradicts the Next Steps, a recorded worktree that is gone, a PR now merged or closed that was not recorded so, a PR head that was rewritten (fetch the new head to compare; stop if you cannot), or any change that touches files or premises of the Next Steps or Decisions.
- **No recorded commit:** stop on any observed difference in branch or working tree, or if the commits since the checkpoint touch files or premises of the Next Steps or Decisions. Always say in one line that the commit baseline is unverified, and that `git log --since` filters by commit date: a commit made before the checkpoint but pulled or merged in after it is not listed. Do not pick a diff base from dates or the reflog.
- **Otherwise, proceed** to step 4, and report any difference in one line. Examples: new commits on the recorded branch (by this or another session) that leave the Next Steps premises true, a fast-forward, a PR head moved forward in the same way, a draft marked ready, unrelated untracked files.

On a stop, show what's recorded vs. what's actually there. Ask how to proceed with one recommended action and its consequence, so a plain "yes" accepts it. Do not resume Next Steps or treat Decisions as settled — a drifted premise can make the recorded next step wrong or destructive.

### 4. Resume

Summarize Task, State, Decisions, Next Steps, Blockers back to the user. Resume from the first Next Steps (or `next:`) item of the newer record. Treat Decisions as settled — don't re-litigate them without new information.

### 5. Keep it current

Append progress to the **same** entry (new `## Checkpoint <timestamp>` section, then the resume point as in the checkpoint skill) rather than creating a new one, so a later pickup of that slug (in Claude Code, `/pickup <slug>`) still finds one coherent file. When all Next Steps are done, write a final resume block with `phase: done` and `next: none` (carrying over the lines that still hold), then set the entry's `status: done` — this excludes it from `search-kb.sh`'s default active-only listing (step 1's no-slug case) without deleting the record.
