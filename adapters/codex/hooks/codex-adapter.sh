#!/usr/bin/env bash
# Launcher for codex-adapter.py: codex-adapter.sh [--python PATH] <adapter options> -- <hook command...>
# With no Python it fails open (exit 0) so a missing interpreter cannot wedge every tool call, except
# for --fail-closed guards, which exit 2 when the call passes their --if-bash filter.
set -uo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# The interpreter that built the hooks: PATH here can lack the one the installer found.
BUILT=""
if [[ "${1:-}" == --python && $# -ge 2 ]]; then
  BUILT="$2"
  shift 2
fi

PY=""
for cand in "$BUILT" "${CDX_PYTHON:-}" python3 python3.14 python3.13 python3.12 python3.11; do
  [[ -n "$cand" ]] || continue
  # stdin is the hook payload: the probe must not read it.
  if "$cand" -I -c 'import sys; sys.exit(sys.version_info < (3, 9))' </dev/null >/dev/null 2>&1; then
    PY="$cand"
    break
  fi
done
[[ -z "$PY" ]] || exec "$PY" -I -B "$DIR/codex-adapter.py" "$@"

# False only when the filter certainly does not match. It reads raw JSON, so escapes that hide a
# word boundary or a slash are undone, and a unicode escape counts as a match.
may_match() {
  local payload bs='\' slash=/ escaped
  escaped="$bs/"
  payload="$(cat)" || return 0
  [[ "$payload" != *"$bs"u* ]] || return 0
  payload="${payload//"$bs"n/ }"
  payload="${payload//"$bs"t/ }"
  payload="${payload//"$bs"r/ }"
  # bash 3.2 reads a literal slash inside the expansion wrongly, so both sides are variables.
  payload="${payload//"$escaped"/$slash}"
  printf '%s' "$payload" | grep -qE -- "$1"
  [[ $? -ne 1 ]]
}

guard=0
filter=""
while [[ $# -gt 0 && "$1" != -- ]]; do
  [[ "$1" != --fail-closed ]] || guard=1
  if [[ "$1" == --if-bash && $# -ge 2 ]]; then
    filter="$2"
    shift
  fi
  shift
done
if [[ "$guard" -eq 1 ]] && { [[ -z "$filter" ]] || may_match "$filter"; }; then
  echo "codex-adapter: no python 3.9+ found; blocking guard hook" >&2
  exit 2
fi
echo "codex-adapter: no python 3.9+ found; hook skipped" >&2
exit 0
