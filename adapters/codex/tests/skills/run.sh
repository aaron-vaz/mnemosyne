#!/usr/bin/env bash
# Runs the skills builder tests against a fake HOME. Never touches the real one.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd -P)
# shellcheck source=../../find-python.sh
source "$HERE/../../find-python.sh"
PY=$(codex_python) || { echo "FAIL: no Python with tomllib"; exit 1; }

TMP=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/home"
unset CODEX_HOME XDG_STATE_HOME CDX_PYTHON "${!MNEMOSYNE_@}" "${!GIT_@}" SKILLS_BUDGET_TOKENS
export GIT_CONFIG_NOSYSTEM=1 HOME="$TMP/home" TMPDIR="$TMP"
status=0
for test in "$HERE"/test_*.py; do
  "$PY" -I -B "$test" || status=1
done
exit "$status"
