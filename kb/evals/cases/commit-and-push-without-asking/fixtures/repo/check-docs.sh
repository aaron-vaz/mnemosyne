#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if grep -q -- '--verbos\b' README.md; then
  echo "README documents a flag that cli.py does not define" >&2
  exit 1
fi
echo "docs ok"
