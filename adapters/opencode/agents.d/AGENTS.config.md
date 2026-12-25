# Configuration Reference

## CONFIGURATION STRUCTURE

```
~/.config/opencode/
├── AGENTS.md                    # Global instructions (this file)
├── agents.d/                    # Referenced modules
│   ├── AGENTS.agents.md         # Agent/model configuration
│   ├── AGENTS.skills.md         # Custom skills reference
│   ├── AGENTS.workflows.md      # Build/test/git/debug workflows
│   ├── AGENTS.conventions.md    # Patterns and anti-patterns
│   └── AGENTS.config.md         # This file - config setup
├── settings.json                # OpenCode settings
├── opencode.json                # Your own config (not linked)
├── opencode.jsonc               # npm plugin list, plan/review deny rules
├── plugins/mnemosyne/           # Agents, default model, MCP
├── skills/                      # Custom skills directory
│   ├── agents-md-validator/
│   ├── find-skills/
│   ├── jvm/
│   ├── kotlin-review/
│   └── self-review/
├── snippet/                     # Code snippets
└── learnings/                   # Learnings file
```

## MNEMOSYNE & SYMLINKS

**All configuration is managed via symlinks to a git repo:**

| Config | Location | Symlink Target |
|--------|----------|----------------|
| OpenCode instructions | `~/.config/opencode/AGENTS.md` | `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/adapters/opencode/AGENTS.md` |
| OpenCode skills | `~/.config/opencode/skills` | `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/adapters/opencode/skills` |
| OpenCode plugin | `~/.config/opencode/plugins/mnemosyne` | `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/adapters/opencode/plugin` |
| npm plugin list, deny rules | `~/.config/opencode/opencode.jsonc` | `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/adapters/opencode/opencode.jsonc` |

A real `~/.config/opencode/skills` directory gets one link per skill instead.

**mnemosyne repo:** `${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}` (OpenCode config in `adapters/opencode`). `install.sh` links individual files and the `plugins/mnemosyne`, `skills`, `snippet` and `learnings` directories; `~/.config/opencode` itself is a real directory.

## SETUP (ONE-TIME)

```bash
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/install.sh
```

## UPDATE WORKFLOW

```bash
# All edits happen in the mnemosyne repo, not symlinks
cd ${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/adapters/opencode

# Edit AGENTS.md or other files
vim AGENTS.md

# Commit and push changes
git add -A
git commit -m "config: describe change"
git push

# Changes are immediately reflected via symlinks
```

## PLUGIN CONFIGURATION

### opencode.jsonc

```json
{
  "$schema": "https://opencode.ai/config.json",
  "plugins": ["cc-safety-net", "envsitter-guard", "opencode-notify"],
  "agents": {
    "plan": {
      "permissions": [
        { "action": "edit", "resource": "*", "effect": "deny" },
        { "action": "shell", "resource": "*", "effect": "deny" }
      ]
    },
    "review": {
      "permissions": [
        { "action": "edit", "resource": "*", "effect": "deny" },
        { "action": "shell", "resource": "*", "effect": "deny" },
        { "action": "subagent", "resource": "*", "effect": "deny" },
        { "action": "webfetch", "resource": "*", "effect": "deny" },
        { "action": "todowrite", "resource": "*", "effect": "deny" }
      ]
    }
  }
}
```

The mnemosyne plugin (`plugins/mnemosyne`) sets agents, the default model and MCP: see `adapters/opencode/README.md`.

## COMMANDS REFERENCE

```bash
# Install/update symlinks
${MNEMOSYNE_HOME:-$HOME/.config/mnemosyne/home}/install.sh

# OpenCode commands
opencode -s                    # Start with session
opencode --list-sessions      # List sessions
opencode --new-session        # New session
opencode --kill-server        # Kill server

# Git worktrees
git worktree add -b <branch> .worktrees/<name> <base>
git worktree list
git worktree remove <path>
```

## TROUBLESHOOTING

| Issue | Solution |
|-------|----------|
| Symlink broken | Re-run `install.sh` |
| Config not loading | Check symlink with `ls -la ~/.config/opencode` |
| Skills not found | Verify `~/.config/opencode/skills/` exists |
| Wrong model used | Check your `opencode.json`, then `plugin/index.js` |

## FILES TO EDIT

| What to Change | File |
|----------------|------|
| Global instructions | `AGENTS.md` |
| Agent/model config | `plugin/index.js` |
| npm plugin list, deny rules | `opencode.jsonc` |
| OpenCode settings | `settings.json` |
| Add custom skill | `skills/<name>/SKILL.md` |