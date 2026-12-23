#!/bin/bash
# PostToolUse(Edit|Write): a live KB entry whose description is over the audit's
# limit exits 2, so the writer shortens it now instead of at the next audit. The
# write has already happened; stderr only tells the agent to fix it.
#
# Silent exit 0 for everything else, and on any failure: missing jq or Python
# >= 3.9, unparsable entry, malformed stdin. Writes through Bash are not seen.
set +e
command -v jq &>/dev/null || exit 0

PARSED="$(jq -r '((.tool_name // "") | tostring | gsub("\n"; " ")),
                 ((.tool_input.file_path // "") | tostring | gsub("\n"; " "))' 2>/dev/null)"
{ IFS= read -r TOOL; IFS= read -r FILE; } <<< "$PARSED"
[[ "$TOOL" == "Edit" || "$TOOL" == "Write" ]] || exit 0
[[ "$FILE" == *.md ]] || exit 0

# Root: MNEMOSYNE_HOME when it names a clone, else the clone this script lives in.
MNEMOSYNE_ROOT="${MNEMOSYNE_HOME:-}"
[[ -f "$MNEMOSYNE_ROOT/kb/search-kb.sh" ]] || MNEMOSYNE_ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
KB_DIR="${KB_ROOT:-$MNEMOSYNE_ROOT/kb}"
PY="${KB_HOOK_PYTHON:-python3}"

# The audit owns the limit.
LIMIT="$(sed -n 's/^MAX_DESC_CHARS=\([0-9][0-9]*\)$/\1/p' "$KB_DIR/audit-kb.sh" 2>/dev/null)"
[[ "$LIMIT" =~ ^[0-9]+$ ]] || exit 0

# Prints the length only when the file is a live entry over the limit. The exit
# code is ignored: Python's own failures also exit 2.
LENGTH="$("$PY" -I -B -c '
import os, sys
if sys.version_info < (3, 9):
    sys.exit()
path, kb, limit = sys.argv[1], sys.argv[2], int(sys.argv[3])
sys.path.insert(0, kb)
import kbentry
name = os.path.basename(path)
if name.startswith((".", "TEMPLATE")) or name in kbentry.EXCLUDED_NAMES:
    sys.exit()
# Real paths: the clone is also reached through a symlink, and the private store may be one.
path = os.path.realpath(path)
stores = (os.path.join(kb, "entries"), os.environ.get("KB_PRIVATE_DIR") or os.path.join(kb, "private"))
folders = {os.path.realpath(folder) for store in stores for folder in kbentry.store_dirs(store, False)}
if os.path.dirname(path) not in folders:
    sys.exit()
length = len(kbentry.parse_entry(path).description)
if length > limit:
    print(length)
' "$FILE" "$KB_DIR" "$LIMIT" 2>/dev/null </dev/null)"
[[ "$LENGTH" =~ ^[0-9]+$ ]] || exit 0

echo "$FILE: description is $LENGTH characters, the limit is $LIMIT. Shorten the description now." >&2
exit 2
