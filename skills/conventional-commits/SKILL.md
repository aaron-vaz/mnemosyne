---
name: conventional-commits
description: Use when committing code changes that need semantic versioning.
---

# Conventional Commits

Commit message format determines version bumps.

## Format
```
<type>(<optional scope>): <description>

[optional body]

[optional footer]
```

## Types and Version Bumps

| Type | Version Bump | Use For |
|------|--------------|---------|
| `fix:` | Patch (0.0.X) | Bug fixes |
| `feat:` | Minor (0.X.0) | New features |
| `BREAKING CHANGE:` | Major (X.0.0) | Breaking changes (in footer) |

## Other Types (no release)
- `docs:` - Documentation only
- `style:` - Formatting, whitespace
- `refactor:` - Code change that neither fixes nor adds
- `perf:` - Performance improvement
- `test:` - Adding or fixing tests
- `chore:` - Build process, dependencies
- `ci:` - CI configuration

- **Always `git add` before `git commit`** - check `git status` first; commits fail silently with "Changes not staged for commit" if files aren't staged. This has been a recurring issue.

## Branches
The "Git" section of `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/global/AGENTS.md` owns the branch rule, including when a direct commit to the default branch is allowed. Check it before you commit on master/main.
