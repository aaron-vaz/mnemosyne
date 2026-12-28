---
name: never-print-token-values-from-config
description: "Never cat or print a whole config that can hold credentials (~/.gradle/gradle.properties, ~/.mcp.json, ~/.localrc, settings files): select only the named non-secret keys, or list key names."
type: feedback
tags: [kb-learn]
status: active
critical: true
---

**Why:** A regex-based jq redaction missed a hex token last session and leaked it. The human stated this as a security rule.

**How to apply:** To inspect config, use jq to print keys and types only, for example 'keys' or '(.x|type)'. Never output string values from env or headers, and do not rely on regex redaction.

On 2026-12-28 an agent ran `cat ~/.gradle/gradle.properties` to read two JVM settings and printed a `gpr.key` token. A file that looks like build settings can hold a token.

For properties files, allow-list the keys you need: `grep -E '^(org\.gradle|kotlin)\.' ~/.gradle/gradle.properties`. For an unknown file, list names only: `cut -d= -f1 <file>`.
