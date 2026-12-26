#!/usr/bin/env bash
# Codex appends a JSON payload as the last argument; it is ignored.
HERE=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
"$HERE/../claude/scripts/notify.sh" 'Codex' '' 'Waiting for input' '' 'codex-idle' 'Glass' >/dev/null 2>&1 || true
exit 0
