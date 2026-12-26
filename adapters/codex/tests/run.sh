#!/usr/bin/env bash
# Runs every tests/<unit>/run.sh and reports each.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd -P)
PASS=0
FAIL=0
for suite in "$HERE"/*/run.sh; do
  [[ -f "$suite" ]] || continue
  unit="${suite%/run.sh}"
  if bash "$suite"; then
    PASS=$((PASS + 1))
    echo "PASS: ${unit##*/}"
  else
    FAIL=$((FAIL + 1))
    echo "FAIL: ${unit##*/}"
  fi
done
echo "suites: $PASS passed, $FAIL failed"
((FAIL == 0 && PASS > 0))
