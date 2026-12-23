#!/usr/bin/env bash
# Sourced by the installers. A link is only ours to replace when the root it points into passes this.
# kb/search-kb.sh alone is not enough: a private dotfiles repo can have one.
is_mnemosyne_root () {
  [[ -f "$1/kb/search-kb.sh" && -f "$1/adapters/claude/install.sh" ]] \
    && grep -q '"name"[[:space:]]*:[[:space:]]*"mnemosyne"' "$1/.claude-plugin/marketplace.json" 2>/dev/null
}
