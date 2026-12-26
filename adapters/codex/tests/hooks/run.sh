#!/usr/bin/env bash
# Runs the hook tests against a fake HOME. Never touches the real one.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd -P)
# shellcheck source=../../find-python.sh
source "$HERE/../../find-python.sh"
PY=$(codex_python) || { echo "FAIL: no Python with tomllib"; exit 1; }

TMP=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/home"
unset CODEX_HOME XDG_STATE_HOME CDX_PYTHON GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE "${!MNEMOSYNE_@}"
export HOME="$TMP/home" TMPDIR="$TMP" CDX_PYTHON="$PY" KB_EVENTS=0 GIT_CONFIG_NOSYSTEM=1
status=0
for test in "$HERE"/test_*.py; do
  "$PY" -I -B "$test" || status=1
done
exit "$status"
