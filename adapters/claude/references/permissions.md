# Claude Code Permissions Configuration

This document covers how to configure permissions in `settings.json` to auto-approve specific operations.

## When to Use Permissions Config

Use `permissions.allow` rules to:
- Auto-approve repetitive operations in specific workflows (PR reviews, builds, tests)
- Reduce permission prompts for trusted operations
- Scope permissions to specific repos/workspaces

**Don't use for:**
- One-off commands (just approve the prompt)
- Untrusted or potentially destructive operations

## Syntax

### Basic Structure

```json
{
  "permissions": {
    "allow": [
      "ToolName(specifier)"
    ],
    "deny": [
      "ToolName(specifier)"
    ],
    "ask": [
      "ToolName(specifier)"
    ],
    "defaultMode": "default"
  }
}
```

### Tool Patterns

**Bash commands:**
```json
"Bash(gh pr view *)"      // Allow all gh pr view commands
"Bash(npm test)"          // Exact match only
```

**File operations:**
```json
"Read(~/.config/example/**)"              // Home-relative directory tree
"Read(~/.example-token)"                  // Specific file
"Edit(//tmp/build-cache/**)"              // Absolute path (note the double slash)
```

A `file_path:` prefix inside `Read`, `Edit` or `Write` never matches anything. Claude Code warns about it at startup, and a deny written that way protects nothing. Write the path form directly: `~/path` for home-relative or `//abs/path` for absolute. A single leading `/` anchors at the settings source, not at the filesystem root. The live deny list in `settings.json` is the working example.

**Wildcards:**
- In file paths, `*` matches any characters within a path segment
- Use exact paths for security-critical operations
- Pattern matching uses standard glob syntax

## Scoping: Global vs Repo-Specific

### Global (`~/.claude/settings.json`)

**Use for:**
- Operations you trust everywhere
- Read-only commands (gh pr view, git log)
- User-specific preferences

**Example:**
```json
{
  "permissions": {
    "allow": [
      "Bash(git status *)",
      "Bash(git log *)",
      "Bash(gh pr view *)"
    ]
  }
}
```

### Repo-Specific (`<repo>/.claude/settings.json`)

**Use for:**
- Workflow-specific operations (PR reviews from one repo)
- Project-specific build/test commands
- Operations scoped to temp directories

**Example:**
```json
{
  "permissions": {
    "allow": [
      "Bash(gh repo clone *)"
    ]
  }
}
```

**Why repo-specific is better:**
- Permissions only apply when working from that workspace
- More restrictive (safer)
- Easier to audit per-project
- Can't accidentally trigger from wrong context

## Common Patterns

### PR Review Workflow

**Location:** `<workspace>/.claude/settings.json` (where you invoke PR reviews from)

```json
{
  "permissions": {
    "allow": [
      "Bash(gh pr view *)",
      "Bash(gh pr diff *)",
      "Bash(gh pr checks *)"
    ]
  }
}
```

### Build/Test Automation

**Location:** `<project>/.claude/settings.json`

```json
{
  "permissions": {
    "allow": [
      "Bash(./gradlew test *)",
      "Bash(./gradlew build *)",
      "Bash(mvn test *)",
      "Bash(npm test *)"
    ]
  }
}
```

### Safe Git Operations

**Location:** `~/.claude/settings.json` (global)

```json
{
  "permissions": {
    "allow": [
      "Bash(git status *)",
      "Bash(git log *)",
      "Bash(git diff *)",
      "Bash(git show *)",
      "Bash(git branch --list *)"
    ]
  }
}
```

## Permission Modes

### defaultMode Options

- `"default"` - Prompt for each operation (`claude -p` and the SDK use it by default)
- `"auto"` - A classifier reviews actions instead of prompting (terminal and VS Code sessions start in it from v2.1.283)
- `"dontAsk"` - Deny every call that would otherwise prompt
- `"acceptEdits"` - Auto-approve file edits and filesystem commands (`mkdir`, `touch`, `mv`, `cp`) in the working directories
- `"plan"` - Require plan approval before execution
- `"bypassPermissions"` - Skip permission system entirely (dangerous)

**Recommendation:** Use specific `allow` rules instead of `defaultMode: "bypassPermissions"`

## Debugging

**Check effective permissions:**
```bash
# View merged permissions from all sources
# (global + repo + local settings)
cat ~/.claude/settings.json | jq .permissions
cat <repo>/.claude/settings.json | jq .permissions
```

**Test a permission:**
1. Add the rule to settings.json
2. Try the operation (permission edits reload live) - should not prompt

**Common issues:**
- Pattern too specific (use `*` wildcards)
- Pattern too broad (creates security risk)
- Wrong tool name (use exact tool name from Claude Code)

## Security Best Practices

1. **Principle of least privilege:** Only allow what you need
2. **Scope to temp directories:** `/tmp/pr-review-*` not `/tmp/*`
3. **Use repo-specific over global:** Limits blast radius
4. **Avoid blanket wildcards:** `Bash(*)` is dangerous
5. **Review regularly:** Audit `.claude/settings.json` monthly
6. **Document why:** Add comments explaining each allow rule

## Skills and Permissions

A skill can pre-approve tools with the `allowed-tools` frontmatter field. The grant lasts for the turn that invokes the skill and clears at the next user message.

## References

- Official settings schema: `~/.claude/settings.json` (see validation errors for field names)
- Hook configuration: `~/.claude/references/hooks.md`
