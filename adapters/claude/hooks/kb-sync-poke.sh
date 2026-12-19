#!/bin/bash
# SessionStart (startup|resume): start `mnemosyne sync` detached so every machine pulls the KB and pushes the private
# store. The interval, the lock and all decisions live in kb/health/sync.py; this hook only launches it and never
# prints. Never blocks startup: ALWAYS exits 0, and every failure just drops the run.
set +e

# A hook that fires inside the reviewer child must not sync (set but empty counts as set).
[[ -z "${KB_LEARN_CHILD+x}" ]] || exit 0
[[ "${MNEMOSYNE_SYNC:-}" != "off" ]] || exit 0

# Root: MNEMOSYNE_HOME when it names a clone, else the clone this script lives in.
MNEMOSYNE_ROOT="${MNEMOSYNE_HOME:-}"
[[ -f "$MNEMOSYNE_ROOT/kb/mnemosyne" ]] || MNEMOSYNE_ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
MNEMOSYNE_CLI="$MNEMOSYNE_ROOT/kb/mnemosyne"
[[ -f "$MNEMOSYNE_CLI" && -x "$MNEMOSYNE_CLI" ]] || exit 0

# Drain stdin, so the writer never sees a closed pipe.
[[ -t 0 ]] || cat >/dev/null 2>&1

# Detached: its own stdio, its own session when a tool can make one, SIGHUP ignored (an ignore survives exec),
# not waited for. perl first: it ships with macOS and Linux, and a bare python3 on a Mac without the developer
# tools opens an installer.
if command -v perl >/dev/null 2>&1; then
  new_session=(perl -e 'use POSIX (); POSIX::setsid(); exec @ARGV or exit 127' --)
elif command -v python3 >/dev/null 2>&1; then
  new_session=(python3 -c 'import os, sys
try:
    os.setsid()
except OSError:
    pass
os.execv(sys.argv[1], sys.argv[1:])')
else
  new_session=()
fi
(
  trap '' HUP
  exec "${new_session[@]}" "$MNEMOSYNE_CLI" sync </dev/null >/dev/null 2>&1
) >/dev/null 2>&1 &
disown 2>/dev/null
exit 0
