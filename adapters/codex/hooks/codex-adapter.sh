#!/usr/bin/env bash
# Launcher for codex-adapter.py. With no Python it fails open (exit 0) so a missing interpreter
# cannot wedge every tool call, except for --fail-closed guards, which exit 2.
set -uo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY=""
for cand in "${CDX_PYTHON:-}" "$(command -v python3 || true)"; do
  [[ -n "$cand" ]] || continue
  # stdin is the hook payload: the probe must not read it.
  if "$cand" -I -c 'import sys; sys.exit(sys.version_info < (3, 9))' </dev/null >/dev/null 2>&1; then
    PY="$cand"
    break
  fi
done
if [[ -z "$PY" ]]; then
  for arg in "$@"; do
    [[ "$arg" == -- ]] && break
    [[ "$arg" == --fail-closed ]] && { echo "codex-adapter: no python 3.9+ found; blocking guard hook" >&2; exit 2; }
  done
  echo "codex-adapter: no python 3.9+ found; hook skipped" >&2
  exit 0
fi
exec "$PY" -I -B "$DIR/codex-adapter.py" "$@"
