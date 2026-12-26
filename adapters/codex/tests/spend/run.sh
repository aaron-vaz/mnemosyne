#!/usr/bin/env bash
set -euo pipefail
HERE=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=../../find-python.sh
source "$HERE/../../find-python.sh"
PYTHON=$(codex_python) || { echo "FAIL no Python with tomllib"; exit 1; }
PYTHON=$("$PYTHON" -I -c 'import sys; print(sys.executable)')

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
export HOME="$TMP/home"
mkdir -p "$HOME"
unset CODEX_HOME XDG_STATE_HOME MNEMOSYNE_CODEX_STATE MNEMOSYNE_HOME

if "$PYTHON" -I -B "$HERE/test_monthly_spend.py"; then
  echo "PASS monthly-spend unit tests"
  echo "spend: 1 passed, 0 failed"
else
  echo "FAIL monthly-spend unit tests"
  echo "spend: 0 passed, 1 failed"
  exit 1
fi
