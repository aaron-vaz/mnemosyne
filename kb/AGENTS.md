# KB layout and filing

Where a knowledge base entry goes. Entry format, search and hooks: [README.md](README.md) (in the mnemosyne repo, `kb/`).

## Layout

The two stores, `entries/` (public: published with this repo) and `private/`, have the same tree:

```
<store>/
  rules/                    feedback, user, reference, preference
  projects/<name>/          project, knowledge, plan
  archive/rules/            retired rules
  archive/projects/<name>/  retired project entries
```

## Filing

| Question | Answer |
|----------|--------|
| Which store? | `private/`, unless the entry is publishable: it names no employer, private product, internal host or private repo internals |
| Which folder? | by `type:`: `feedback`, `user`, `reference`, `preference` in `rules/`; `project`, `knowledge`, `plan` in `projects/<name>/` |
| Which `<name>`? | the repo's project. The private folder list and repo mapping are in `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/private/AGENTS.md`; a repo with no row goes to `general` and gets a row when it earns a folder |
| Which public folders? | `dotfiles` and `general` only |
| Folder missing? | `mkdir -p` it |
| Retiring an entry? | move the file to the same place under `archive/`; never rename it |
| Which template? | `TEMPLATE-feedback.md` for the `rules/` types, `TEMPLATE-plan.md` for `plan`, `TEMPLATE.md` for `project` and `knowledge` |

`archive/` is not deleted from and not searched by default (`search-kb.sh --include-archive` adds it). `kb-learn` upkeep moves a pruned entry, or the retired side of a merge, to `<store>/archive/<same rel>` after you accept it; it keeps the file and the slug. Semantic detection for upkeep uses `kb_semantic.py similar` (nearest neighbours of each entry's vector and of a list of queries, as JSON); see [learn/AGENTS.md](learn/AGENTS.md).

Machines stay current through `kb/mnemosyne sync` (session start, at most every 30 minutes): it fast-forwards the clone and the private store, commits changed private entry files as `chore(kb): sync entries` and pushes them. A diverged private store is merged when only entry files changed and the merge is clean; the sync aborts any conflict and never rebases, resets or forces. It never commits or merges the public clone. Only the entry paths above are committed. Runbook: [../docs/runbooks.md#keep-the-kb-in-sync-across-machines](../docs/runbooks.md#keep-the-kb-in-sync-across-machines).

Slugs (file name minus `.md`) are unique across both stores, archive included: `--full` and `[[links]]` resolve by slug, not by path.

## What is read as an entry

Only `*.md` directly in a store, in `rules/`, in `projects/<name>/` and in the same places under `archive/`. Other folders (`sources/`, anything deeper such as an entry's companion files), hidden names, `AGENTS.md` and `README.md` are never entries. A file left at the top of a store is still found, but is unfiled. `type: plan` entries are hidden from search unless `--include-plans` or `--type plan` is given.

## Check

`${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/kb/audit-kb.sh [--no-private|--only-private]` is a dry run. It exits 1 for `MISSING METADATA` (name, type or description empty) and `DUPLICATE SLUG`. It only warns for `LONG DESCRIPTION` (over 300 characters), `INVALID CRITICAL`, `NESTED SCHEMA`, `UNTAGGED`, `UNFILED`, `MISFILED`, `STALE`, `PRUNE CANDIDATE`, mandatory context over budget and, for `type: plan`, `OVERSIZED plan` (over `PLAN_MAX_BYTES`, default 40960), `NO RESUME BLOCK` and `UNPARSEABLE PHASE` (a `phase:` value `write-resume-block.sh` would refuse; the line is optional). Evergreen types never expire. `--feedback-dupes` instead lists active `feedback`, `user`, `reference` and `preference` entries sharing 2 or more tags as merge candidates, and exits 0. Expiring, pruning, merging duplicates and reindexing: [runbook](../docs/runbooks.md#audit-and-prune-the-kb). Search flags: [README.md](README.md) ("Search"); reading a large entry in parts and resuming: [../docs/runbooks.md#read-and-resume-kb-entries](../docs/runbooks.md#read-and-resume-kb-entries). Update a plan's `## Resume point` block with `write-resume-block.sh` ([README.md](README.md), "Resume point"), not by hand. Past session transcripts are a separate tool: [learn/AGENTS.md](learn/AGENTS.md).
