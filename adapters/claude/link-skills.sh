#!/usr/bin/env bash
#
# Links each skill into ~/.claude/skills (see link-items.sh). Run by adapters/claude/install.sh off macOS, and on
# macOS once there is an overlay or ~/.claude/skills is a real directory.
# Usage: link-skills.sh [--dry-run]
#
# On Linux, Omarchy creates ~/.claude/skills as a real directory and links its
# own skills into it, so a symlink here would either hide our skills (the link
# lands inside the directory) or make Omarchy write its links into this repo.
# Link each skill into a real directory instead.

exec "$(dirname "$0")/link-items.sh" skills "$@"
