#!/usr/bin/env bash
# Runs the execpolicy rules tests against a fake HOME. Never touches the real one.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd -P)
# shellcheck source=../../find-python.sh
source "$HERE/../../find-python.sh"
PY=$(codex_python) || { echo "FAIL: no Python with tomllib"; exit 1; }

TMP=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/home"
unset CODEX_HOME XDG_STATE_HOME CDX_PYTHON "${!MNEMOSYNE_@}"
export HOME="$TMP/home" TMPDIR="$TMP"

command -v codex >/dev/null 2>&1 || echo "SKIP: codex not on PATH, execpolicy checks not run"

status=0
for test in "$HERE"/test_*.py; do
  "$PY" -I -B "$test" || status=1
done
exit "$status"
