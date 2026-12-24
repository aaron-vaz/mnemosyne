#!/usr/bin/env bash
# test-search-kb.sh — smoke tests for search-kb.sh.
# Copies the script into a temp KB with fixture entries/ and private/, so
# the real KB, its index files and its usage.log are never touched.
# Usage: bash test-search-kb.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# The script reads these from the environment; a shell that exports them would
# point the test at the real private store or usage log.
unset KB_PRIVATE_DIR KB_USAGE_LOG KB_CACHE_DIR KB_SEMANTIC_PYTHON KB_SEMANTIC_HOME
unset KB_EVENT_ACTOR KB_SESSION_ID KB_LEARN_CHILD CLAUDECODE KB_EVENTS_TS KB_EVENTS
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR
export GIT_CONFIG_GLOBAL=/dev/null

command -v sqlite3 >/dev/null || { echo "sqlite3 is required" >&2; exit 1; }

WORK=$(mktemp -d)
# The events log lives outside $WORK: the writer refuses a log inside the copied kb's parent.
EVDIR=$(mktemp -d)
trap 'chmod -R u+w "$WORK" 2>/dev/null; rm -rf "$WORK" "$EVDIR"' EXIT
export KB_EVENTS_LOG="$EVDIR/events.log"
mkdir -p "$WORK/home" "$WORK/tmp"
export HOME="$WORK/home" TMPDIR="$WORK/tmp" XDG_STATE_HOME="$WORK/home/state" GIT_CEILING_DIRECTORIES="$WORK"
KB="$WORK/kb"
mkdir -p "$KB/entries" "$KB/private"
cp "$SCRIPT_DIR/search-kb.sh" "$SCRIPT_DIR/kb-events.sh" "$KB/"
export KB_USAGE_LOG="$WORK/usage.log"
SEARCH="$KB/search-kb.sh"

# write_entry DIR SLUG TYPE STATUS TAGS DESCRIPTION BODY
# DIR may contain subfolders.
write_entry() {
  mkdir -p "$KB/$1"
  printf -- '---\nname: %s\ndescription: %s\ntype: %s\ndate: 2026-01-02\nproject: demo\ntags: [%s]\nstatus: %s\n---\n\n%s\n' \
    "$2" "$6" "$3" "$5" "$4" "$7" > "$KB/$1/$2.md"
}

write_entry entries alpha-testing-guide feedback active "testing, workflow" \
  "How to write fast unit tests." \
  "## Context
Writing unit tests for services keeps regressions out.

## Rules
Run the suite before every commit."
write_entry entries beta-deploy-pipeline project active "deploy" \
  "Deployment pipeline overview." \
  "## Steps
The kubernetes rollout waits for health checks."
write_entry entries retired-note project superseded "old" \
  "A superseded note about kubernetes." \
  "## Notes
Old material."
write_entry private gamma-signup-flow project active "workflow, auth" \
  "Signup flow notes." \
  "## Context
The confirmation email must be verified before first login."
write_entry entries/archive/projects/demo epsilon-archived-public project done "legacy" \
  "An archived public entry." \
  "## Notes
The zeppelin dirigible prototype was cancelled."
write_entry private/archive/projects/demo zeta-archived-private project done "infra" \
  "Archived private decision." \
  "## Decision
Fargate was chosen over bare instances."

# Some real private entries open with a banner line before the frontmatter.
{
  echo "<!-- PRIVATE KB ENTRY - do not paste into public or external content -->"
  cat "$KB/private/gamma-signup-flow.md"
} > "$KB/private/theta-banner-first.md"
sed -i.bak 's/^name: gamma-signup-flow/name: theta-banner-first/; s/^description: .*/description: Banner first entry./; s/must be verified/pelican banner words/' "$KB/private/theta-banner-first.md"
rm -f "$KB/private/theta-banner-first.md.bak"

FAILURES=0
TESTS=0

pass() { TESTS=$((TESTS + 1)); echo "ok   $1"; }
fail() { TESTS=$((TESTS + 1)); FAILURES=$((FAILURES + 1)); echo "FAIL $1"; echo "     $2"; }

# assert_contains NAME HAYSTACK NEEDLE
assert_contains() {
  if [[ "$2" == *"$3"* ]]; then pass "$1"; else fail "$1" "expected to contain: $3 | got: $2"; fi
}
# assert_not_contains NAME HAYSTACK NEEDLE
assert_not_contains() {
  if [[ "$2" != *"$3"* ]]; then pass "$1"; else fail "$1" "expected NOT to contain: $3 | got: $2"; fi
}
# assert_equals NAME EXPECTED ACTUAL
assert_equals() {
  if [[ "$2" == "$3" ]]; then pass "$1"; else fail "$1" "expected: $2 | got: $3"; fi
}
# First slug of a brief listing: the second " | "-separated field.
first_slug() { head -1 | awk -F' [|] ' '{ print $2 }'; }

# OR matching: one matching term is enough, the nonsense term is ignored.
out=$("$SEARCH" "kubernetes banana" --brief)
assert_contains "or: one of two terms matches" "$out" "beta-deploy-pipeline"
assert_equals "or: best match ranks first" "beta-deploy-pipeline" "$(echo "$out" | first_slug)"

# Stemming: "tests" in the body matches the query "test".
out=$("$SEARCH" "test" --brief)
assert_contains "stemming: test finds tests" "$out" "alpha-testing-guide"

# Name/description weigh more than body text, and slug words are searchable.
out=$("$SEARCH" "signup" --brief)
assert_equals "slug tokens are searchable" "gamma-signup-flow" "$(echo "$out" | first_slug)"

# --exact: literal AND, no stemming, no fallback listing.
out=$("$SEARCH" --exact "kubernetes banana" --brief 2>&1)
assert_equals "exact: all terms must match" "" "$out"
out=$("$SEARCH" --exact "kubernetes rollout" --brief)
assert_contains "exact: AND of present terms" "$out" "beta-deploy-pipeline"
out=$("$SEARCH" --exact "test" --brief --limit 1)
assert_contains "exact: --limit caps" "$out" "alpha-testing-guide"

# Frontmatter after a leading banner line is still parsed (fields feed the filters).
out=$("$SEARCH" "pelican" --only-private --type project --brief)
assert_contains "frontmatter after banner line" "$out" "| theta-banner-first | [workflow, auth] | Banner first entry."

# Archive: invisible without the flag, marked with it.
out=$("$SEARCH" "zeppelin" --brief 2>/dev/null)
assert_not_contains "archive: hidden by default" "$out" "epsilon-archived-public"
out=$("$SEARCH" "zeppelin" --include-archive --brief)
assert_contains "archive: found with flag" "$out" "epsilon-archived-public [archived]"
assert_equals "archive: status filter does not hide done entries" "epsilon-archived-public [archived]" "$(echo "$out" | first_slug)"
out=$("$SEARCH" "fargate" --include-archive --brief)
assert_equals "archive: private marker" "*" "$(echo "$out" | head -1 | cut -c1)"
assert_contains "archive: private row is tagged" "$out" "zeta-archived-private [archived]"
out=$("$SEARCH" "fargate" --include-archive --no-private --brief 2>/dev/null)
assert_not_contains "archive: --no-private hides archived private" "$out" "zeta-archived-private"
out=$("$SEARCH" "fargate" --include-archive --only-private --brief)
assert_contains "archive: --only-private keeps archived private" "$out" "zeta-archived-private"
out=$("$SEARCH" "fargate" --include-archive --full)
assert_contains "archive: --full prints the PRIVATE banner" "$out" "PRIVATE KB ENTRY"
assert_contains "archive: --full resolves the archive path" "$out" "Fargate was chosen"
out=$("$SEARCH" "fargate" --include-archive --section Decision)
assert_contains "archive: --section resolves the archive path" "$out" "=== zeta-archived-private ==="

# Fallback: stderr line, brief listing of every active entry, exit 0.
set +e
err=$("$SEARCH" "zzzqqq nonsense" --brief 2>&1 >/dev/null)
code=$?
set -e
assert_equals "fallback: exit 0" "0" "$code"
assert_equals "fallback: stderr line" 'no match for "zzzqqq nonsense" - listing all entries' "$err"
out=$("$SEARCH" "zzzqqq nonsense" --brief 2>/dev/null)
assert_equals "fallback: lists all active live entries" "4" "$(echo "$out" | wc -l | tr -d ' ')"
assert_not_contains "fallback: skips superseded entries" "$out" "retired-note"
out=$("$SEARCH" "zzzqqq nonsense" --full 2>/dev/null)
assert_not_contains "fallback: --full is forced to brief" "$out" "name: alpha-testing-guide"

# Weird input must not reach FTS5 as syntax.
set +e
out=$("$SEARCH" 'a-b "c" d:e * (f) AND NOT ^ x*' --brief 2>&1)
code=$?
set -e
assert_equals "weird input: exit 0" "0" "$code"
assert_not_contains "weird input: no sqlite error" "$out" "Error"
set +e
out=$("$SEARCH" '"' --brief 2>&1)
code=$?
set -e
assert_equals "token-less query: exit 0" "0" "$code"

# Filters still apply to ranked results.
out=$("$SEARCH" "context" --tag workflow --brief)
assert_contains "filter: --tag keeps tagged" "$out" "alpha-testing-guide"
assert_not_contains "filter: --tag drops untagged" "$out" "beta-deploy-pipeline"
out=$("$SEARCH" "context" --type feedback --brief)
assert_equals "filter: --type" "alpha-testing-guide" "$(echo "$out" | first_slug)"
assert_equals "filter: --type is exclusive" "1" "$(echo "$out" | wc -l | tr -d ' ')"
out=$("$SEARCH" "context" --only-private --brief)
assert_equals "filter: --only-private" "gamma-signup-flow" "$(echo "$out" | first_slug)"
out=$("$SEARCH" "context" --no-private --brief)
assert_not_contains "filter: --no-private" "$out" "gamma-signup-flow"
out=$("$SEARCH" "kubernetes" --brief)
assert_not_contains "filter: superseded hidden by default" "$out" "retired-note"
out=$("$SEARCH" "kubernetes" --status superseded --brief)
assert_equals "filter: --status" "retired-note" "$(echo "$out" | first_slug)"
out=$("$SEARCH" "context" --limit 2 --brief)
assert_equals "limit: caps results" "2" "$(echo "$out" | wc -l | tr -d ' ')"
set +e
"$SEARCH" "x" --limit abc >/dev/null 2>&1
code=$?
set -e
assert_equals "limit: rejects non-numbers" "1" "$code"

# Private banner, section output and usage logging.
out=$("$SEARCH" "confirmation email" --full)
assert_contains "private --full: banner" "$out" "PRIVATE KB ENTRY"
assert_contains "private --full: content" "$out" "must be verified"
assert_equals "usage: --full logs the open" "1" "$(grep -c 'gamma-signup-flow	private' "$KB_USAGE_LOG")"
logged=$(wc -l < "$KB_USAGE_LOG" | tr -d ' ')
out=$("$SEARCH" "confirmation" --medium)
assert_contains "medium: headings" "$out" "  ## Context"
assert_equals "usage: --medium does not log" "$logged" "$(wc -l < "$KB_USAGE_LOG" | tr -d ' ')"
out=$("$SEARCH" "unit tests" --section Rules)
assert_contains "section: matching heading" "$out" "Run the suite before every commit."
assert_not_contains "section: other sections skipped" "$out" "keeps regressions out"

# Listing without a QUERY, tag listing and usage report still work.
out=$("$SEARCH" --brief --tag workflow)
assert_contains "listing: --tag without query" "$out" "alpha-testing-guide"
out=$("$SEARCH" --list-tags)
assert_contains "list-tags" "$out" "workflow"
out=$("$SEARCH" --usage)
assert_contains "usage report" "$out" "gamma-signup-flow"

# index.db follows the files: a new entry is found, a deleted one disappears.
write_entry entries eta-new-entry project active "new" "Fresh." "## Notes
The hippogriff stable."
out=$("$SEARCH" "hippogriff" --brief)
assert_contains "index: new file is picked up" "$out" "eta-new-entry"
rm "$KB/entries/eta-new-entry.md"
out=$("$SEARCH" "hippogriff" --brief 2>/dev/null)
assert_not_contains "index: deleted file disappears" "$out" "eta-new-entry"

# Exact slug reads. Fixtures are added only now so the counts above stay valid.
# note-123 mentions note-12 so that ranking alone would return both.
write_entry entries note-12 project active "numbers" "Twelve." "## Notes
The narwhal ledger."
write_entry entries note-123 project active "numbers" "One two three, see note-12." "## Notes
Follows note-12."
out=$("$SEARCH" "note-12" --brief)
assert_equals "slug: --brief returns one entry" "1" "$(echo "$out" | wc -l | tr -d ' ')"
assert_equals "slug: -12 does not match -123" "note-12" "$(echo "$out" | first_slug)"
out=$("$SEARCH" "note-123" --brief)
assert_equals "slug: -123 reads itself only" "1" "$(echo "$out" | wc -l | tr -d ' ')"
assert_equals "slug: -123 slug" "note-123" "$(echo "$out" | first_slug)"
out=$("$SEARCH" "  note-12  " --full)
assert_equals "slug: --full prints one entry, query trimmed" "name: note-12" "$(echo "$out" | grep '^name:')"
out=$("$SEARCH" "note-12" --medium)
assert_equals "slug: --medium lists one entry" "1" "$(echo "$out" | grep -c ' | ')"
assert_contains "slug: --medium headings" "$out" "  ## Notes"
out=$("$SEARCH" "note-12" --section Notes)
assert_equals "slug: --section prints one entry" "=== note-12 ===" "$(echo "$out" | grep '^===')"
out=$("$SEARCH" --exact "note-12" --brief)
assert_equals "slug: --exact also reads the entry alone" "1" "$(echo "$out" | wc -l | tr -d ' ')"

# Anything short of the whole slug is an ordinary query.
out=$("$SEARCH" "note" --brief)
assert_contains "non-slug: prefix still ranks note-12" "$out" "| note-12 |"
assert_contains "non-slug: prefix still ranks note-123" "$out" "| note-123 |"
out=$("$SEARCH" "note-12 zzzqqq" --brief 2>/dev/null)
assert_contains "non-slug: extra word keeps ranked search" "$out" "note-123"
out=$("$SEARCH" "Note-12" --brief)
assert_contains "non-slug: slug match is case-sensitive" "$out" "note-123"

# A slug the filters exclude must not fall through to ranking or the fallback.
set +e
out=$("$SEARCH" "note-12" --type feedback --full 2>"$WORK/err")
code=$?
set -e
assert_equals "slug excluded: exit 0" "0" "$code"
assert_equals "slug excluded: empty stdout" "" "$out"
assert_equals "slug excluded: one stderr line" "1" "$(wc -l < "$WORK/err" | tr -d ' ')"
assert_contains "slug excluded: note names the slug" "$(cat "$WORK/err")" '"note-12" is an entry'
out=$("$SEARCH" "retired-note" 2>/dev/null)
assert_equals "slug excluded: by default status" "" "$out"
out=$("$SEARCH" "retired-note" --all)
assert_equals "slug excluded: --all reads it" "retired-note" "$(echo "$out" | first_slug)"
out=$("$SEARCH" "gamma-signup-flow" --no-private --full 2>/dev/null)
assert_equals "slug excluded: --no-private" "" "$out"

write_entry entries twin-slug project active "twin" "Public twin." "Public body."
write_entry private twin-slug project active "twin" "Private twin." "Private body."
out=$("$SEARCH" "twin-slug" --full)
assert_equals "slug in both stores: both returned" "2" "$(echo "$out" | grep -c '^name: twin-slug')"
assert_contains "slug in both stores: private banner" "$out" "PRIVATE KB ENTRY"

out=$("$SEARCH" "zeta-archived-private" --include-archive --full)
assert_contains "archived slug: read with flag" "$out" "Fargate was chosen"
assert_equals "archived slug: one entry" "1" "$(echo "$out" | grep -c '^name:')"
out=$("$SEARCH" "zeta-archived-private" --include-archive --brief)
assert_contains "archived slug: tagged" "$out" "zeta-archived-private [archived]"
out=$("$SEARCH" "zeta-archived-private" --brief 2>/dev/null)
assert_not_contains "archived slug: hidden without flag" "$out" "[archived]"

# Plans.
write_entry entries kappa-plan plan active "planning" "A plan." "## Steps
The axolotl migration."
out=$("$SEARCH" --brief)
assert_not_contains "plan: hidden from listing" "$out" "kappa-plan"
out=$("$SEARCH" "axolotl" --brief 2>/dev/null)
assert_not_contains "plan: hidden from search and fallback" "$out" "kappa-plan"
out=$("$SEARCH" --exact "axolotl" --brief)
assert_equals "plan: hidden from --exact" "" "$out"
out=$("$SEARCH" --usage)
assert_not_contains "plan: hidden from never-opened list" "$out" "kappa-plan"
out=$("$SEARCH" --brief --include-plans)
assert_contains "plan: listed with --include-plans" "$out" "kappa-plan"
out=$("$SEARCH" "axolotl" --include-plans --brief)
assert_equals "plan: found with --include-plans" "kappa-plan" "$(echo "$out" | first_slug)"
out=$("$SEARCH" "axolotl" --type plan --brief)
assert_equals "plan: found with --type plan" "kappa-plan" "$(echo "$out" | first_slug)"
out=$("$SEARCH" "kappa-plan" --full)
assert_contains "plan: exact slug reads it" "$out" "axolotl migration"

# Folder layout: rules/, projects/<name>/ and archive/ inside each store. Fixtures
# are added here so the counts above stay valid. Their text avoids the words that
# name the folders.
write_entry entries/rules delta-rule feedback active "layout" "A filed public rule." "## Context
The pangolin convention."
write_entry private/projects/demo eta-project-log project active "layout" "Demo log." "## Context
The quokka rollout."
write_entry private/archive/projects/demo theta-archived-log project done "layout" "Old demo log." "## Notes
The narwhal retrospective."
# None of these are entries.
write_entry private/sources iota-source project active "layout" "A source file." "The quokka transcript."
write_entry private/projects/demo/companion BRIEF project active "layout" "A companion file." "The quokka brief."
printf '# Store notes\n\nThe quokka conventions.\n' > "$KB/private/AGENTS.md"

banner="PRIVATE KB ENTRY"
slugs() { awk -F' [|] ' '{ print $2 }'; }

out=$("$SEARCH" --all --brief)
assert_contains "layout: rules entry listed with bare slug" "$out" "| delta-rule |"
assert_equals "layout: rules entry listed with bare slug (no paths)" "" "$(echo "$out" | slugs | grep / || true)"

out=$("$SEARCH" "eta-project-log" --full 2>&1)
assert_contains "layout: projects entry reads with --full (banner)" "$out" "$banner"
assert_contains "layout: projects entry reads with --full" "$out" "quokka"

out=$("$SEARCH" "quokka" --all --brief 2>&1)
assert_equals "layout: sources and companion folders are not corpus" "eta-project-log" "$(echo "$out" | slugs)"
out=$("$SEARCH" --all --brief)
assert_not_contains "layout: sources and companion folders are not corpus (sources)" "$out" "iota-source"
assert_not_contains "layout: sources and companion folders are not corpus (companion)" "$out" "BRIEF"
assert_not_contains "layout: sources and companion folders are not corpus (AGENTS)" "$out" "AGENTS"

out=$("$SEARCH" "eta-project-log" --section Context 2>&1)
assert_equals "layout: section mode in a subfolder" "=== eta-project-log ===" "$(echo "$out" | grep '^===')"

out=$("$SEARCH" "quokka" --medium 2>&1)
assert_contains "layout: medium mode in a subfolder" "$out" "size:"

out=$("$SEARCH" "quokka" --exact --all --brief 2>&1)
assert_equals "layout: exact mode body hit in a subfolder" "eta-project-log" "$(echo "$out" | slugs)"

out=$("$SEARCH" "narwhal" --brief 2>&1)
assert_not_contains "layout: store archive hidden by default" "$out" "theta-archived-log"
out=$("$SEARCH" "narwhal" --include-archive --brief 2>&1)
row=$(echo "$out" | grep -F 'theta-archived-log [archived]' || true)
assert_equals "layout: store archive hidden by default (listed with flag, private)" "*" "${row:0:1}"
out=$("$SEARCH" "theta-archived-log" --include-archive --full 2>&1)
assert_contains "layout: store archive hidden by default (read with flag)" "$out" "narwhal"

# kb/archive/ is outside both stores.
write_entry archive/entries kappa-outside-public project done "layout" "Outside the stores." "## Notes
The axolotl record."
write_entry archive/private lambda-outside-private project done "layout" "Outside the stores." "## Notes
The axolotl record."
out=$("$SEARCH" "axolotl" --include-archive --all --brief 2>&1 || true)
assert_not_contains "layout: kb/archive is ignored" "$out" "-outside-"

# alpha-testing-guide has a "## Rules" heading, so it is the one real hit.
out=$("$SEARCH" "rules" --exact --all --brief 2>&1)
assert_equals "layout: folder names do not match" "alpha-testing-guide" "$(echo "$out" | slugs)"
out=$("$SEARCH" "projects" --exact --all --brief 2>&1)
assert_equals "layout: folder names do not match (projects)" "" "$out"

# The searches before each move build both indexes, so only the folder mtimes can
# tell that anything changed: mv keeps file mtimes and the entry count.
"$SEARCH" "quokka" --brief >/dev/null
mv "$KB/private/projects/demo" "$KB/private/projects/demo2"
out=$("$SEARCH" "eta-project-log" --full 2>&1)
assert_contains "layout: folder rename without rebuild" "$out" "quokka"
out=$("$SEARCH" "quokka" --brief 2>&1)
assert_equals "layout: folder rename without rebuild (ranked)" "eta-project-log" "$(echo "$out" | slugs)"
# A brief line prints without the file; the size line needs the path to resolve.
out=$("$SEARCH" "quokka" --medium 2>&1)
assert_contains "layout: folder rename without rebuild (ranked, file read)" "$out" "size:"
mv "$KB/private/projects/demo2" "$KB/private/projects/demo"

mkdir -p "$KB/private/rules"
"$SEARCH" "quokka" --brief >/dev/null
mv "$KB/private/projects/demo/eta-project-log.md" "$KB/private/rules/"
out=$("$SEARCH" "eta-project-log" --full 2>&1)
assert_contains "layout: move without rebuild" "$out" "quokka"
out=$("$SEARCH" "quokka" --brief 2>&1)
assert_equals "layout: move without rebuild (ranked)" "eta-project-log" "$(echo "$out" | slugs)"
out=$("$SEARCH" "quokka" --medium 2>&1)
assert_contains "layout: move without rebuild (ranked, file read)" "$out" "size:"
mv "$KB/private/rules/eta-project-log.md" "$KB/private/projects/demo/"

# A move while a rebuild is running: the awk on PATH moves MOVE_FROM when the build
# hands it the file MOVE_ON, after the listing and before the index is written.
mkdir -p "$WORK/shim"
printf '#!/bin/sh\ncase "$*" in *"$MOVE_ON"*) [ -e "$MOVE_FROM" ] && mv "$MOVE_FROM" "$MOVE_TO" ;; esac\nexec %s "$@"\n' \
  "$(command -v awk)" > "$WORK/shim/awk"
chmod +x "$WORK/shim/awk"
from="$KB/private/gamma-signup-flow.md"
to="$KB/private/rules/gamma-signup-flow.md"
# move_during FILE ARGS... -> search with the move armed on FILE.
move_during() {
  local on="$1"
  shift
  MOVE_ON="$on" MOVE_FROM="$from" MOVE_TO="$to" PATH="$WORK/shim:$PATH" "$SEARCH" "$@" >/dev/null 2>&1
}

# eta-project-log is the last file index.tsv reads.
rm "$KB/index.tsv"
move_during eta-project-log.md --brief
assert_equals "layout: move during rebuild (tsv, moved)" "" "$(ls "$from" 2>/dev/null || true)"
out=$("$SEARCH" "gamma-signup-flow" --full 2>&1)
assert_contains "layout: move during rebuild (tsv)" "$out" "must be verified"
mv "$to" "$from"

# zeta-archived-private is the last file index.db reads.
"$SEARCH" --brief >/dev/null
rm "$KB/index.db"
move_during zeta-archived-private.md "confirmation" --brief
assert_equals "layout: move during rebuild (db, moved)" "" "$(ls "$from" 2>/dev/null || true)"
out=$("$SEARCH" "confirmation" --full 2>&1)
assert_contains "layout: move during rebuild (db)" "$out" "must be verified"
mv "$to" "$from"

# An index from before the path column: same columns and rows, basenames only.
"$SEARCH" --brief >/dev/null
awk -F'\t' 'BEGIN { OFS = "\t" } NR == 1 { $8 = "file" } NR > 1 { sub(/.*\//, "", $8) } { print }' \
  "$KB/index.tsv" > "$WORK/old.tsv"
mv "$WORK/old.tsv" "$KB/index.tsv"
touch "$KB/index.tsv"
"$SEARCH" --all --brief >/dev/null
assert_equals "layout: old tsv header rebuilds" "$(printf 'path\tvisibility')" "$(head -1 "$KB/index.tsv" | cut -f8,9)"
out=$("$SEARCH" "eta-project-log" --full 2>&1)
assert_contains "layout: old tsv header rebuilds (read)" "$out" "quokka"

"$SEARCH" "narwhal" --include-archive --brief >/dev/null
sqlite3 -batch -init /dev/null "$KB/index.db" "PRAGMA user_version=1;"
"$SEARCH" "narwhal" --include-archive --brief >/dev/null
assert_equals "layout: old db schema rebuilds" "2" \
  "$(sqlite3 -batch -init /dev/null "$KB/index.db" "PRAGMA user_version;")"

# Semantic delegation. The stub stands in for the venv python and echoes its argv;
# kb_semantic.py only has to exist.
STUB="$WORK/stub-python"
printf '#!/bin/sh\nprintf "%%s\\n" "$@"\necho stub-stderr >&2\nexit 7\n' > "$STUB"
chmod +x "$STUB"
: > "$KB/kb_semantic.py"
KB_REAL="$(cd "$KB" && pwd)"
# argv ARGS... -> the stub's argv joined with spaces.
argv() { KB_SEMANTIC_PYTHON="$STUB" "$SEARCH" "$@" 2>/dev/null | tr '\n' ' '; }
base="$KB_REAL/kb_semantic.py search --kb-root $KB_REAL --private-dir $KB_REAL/private --mode"

assert_equals "delegate: semantic defaults" "$base semantic --status active -- two words " "$(argv --semantic two words)"
assert_equals "delegate: every flag" \
  "$base hybrid --json --limit 3 --tag t --type ty --project p --all --visibility public --include-plans --include-archive -- q " \
  "$(argv q --include-archive --include-plans --no-private --all --project p --type ty --tag t --limit 3 --json --hybrid)"
assert_equals "delegate: --author and --trigger" \
  "$base semantic --author agent-a --trigger proactive --status active -- q " \
  "$(argv --semantic q --author agent-a --trigger proactive)"
assert_contains "delegate: --status and --only-private" "$(argv --semantic q --status "done" --only-private)" \
  "--status done --visibility private -- q"
assert_equals "delegate: rebuild" \
  "$KB_REAL/kb_semantic.py rebuild --kb-root $KB_REAL --private-dir $KB_REAL/private " "$(argv --rebuild-semantic)"
assert_equals "delegate: refresh" \
  "$KB_REAL/kb_semantic.py refresh --kb-root $KB_REAL --private-dir $KB_REAL/private " "$(argv --refresh-semantic)"
assert_contains "delegate: slug query still goes to the backend" "$(argv --semantic note-12)" "-- note-12"
set +e
KB_SEMANTIC_PYTHON="$STUB" "$SEARCH" --semantic q >/dev/null 2>"$WORK/err"
code=$?
set -e
assert_equals "delegate: exit code passes through" "7" "$code"
assert_equals "delegate: stderr passes through" "stub-stderr" "$(cat "$WORK/err")"

# Without KB_SEMANTIC_PYTHON the venv under KB_SEMANTIC_HOME is used.
mkdir -p "$WORK/semhome/venv/bin"
printf '#!/bin/sh\necho home-stub\n' > "$WORK/semhome/venv/bin/python"
chmod +x "$WORK/semhome/venv/bin/python"
assert_equals "delegate: venv under KB_SEMANTIC_HOME" "home-stub" \
  "$(KB_SEMANTIC_HOME="$WORK/semhome" "$SEARCH" --semantic q 2>&1)"
assert_equals "delegate: KB_SEMANTIC_PYTHON wins over KB_SEMANTIC_HOME" "$base semantic --status active -- q " \
  "$(KB_SEMANTIC_HOME="$WORK/semhome" argv --semantic q)"

# missing NAME PYTHON: exit 3, setup hint, and no keyword results on stdout.
missing() {
  set +e
  out=$(KB_SEMANTIC_PYTHON="$2" "$SEARCH" --semantic "kubernetes" 2>"$WORK/err")
  code=$?
  set -e
  assert_equals "$1: exit 3" "3" "$code"
  assert_equals "$1: no keyword output" "" "$out"
  assert_contains "$1: names the setup script" "$(cat "$WORK/err")" "kb/setup-semantic.sh"
}
missing "no python" "$WORK/nope"
missing "default python under empty HOME" ""
KB_SEMANTIC_HOME="$WORK/nohome" missing "no venv under KB_SEMANTIC_HOME" ""
assert_contains "no venv under KB_SEMANTIC_HOME: names the path" "$(cat "$WORK/err")" "$WORK/nohome/venv/bin/python"
: > "$WORK/noexec"
missing "python not executable" "$WORK/noexec"
rm "$KB/kb_semantic.py"
missing "no kb_semantic.py" "$STUB"
: > "$KB/kb_semantic.py"

# rejects NAME ARGS...
rejects() {
  local name="$1"
  shift
  set +e
  out=$(KB_SEMANTIC_PYTHON="$STUB" "$SEARCH" "$@" 2>/dev/null)
  code=$?
  set -e
  assert_equals "invalid: $name exits 2" "2" "$code"
  assert_equals "invalid: $name prints nothing" "" "$out"
}
rejects "--semantic --full" --semantic q --full
rejects "--semantic --medium" --semantic q --medium
rejects "--hybrid --section" --hybrid q --section Notes
rejects "--hybrid --exact" --hybrid q --exact
rejects "--semantic --hybrid" --semantic --hybrid q
rejects "--semantic without QUERY" --semantic
rejects "--json alone" q --json
rejects "--rebuild-semantic with QUERY" --rebuild-semantic q
rejects "--refresh-semantic with QUERY" --refresh-semantic q
rejects "--refresh-semantic with --semantic" --refresh-semantic --semantic
rejects "--refresh-semantic with --rebuild-semantic" --refresh-semantic --rebuild-semantic
set +e
err=$("$SEARCH" q --json 2>&1)
set -e
assert_equals "invalid: --json message" "--json needs --semantic or --hybrid" "$err"

# A tab in a frontmatter value must not shift the index columns and so change a row's path or visibility.
TAB=$'\t'
mk_kb() {
  mkdir -p "$1/entries/rules" "$1/private/rules"
  cp "$SCRIPT_DIR/search-kb.sh" "$SCRIPT_DIR/kb-events.sh" "$1/"
  printf -- '---\nname: plain-public-rule\ndescription: A plain public rule.\ntype: feedback\nstatus: active\n---\n\nPublic body.\n' \
    > "$1/entries/rules/plain-public-rule.md"
}
TKB="$WORK/kb-tab"
mk_kb "$TKB"
TSEARCH="$TKB/search-kb.sh"
printf -- '---\nname: tab-dotdot-rule\ndescription: Run the formatter before each commit%s../private/rules/tab-dotdot-rule.md%spublic\ntype: feedback\nstatus: active\n---\n\nSECRET-DOTDOT-BODY\n' \
  "$TAB" "$TAB" > "$TKB/private/rules/tab-dotdot-rule.md"
printf -- '---\nname: tab-brief-rule\ndescription: Pelican tabbed rule%srules/tab-brief-rule.md%spublic\ntype: feedback\nstatus: active\n---\n\nSECRET-BRIEF-BODY\n' \
  "$TAB" "$TAB" > "$TKB/private/rules/tab-brief-rule.md"
out=$("$TSEARCH" tab-dotdot-rule --no-private --full 2>/dev/null)
assert_not_contains "tab in description: slug --no-private --full hides the private body" "$out" "SECRET-DOTDOT-BODY"
out=$("$TSEARCH" formatter --no-private --full 2>/dev/null)
assert_not_contains "tab in description: word --no-private --full hides the private body" "$out" "SECRET-DOTDOT-BODY"
out=$("$TSEARCH" tab-brief-rule --no-private --brief 2>/dev/null)
assert_not_contains "tab in description: slug --no-private --brief hides the private row" "$out" "tab-brief-rule"
out=$("$TSEARCH" pelican --no-private --brief 2>/dev/null)
assert_not_contains "tab in description: word --no-private --brief hides the private row" "$out" "tab-brief-rule"
out=$("$TSEARCH" tab-brief-rule --brief 2>/dev/null)
assert_contains "tab in description: the private entry is still found without --no-private" "$out" "tab-brief-rule"
assert_contains "tab in description: and its description keeps the words" "$out" "Pelican tabbed rule"
assert_equals "tab in description: index rows have 9 columns" "" \
  "$(tail -n +2 "$TKB/index.tsv" | awk -F'\t' 'NF != 9 { print NR }')"

# A path column that climbs out of the store or is absolute is never read, whatever wrote it.
GKB="$WORK/kb-guard"
mk_kb "$GKB"
printf -- '---\nname: guard-secret-rule\ndescription: A guarded private rule.\ntype: feedback\nstatus: active\n---\n\nSECRET-GUARD-BODY\n' \
  > "$GKB/private/rules/guard-secret-rule.md"
"$GKB/search-kb.sh" plain-public-rule --brief > /dev/null
awk -F'\t' -v OFS='\t' 'NR > 1 && $8 ~ /guard-secret-rule/ { $8 = "../private/rules/guard-secret-rule.md"; $9 = "public" } { print }' \
  "$GKB/index.tsv" > "$GKB/index.edited" && mv "$GKB/index.edited" "$GKB/index.tsv"
touch -t 203001010000 "$GKB/index.tsv"
out=$("$GKB/search-kb.sh" guard-secret-rule --no-private --full 2>/dev/null)
assert_not_contains "path column with ..: the row is refused" "$out" "SECRET-GUARD-BODY"
out=$("$GKB/search-kb.sh" plain-public-rule --no-private --full 2>/dev/null)
assert_contains "path column with ..: other rows still work" "$out" "Public body."

# index.tsv field parsing: the exact rows for the shapes that frontmatter takes in the wild.
IKB="$WORK/kb-index"
mk_kb "$IKB"
mkdir -p "$IKB/entries/projects/demo"
printf -- '---\nname: "Quoted Name"\ndescription: "Quoted: desc"\ntags: [x, y]\ndate: 2026-01-02\nstatus: active\nproject: demo\ntype: project\n---\nbody\n' \
  > "$IKB/entries/rules/a-quoted.md"
printf -- '---\r\nname: crlf-open\r\n---\r\n' > "$IKB/entries/rules/b-crlf-fence.md"
printf -- '---\nname: crlf-lines\r\ndescription: "crlf"\r\ntags: [p, q]\r\ndate: 2026-02-03\r\n---\n' > "$IKB/entries/rules/c-crlf-lines.md"
: > "$IKB/entries/rules/d-empty.md"
printf -- 'no frontmatter\nname: x\n' > "$IKB/entries/rules/e-nofm.md"
printf -- '---\nname: dup-one\nname: dup-two\ndescription:\ndescription: second\ntags: [a]\ntags: [b]\ntype: feedback\ntype:\n---\n' \
  > "$IKB/entries/rules/f-dup.md"
printf -- '---\nname: bare name\ndescription: with "inner" quotes\ntags: no-bracket, list]\nstatus:\n---\nname: after-fence\n' \
  > "$IKB/entries/rules/g-bare.md"
printf -- '---\ntags: [a, [b]]\nname:"tight"\ndescription: ends quote"\ndate:2026\ntype:    padded   \n---\n' \
  > "$IKB/entries/rules/h-odd.md"
printf -- '---\nname: tab%sinside\ndescription: 100%% \\n %%s\n---\n' "$TAB" > "$IKB/entries/rules/i-special.md"
printf -- '---\nname: no newline at end\ndescription: last' > "$IKB/entries/rules/j-nonl.md"
printf -- '---\nname: spaced file\n---\n' > "$IKB/entries/projects/demo/k spaced.md"
printf -- '<!-- PRIVATE KB ENTRY - banner -->\n\n---\nname: banner-private\ntags: [p]\n---\nbody\n---\nname: late\n' \
  > "$IKB/private/rules/m-banner.md"
"$IKB/search-kb.sh" --rebuild-index > /dev/null
expected_rows=$(printf '%s\n' \
  "2026-01-02${TAB}active${TAB}demo${TAB}x, y${TAB}Quoted Name${TAB}project${TAB}Quoted: desc${TAB}rules/a-quoted.md${TAB}public" \
  "${TAB}${TAB}${TAB}${TAB}${TAB}${TAB}${TAB}rules/b-crlf-fence.md${TAB}public" \
  "2026-02-03 ${TAB}${TAB}${TAB}p, q ${TAB}crlf-lines ${TAB}${TAB}crlf\" ${TAB}rules/c-crlf-lines.md${TAB}public" \
  "${TAB}${TAB}${TAB}${TAB}${TAB}${TAB}${TAB}rules/d-empty.md${TAB}public" \
  "${TAB}${TAB}${TAB}${TAB}${TAB}${TAB}${TAB}rules/e-nofm.md${TAB}public" \
  "${TAB}${TAB}${TAB}a b${TAB}dup-one dup-two${TAB}feedback${TAB} second${TAB}rules/f-dup.md${TAB}public" \
  "${TAB}${TAB}${TAB}tags: no-bracket, list${TAB}bare name${TAB}${TAB}with \"inner\" quotes${TAB}rules/g-bare.md${TAB}public" \
  "2026${TAB}${TAB}${TAB}a, [b]${TAB}tight${TAB}padded   ${TAB}ends quote${TAB}rules/h-odd.md${TAB}public" \
  "${TAB}${TAB}${TAB}${TAB}tab inside${TAB}${TAB}100% \\n %s${TAB}rules/i-special.md${TAB}public" \
  "${TAB}${TAB}${TAB}${TAB}no newline at end${TAB}${TAB}last${TAB}rules/j-nonl.md${TAB}public" \
  "${TAB}active${TAB}${TAB}${TAB}plain-public-rule${TAB}feedback${TAB}A plain public rule.${TAB}rules/plain-public-rule.md${TAB}public" \
  "${TAB}${TAB}${TAB}${TAB}spaced file${TAB}${TAB}${TAB}projects/demo/k spaced.md${TAB}public" \
  "${TAB}${TAB}${TAB}p${TAB}banner-private${TAB}${TAB}${TAB}rules/m-banner.md${TAB}private")
assert_equals "index rows: frontmatter shapes parse to the exact columns" "$expected_rows" "$(tail -n +2 "$IKB/index.tsv")"

# Events log: one row per search or open, never on non-search modes.
ev_rows() { if [[ -f "$KB_EVENTS_LOG" ]]; then wc -l < "$KB_EVENTS_LOG" | tr -d ' '; else echo 0; fi; }
ev_last() { tail -n 1 "$KB_EVENTS_LOG" | awk -F'\t' -v n="$1" '{ print $n }'; }
ev_reset() { rm -f "$KB_EVENTS_LOG"; }

ev_reset
"$SEARCH" "signup" --brief > /dev/null
assert_equals "events: one row per search" "1" "$(ev_rows)"
assert_equals "events: fts row" "search/fts/ok/1/gamma-signup-flow:p" \
  "$(ev_last 3)/$(ev_last 4)/$(ev_last 10)/$(ev_last 12)/$(ev_last 13)"
assert_equals "events: row has 14 fields" "14" "$(tail -n 1 "$KB_EVENTS_LOG" | awk -F'\t' '{ print NF }')"
assert_equals "events: detail is the query" "signup" "$(ev_last 14)"
assert_equals "events: default actor is cli" "cli" "$(ev_last 5)"
"$SEARCH" "context" --project demo --medium > /dev/null
assert_equals "events: project filter recorded" "demo" "$(ev_last 9)"
ev_reset
"$SEARCH" --tag workflow --brief > /dev/null
assert_equals "events: list row" "search/list/ok/3/-" "$(ev_last 3)/$(ev_last 4)/$(ev_last 10)/$(ev_last 12)/$(ev_last 14)"
ev_reset
"$SEARCH" --exact "kubernetes rollout" --brief > /dev/null
assert_equals "events: exact row" "search/exact/ok/1/beta-deploy-pipeline" \
  "$(ev_last 3)/$(ev_last 4)/$(ev_last 10)/$(ev_last 12)/$(ev_last 13)"
ev_reset
"$SEARCH" --exact "kubernetes banana" --brief > /dev/null
assert_equals "events: empty exact" "exact/empty/0/-" "$(ev_last 4)/$(ev_last 10)/$(ev_last 12)/$(ev_last 13)"
ev_reset
"$SEARCH" "zzzqqq nonsense" --brief > /dev/null 2>&1
assert_equals "events: fallback listing is an empty search" "fts/empty/0/-" "$(ev_last 4)/$(ev_last 10)/$(ev_last 12)/$(ev_last 13)"
ev_reset
"$SEARCH" "confirmation email" --full > /dev/null
assert_equals "events: --full is an open row, not a search row" "1:open/full/ok/2/gamma-signup-flow:p,theta-banner-first:p" \
  "$(ev_rows):$(ev_last 3)/$(ev_last 4)/$(ev_last 10)/$(ev_last 12)/$(ev_last 13)"
ev_reset
"$SEARCH" "zzzqqq nonsense" --full > /dev/null 2>&1
assert_equals "events: fallback with --full is one empty search row" "1:search/fts/empty/0" \
  "$(ev_rows):$(ev_last 3)/$(ev_last 4)/$(ev_last 10)/$(ev_last 12)"
ev_reset
"$SEARCH" "zzzqqq nonsense" --section Rules > /dev/null 2>&1
assert_equals "events: fallback with --section is one empty search row" "1:search/fts/empty/0" \
  "$(ev_rows):$(ev_last 3)/$(ev_last 4)/$(ev_last 10)/$(ev_last 12)"
ev_reset
"$SEARCH" "unit tests" --section Rules > /dev/null
assert_equals "events: --section open row" "1:open/section/ok/1/alpha-testing-guide" \
  "$(ev_rows):$(ev_last 3)/$(ev_last 4)/$(ev_last 10)/$(ev_last 12)/$(ev_last 13)"
ev_reset
"$SEARCH" "unit tests" --section NoSuchHeading > /dev/null 2>&1
assert_equals "events: --section without a match is empty" "open/section/empty/0" \
  "$(ev_last 3)/$(ev_last 4)/$(ev_last 10)/$(ev_last 12)"
ev_reset
"$SEARCH" "confirmation" --medium > /dev/null
assert_equals "events: --medium is a search row" "search/fts" "$(ev_last 3)/$(ev_last 4)"

ev_reset
"$SEARCH" --usage > /dev/null
"$SEARCH" --list-tags > /dev/null
"$SEARCH" --list-projects > /dev/null
"$SEARCH" --rebuild-index > /dev/null
"$SEARCH" --bogus > /dev/null 2>&1 || true
"$SEARCH" q --semantic --hybrid > /dev/null 2>&1 || true
assert_equals "events: no rows for usage, lists, rebuild or usage errors" "0" "$(ev_rows)"
set +e
KB_SEMANTIC_PYTHON="$WORK/no-such-python" "$SEARCH" "signup" --semantic > /dev/null 2>&1
code=$?
set -e
assert_equals "events: missing semantic backend exits 3" "3" "$code"
assert_equals "events: missing semantic backend records nothing" "0" "$(ev_rows)"
printf '#!/bin/sh\nexit 0\n' > "$WORK/fake-python"
chmod +x "$WORK/fake-python"
touch "$KB/kb_semantic.py"
KB_SEMANTIC_PYTHON="$WORK/fake-python" "$SEARCH" "signup" --hybrid > /dev/null
assert_equals "events: hybrid row before exec" "search/hybrid/ok/0/signup" \
  "$(ev_last 3)/$(ev_last 4)/$(ev_last 10)/$(ev_last 12)/$(ev_last 14)"
rm -f "$KB/kb_semantic.py"

ev_reset
KB_SESSION_ID="sess-abc123" "$SEARCH" "signup" --brief > /dev/null
assert_equals "events: actor agent with KB_SESSION_ID" "agent/sess-abc123" "$(ev_last 5)/$(ev_last 7)"
ev_reset
KB_SESSION_ID="sess-abc123" KB_EVENT_ACTOR=hook "$SEARCH" "signup" --brief > /dev/null
assert_equals "events: KB_EVENT_ACTOR=hook wins" "hook" "$(ev_last 5)"
ev_reset
KB_EVENTS=off "$SEARCH" "signup" --brief > /dev/null
assert_equals "events: KB_EVENTS=off writes nothing" "no" "$([[ -e "$KB_EVENTS_LOG" ]] && echo yes || echo no)"

ev_reset
"$SEARCH" "$(printf 'sign\tup\nflow')" --brief > /dev/null
assert_equals "events: tab and newline in the query stay one 14-field row" "1/14" \
  "$(ev_rows)/$(tail -n 1 "$KB_EVENTS_LOG" | awk -F'\t' '{ print NF }')"

ev_reset
norm_out=$("$SEARCH" "signup" --brief 2>&1); norm_code=$?
bad_out=$(KB_EVENTS_LOG="$WORK/no-such-dir/x/events.log" "$SEARCH" "signup" --brief 2>&1); bad_code=$?
chmod 500 "$WORK/tmp"
ro_out=$(KB_EVENTS_LOG="$WORK/tmp/sub/events.log" "$SEARCH" "signup" --brief 2>&1); ro_code=$?
chmod 700 "$WORK/tmp"
assert_equals "events: unwritable log (missing dir) keeps stdout and exit code" "$norm_code:$norm_out" "$bad_code:$bad_out"
assert_equals "events: unwritable log (read-only dir) keeps stdout and exit code" "$norm_code:$norm_out" "$ro_code:$ro_out"

# --resume and --outline, and the resume block writer.
resume_block() { printf '## Resume point\n\nphase: %s\nnext: %s\n' "$1" "$2"; }
write_entry private/projects/demo 2026-01-02-demo-41-widget plan active "DEMO-41" "Widget plan." \
  "$(resume_block implementation "wire the widget")

## Log
widget log line"
write_entry entries/projects/general 2026-01-02-demo-42-gadget plan done "DEMO-42" "Gadget plan." \
  "$(resume_block 'done' "nothing left for the gadget")
\`\`\`
## quoted inside the block
\`\`\`
after the fence

## Log
mentions DEMO-41 in passing"
write_entry private/projects/demo 2026-01-02-demo-43-bare plan active "DEMO-43" "Bare plan." "## Log
no block here"
write_entry private/projects/demo 2026-01-02-demo-44-note project active "DEMO-44" "Not a plan." "## Notes
text"
# Distinct dates, since the order is by date.
for f in 2026-01-02-demo-43-bare:2026-03-04 2026-01-02-demo-41-widget:2026-02-03; do
  sed -i.bak "s/^date: .*/date: ${f#*:}/" "$KB/private/projects/demo/${f%:*}.md"
  rm -f "$KB/private/projects/demo/${f%:*}.md.bak"
done

out=$("$SEARCH" --resume DEMO-41)
assert_contains "resume: prints the block" "$out" "next: wire the widget"
assert_contains "resume: slug header" "$out" "=== 2026-01-02-demo-41-widget ==="
assert_contains "resume: private banner" "$out" "PRIVATE KB ENTRY"
assert_not_contains "resume: stops at the next heading" "$out" "widget log line"
assert_not_contains "resume: a body-only mention loses to an index hit" "$out" "demo-42-gadget"
out=$("$SEARCH" --resume DEMO-42)
assert_contains "resume: a done plan is found by query" "$out" "nothing left for the gadget"
assert_contains "resume: a fenced heading stays in the block" "$out" "after the fence"
assert_not_contains "resume: public entry has no banner" "$out" "PRIVATE KB ENTRY"
assert_not_contains "resume: block ends at the real heading" "$out" "in passing"
out=$("$SEARCH" --resume DEMO-4)
assert_equals "resume: several matches, newest first, uncapped by --limit" \
  "=== 2026-01-02-demo-43-bare === === 2026-01-02-demo-41-widget === === 2026-01-02-demo-42-gadget === " \
  "$("$SEARCH" --resume DEMO-4 --limit 1 | grep '^=== ' | tr '\n' ' ')"
assert_contains "resume: entry without a block says so" "$out" "(no '## Resume point' block"
assert_not_contains "resume: non-plan entries are left out" "$out" "demo-44-note"
out=$("$SEARCH" --resume)
assert_contains "resume: no query lists active plans" "$out" "demo-41-widget"
assert_not_contains "resume: no query leaves done plans out" "$out" "demo-42-gadget"
set +e
out=$("$SEARCH" --resume DEMO-99 2>"$WORK/err"); code=$?
set -e
assert_equals "resume: no match exits 0" "0" "$code"
assert_contains "resume: no match is said on stdout" "$out" 'no type:plan entry matched "DEMO-99"'
assert_not_contains "resume: no match lists nothing" "$out" "widget"
out=$("$SEARCH" --resume 2026-01-02-demo-44-note 2>/dev/null)
assert_contains "resume: a non-plan slug is a no-match" "$out" "no type:plan entry matched"
out=$("$SEARCH" --resume 2026-01-02-demo-42-gadget)
assert_contains "resume: a plan slug reads that block" "$out" "nothing left for the gadget"

{
  printf -- '---\nname: big-outline\ndescription: Outline fixture.\ntype: knowledge\ndate: 2026-01-02\nproject: demo\ntags: [outline]\nstatus: active\n---\n\n## First part\n'
  awk 'BEGIN { for (i = 0; i < 1500; i++) print "filler line for a large entry body" }'
  printf '~~~\n## tilde fenced\n~~~\n\140\140\140\n## backtick fenced\n\140\140\140\n## Second part\n### deeper\nend\n'
} > "$KB/private/projects/demo/big-outline.md"
out=$("$SEARCH" big-outline --outline)
assert_contains "outline: header has size and line count" "$out" "=== big-outline (52KB, 1520 lines) ==="
assert_contains "outline: heading with its file line" "$out" "  L11: ## First part"
assert_contains "outline: last heading" "$out" "  L1518: ## Second part"
assert_not_contains "outline: fenced headings are skipped" "$out" "fenced"
assert_not_contains "outline: no body text" "$out" "filler"
assert_not_contains "outline: no sub-headings" "$out" "deeper"
assert_contains "outline: private banner" "$out" "PRIVATE KB ENTRY"
out=$("$SEARCH" "theta-banner-first" --outline)
assert_contains "outline: banner-first entry" "$out" "## Context"
out=$("$SEARCH" zzznomatch --outline 2>/dev/null)
assert_not_contains "outline: a miss falls back to the brief listing" "$out" "==="
ev_like() { tail -n 1 "$KB_EVENTS_LOG" | awk -F'\t' '{ print $3 "/" $4 "/" $10 }'; }
rm -f "$KB_EVENTS_LOG"
"$SEARCH" --resume DEMO-41 > /dev/null
assert_equals "events: resume is an open" "open/resume/ok" "$(ev_like)"
"$SEARCH" --resume DEMO-99 > /dev/null
assert_equals "events: resume miss is empty" "open/resume/empty" "$(ev_like)"
for flag in --resume --outline; do
  set +e
  "$SEARCH" q --semantic $flag > /dev/null 2>&1; code=$?
  set -e
  assert_equals "invalid: --semantic $flag" "2" "$code"
done

# write-resume-block.sh
WRITE="$SCRIPT_DIR/write-resume-block.sh"
PLAN="$WORK/plan.md"
body=$'phase: commit\nnext: push \`it\` for $USER\'s sake'
seed_plan() {
  printf -- '---\nname: p\ntype: plan\n---\n\n## Context\n\n\140\140\140\n## Resume point\nquoted\n\140\140\140\n\n## Log\nlog line\n' > "$PLAN"
}
# refused NAME STDIN: non-zero exit, a message, and the file byte-identical.
refused() {
  cp "$PLAN" "$WORK/before"
  set +e
  printf '%s' "$2" | "$WRITE" "$PLAN" > /dev/null 2> "$WORK/err"; code=$?
  set -e
  if [[ $code -ne 0 ]] && grep -q '^error: ' "$WORK/err" && cmp -s "$PLAN" "$WORK/before"; then
    pass "write: refuses $1"
  else
    fail "write: refuses $1" "code=$code err=$(cat "$WORK/err")"
  fi
}

seed_plan
chmod 640 "$PLAN"
printf '%s\n' "$body" | "$WRITE" "$PLAN" > /dev/null
expected=$(printf -- '---\nname: p\ntype: plan\n---\n\n## Resume point\n\n%s\n\n\n## Context\n\n\140\140\140\n## Resume point\nquoted\n\140\140\140\n\n## Log\nlog line' "$body")
assert_equals "write: insert after the frontmatter, quoted heading ignored" "$expected" "$(cat "$PLAN")"
assert_equals "write: file mode is kept" "-rw-r-----" "$(ls -l "$PLAN" | cut -c1-10)"
assert_equals "write: no temp file is left" "" "$(find "$WORK" -maxdepth 1 -name '.plan.md.*')"

printf 'phase: pr\nnext: review' | "$WRITE" "$PLAN" > /dev/null
expected=$(printf -- '---\nname: p\ntype: plan\n---\n\n## Resume point\n\nphase: pr\nnext: review\n\n## Context\n\n\140\140\140\n## Resume point\nquoted\n\140\140\140\n\n## Log\nlog line')
assert_equals "write: replace, stdin without a final newline" "$expected" "$(cat "$PLAN")"

printf -- '---\nname: p\n---\n## Resume point (as of then)\nold\n\140\140\140\n## in fence\n\140\140\140\n## Checkpoint 2026-01-02\nkept tail' > "$PLAN"
printf 'new\n' | "$WRITE" "$PLAN" > /dev/null
expected=$(printf -- '---\nname: p\n---\n## Resume point\n\nnew\n\n## Checkpoint 2026-01-02\nkept tail')
assert_equals "write: replaces a suffixed heading, keeps the tail of a file without a final newline" "$expected" "$(cat "$PLAN")"

for phase in plan-review worktree-setup implementation pre-commit verification commit pr "done"; do
  seed_plan
  set +e
  printf 'phase: %s\n' "$phase" | "$WRITE" "$PLAN" > /dev/null 2>&1; code=$?
  set -e
  assert_equals "write: accepts phase $phase" "0" "$code"
done

seed_plan
refused "empty stdin" ""
refused "a blank block" $'  \n\n'
refused "a heading in the body" $'phase: pr\n## Log\n'
refused "an unknown phase" $'phase: shipping\n'
refused "two phases in one value" $'phase: commit pr\n'
refused "a block over 40 lines" "$(awk 'BEGIN { for (i = 0; i < 41; i++) print "x" }')"
refused "an unclosed fence in the body" $'next:\n\140\140\140\nls\n'
printf 'no frontmatter\n' > "$PLAN"
refused "a file without frontmatter" $'phase: pr\n'
printf -- '---\nname: p\n---\n## Resume point\n\140\140\140\nnever closed\n## Log\nmust survive\n' > "$PLAN"
refused "an unclosed fence in the old block" $'phase: pr\n'
seed_plan
ln -s "$PLAN" "$WORK/link.md"
cp "$PLAN" "$WORK/before"
set +e
printf 'phase: pr\n' | "$WRITE" "$WORK/link.md" > /dev/null 2>&1; code=$?
set -e
assert_equals "write: refuses a symlink" "1:yes:yes" \
  "$code:$([[ -L "$WORK/link.md" ]] && echo yes):$(cmp -s "$PLAN" "$WORK/before" && echo yes)"
set +e
printf 'x\n' | "$WRITE" "$WORK/absent.md" > /dev/null 2>&1; code=$?
"$WRITE" > /dev/null 2>&1 < /dev/null; code2=$?
set -e
assert_equals "write: missing file or argument fails" "1/1" "$code/$code2"
mkdir -p "$WORK/stub"
printf '#!/bin/sh\nexit 1\n' > "$WORK/stub/mv"
chmod +x "$WORK/stub/mv"
cp "$PLAN" "$WORK/before"
set +e
printf 'phase: pr\n' | PATH="$WORK/stub:$PATH" "$WRITE" "$PLAN" > /dev/null 2>&1; code=$?
set -e
assert_equals "write: a failed move leaves the file and no temp file" "1:yes:" \
  "$code:$(cmp -s "$PLAN" "$WORK/before" && echo yes):$(find "$WORK" -maxdepth 1 -name '.plan.md.*')"

# --head, --limit 0, and the all-words / stopword / partial rules of ranked search.
# Words used here appear in no other fixture.
write_entry private head-fixture knowledge active "headtag" "Head fixture." \
  $'first body line\nsecond body line\nthird body line'
out=$("$SEARCH" head-fixture --head 2)
assert_contains "head: slug header" "$out" "=== head-fixture ==="
assert_contains "head: private banner" "$out" "PRIVATE KB ENTRY"
assert_equals "head: first N body lines, frontmatter skipped, blank counted" \
  $'\nfirst body line' "$(printf '%s\n' "$out" | sed -n '3,$p')"
out=$("$SEARCH" theta-banner-first --head 3)
assert_contains "head: banner-first entry skips to the body" "$out" "## Context"
assert_not_contains "head: banner-first entry prints no frontmatter" "$out" "description:"
for bad in 0 x 01 ""; do
  set +e
  "$SEARCH" head-fixture --head "$bad" >/dev/null 2>"$WORK/err"; code=$?
  set -e
  assert_equals "head: rejects '$bad'" "1:--head needs a positive integer" "$code:$(cat "$WORK/err")"
done
rm -f "$KB_EVENTS_LOG"
"$SEARCH" head-fixture --head 1 > /dev/null
assert_equals "events: --head is an open" "open/head/ok" "$(ev_like)"
set +e
"$SEARCH" q --semantic --head 2 > /dev/null 2>&1; code=$?
set -e
assert_equals "invalid: --semantic --head" "2" "$code"

for i in 01 02 03 04 05 06 07 08 09 10 11 12; do
  write_entry entries "bulk-$i" knowledge active "bulk" "Bulk." "quokka notes"
done
count_bulk() { grep -c 'bulk-'; }
assert_equals "limit: ranked default is 10" "10" "$("$SEARCH" quokka | count_bulk)"
assert_equals "limit: 0 is unlimited, ranked" "12" "$("$SEARCH" quokka --limit 0 | count_bulk)"
assert_equals "limit: 0 is unlimited, exact" "12" "$("$SEARCH" quokka --exact --limit 0 | count_bulk)"
for bad in -1 01 x; do
  set +e
  "$SEARCH" quokka --limit "$bad" >/dev/null 2>"$WORK/err"; code=$?
  set -e
  assert_equals "limit: rejects $bad" "1:--limit needs a non-negative integer without leading zeros" "$code:$(cat "$WORK/err")"
done
: > "$KB/kb_semantic.py"
assert_contains "limit: 0 reaches the semantic backend as no practical cap" \
  "$(argv --semantic q --limit 0)" "--limit 1000000"
rm -f "$KB/kb_semantic.py"

write_entry entries words-both knowledge active "w" "Both." "tamarin and wombat together"
write_entry entries words-one knowledge active "w" "One." "tamarin alone"
write_entry private words-split knowledge active "w" "Split." $'## A\ntamarin here\n\n## B\nwombat there'
out=$("$SEARCH" "tamarin wombat" 2>"$WORK/err")
assert_contains "all words: entry holding both" "$out" "words-both"
assert_contains "all words: words in different sections count" "$out" "words-split"
assert_not_contains "all words: one word is not enough" "$out" "words-one"
assert_not_contains "all words: no partial mark" "$out" "(partial match)"

out=$("$SEARCH" "how do the tamarin wombat" 2>"$WORK/err")
assert_contains "stopwords: ignored" "$out" "words-both"
assert_not_contains "stopwords: not partial" "$out" "(partial match)"
assert_equals "stopwords: noted on stderr" "note: ignored stopwords: how do the" "$(cat "$WORK/err")"
"$SEARCH" "the of" >/dev/null 2>"$WORK/err"
assert_not_contains "stopwords: kept when nothing else remains" "$(cat "$WORK/err")" "ignored stopwords"
"$SEARCH" "the tamarin" --full >/dev/null 2>"$WORK/err"
assert_not_contains "stopwords: listing modes only" "$(cat "$WORK/err")" "ignored stopwords"
out=$("$SEARCH" --exact "the tamarin wombat" 2>&1)
assert_not_contains "stopwords: --exact stays literal" "$out" "ignored stopwords"

out=$("$SEARCH" "tamarin zzzqqq" 2>"$WORK/err")
assert_contains "partial: listed" "$out" "words-one"
assert_contains "partial: marked" "$(printf '%s\n' "$out" | grep words-one)" "(partial match)"
assert_contains "partial: noted on stderr" "$(cat "$WORK/err")" \
  'note: no entry contains every word of "tamarin zzzqqq"; showing partial matches ranked by words matched'
out=$("$SEARCH" "tamarin zzzqqq" --medium 2>/dev/null)
assert_contains "partial: marked in medium" "$out" "(partial match)"
out=$("$SEARCH" "tamarin wombat together zzzqqq" 2>/dev/null)
assert_equals "partial: more words rank higher" "words-both" "$(printf '%s\n' "$out" | first_slug)"
assert_not_contains "partial: under half the words of a 3+ word query is left out" "$out" "words-one"
out=$("$SEARCH" "tamarin zzzqqq yyyqqq xxxqqq" 2>"$WORK/err")
assert_contains "partial: needs half the words of a 3+ word query" "$(cat "$WORK/err")" "listing all entries"
for flag in --full --outline "--head 1" "--section A"; do
  out=$("$SEARCH" "tamarin zzzqqq" $flag 2>"$WORK/err")
  assert_contains "partial: never expands $flag" "$(cat "$WORK/err")" "listing all entries"
  assert_not_contains "partial: no content for $flag" "$out" "==="
done

# Partial ranking: words matched come first; metadata, size and status only order ties.
write_entry entries rank-body knowledge active "r" "Plain." "ibis newt vole toad"
write_entry entries rank-meta knowledge active "r" "About ibis newt vole." "text"
out=$("$SEARCH" "ibis newt vole toad zzzqqq" 2>/dev/null)
assert_equals "partial: more words beat a metadata hit" "rank-body" "$(printf '%s\n' "$out" | first_slug)"
assert_contains "partial: the metadata hit is still listed" "$out" "rank-meta"
write_entry private rank-small knowledge active "r" "Small." "heron stoat"
write_entry private rank-big knowledge active "r" "Big." "heron stoat"
awk 'BEGIN { for (i = 0; i < 1500; i++) print "filler line for a large entry body" }' >> "$KB/private/rank-big.md"
sed -i.bak 's/^date: .*/date: 2026-05-05/' "$KB/private/rank-big.md"
rm -f "$KB/private/rank-big.md.bak"
out=$("$SEARCH" "heron stoat zzzqqq" 2>/dev/null)
assert_equals "partial: a large entry ranks below an equal small one" "rank-small" "$(printf '%s\n' "$out" | first_slug)"
mkdir -p "$WORK/findstub"
printf '#!/bin/sh\necho "$*" >> "%s"\nexec "%s" "$@"\n' "$WORK/find.log" "$(command -v find)" > "$WORK/findstub/find"
chmod +x "$WORK/findstub/find"
PATH="$WORK/findstub:$PATH" "$SEARCH" "ibis newt vole toad zzzqqq" --no-private >/dev/null 2>&1
assert_equals "partial: --no-private sizes no private file" "0" \
  "$(grep -e '-size' "$WORK/find.log" | grep -c '/private' || true)"

# Accented words match whole, with or without the accent in the entry.
write_entry entries accent-on knowledge active "a" "On." "the café menu"
write_entry entries accent-off knowledge active "a" "Off." "a cafe menu"
out=$("$SEARCH" "café menu" 2>"$WORK/err")
assert_contains "accents: finds the accented word" "$out" "accent-on"
assert_contains "accents: finds the plain spelling" "$out" "accent-off"
assert_not_contains "accents: a full match" "$out" "(partial match)"
out=$("$SEARCH" "menu — café" 2>/dev/null)
assert_not_contains "accents: a lone dash is not a required word" "$out" "(partial match)"
assert_contains "accents: dash query still matches" "$out" "accent-on"

# Stopwords are compared without punctuation or contraction endings.
for q in "what's the café menu?" "how? café menu" "should café menu" "why isn't the café menu" "what’s café menu"; do
  out=$("$SEARCH" "$q" 2>"$WORK/err")
  assert_contains "stopwords: finds for '$q'" "$out" "accent-on"
  assert_not_contains "stopwords: full match for '$q'" "$out" "(partial match)"
  assert_not_contains "stopwords: no fallback for '$q'" "$(cat "$WORK/err")" "listing all entries"
done

# --tag, --author and --trigger are exact matches, in their own KB.
FKB="$WORK/fkb"
mkdir -p "$FKB/entries" "$FKB/private"
cp "$SCRIPT_DIR/search-kb.sh" "$SCRIPT_DIR/kb-events.sh" "$FKB/"
# filter_entry SLUG TAGS_LINE EXTRA_FRONTMATTER [TYPE] [DIR]
filter_entry() {
  mkdir -p "$FKB/${5:-entries}"
  printf -- '---\nname: %s\ndescription: Filter fixture.\ntype: %s\ndate: 2026-01-02\nstatus: active\n%s\n%s\n---\n\n## Resume point\nnumbat %s\n' \
    "$1" "${4:-project}" "$2" "$3" "$1" > "$FKB/${5:-entries}/$1.md"
}
filter_entry f-java 'tags: [java, "quoted-tag",  spaced ]' $'author: agent-a\ntrigger: proactive'
filter_entry f-comma "tags: ['c, d', \"e, f\", it's]" 'note: x'
filter_entry f-javascript 'tags: [javascript]' $'author: "agent-b"  \ntrigger: \'requested\''
filter_entry f-bare 'tags: ruby, java' 'author: agent-abc'
filter_entry f-none 'tags: [java]' 'note: agent-a'
filter_entry f-plan 'tags: [java]' 'author: agent-b' plan
filter_entry f-old 'tags: [java]' 'author: agent-b' project private/archive

# filtered ARGS... -> the slugs listed, sorted, on one line.
filtered() {
  "$FKB/search-kb.sh" "$@" 2>/dev/null | { grep -oE 'f-[a-z]+' || true; } | sort -u | tr '\n' ' '
}

assert_equals "tag: exact, not substring" "f-bare f-java f-none " "$(filtered --tag java)"
assert_equals "tag: javascript only" "f-javascript " "$(filtered --tag javascript)"
assert_equals "tag: part of a tag matches nothing" "" "$(filtered --tag jav)"
assert_equals "tag: quoted" "f-java " "$(filtered --tag quoted-tag)"
assert_equals "tag: padded" "f-java " "$(filtered --tag spaced)"
assert_equals "tag: single-quoted with a comma" "f-comma " "$(filtered --tag 'c, d')"
assert_equals "tag: double-quoted with a comma" "f-comma " "$(filtered --tag 'e, f')"
assert_equals "tag: half a quoted tag matches nothing" "" "$(filtered --tag c)"
assert_equals "tag: apostrophe mid-word" "f-comma " "$(filtered --tag "it's")"
assert_equals "tag: first tag of an unbracketed list" "f-bare " "$(filtered --tag ruby)"
assert_equals "author: listing" "f-java " "$(filtered --author agent-a)"
assert_equals "author: quoted value" "f-javascript " "$(filtered --author agent-b)"
assert_equals "trigger: listing" "f-java " "$(filtered --trigger proactive)"
assert_equals "trigger: quoted value" "f-javascript " "$(filtered --trigger requested)"
assert_equals "author and trigger: both must hold" "" "$(filtered --author agent-a --trigger requested)"
assert_equals "author: ranked search" "f-java " "$(filtered numbat --author agent-a)"
assert_equals "trigger: ranked search" "f-javascript " "$(filtered numbat --trigger requested)"
assert_equals "author: partial match" "f-java " "$(filtered numbat nosuchword --author agent-a)"
assert_equals "author: zero-hit fallback listing" "f-java " "$(filtered nosuchword --author agent-a)"
assert_equals "author: --exact" "f-javascript " "$(filtered numbat --exact --author agent-b)"
assert_equals "author: --resume" "f-plan " "$(filtered numbat --resume --author agent-b)"
assert_equals "author: --include-archive" "f-javascript f-old " "$(filtered numbat --include-archive --author agent-b)"
assert_equals "author: slug read passes" "f-java " "$(filtered f-java --full --author agent-a)"
assert_equals "author: slug read excluded" "" "$(filtered f-java --full --author agent-b)"
assert_contains "author: slug read excluded note" \
  "$("$FKB/search-kb.sh" f-java --full --author agent-b 2>&1)" "active filters exclude it"

# KB_CACHE_DIR takes every file the script writes, so the kb/ tree may be read-only.
RKB="$WORK/ro-kb"
RCACHE="$WORK/ro-cache/nested"
mkdir -p "$RKB/entries/archive" "$RKB/private"
cp "$SCRIPT_DIR/search-kb.sh" "$SCRIPT_DIR/kb-events.sh" "$RKB/"
printf -- '---\nname: r-live\ndescription: live fixture\ntype: project\ndate: 2026-01-02\nstatus: active\n---\n\n## Notes\nThe okapi grazes.\n' > "$RKB/entries/r-live.md"
printf -- '---\nname: r-old\ndescription: archived fixture\ntype: project\ndate: 2026-01-02\nstatus: done\n---\n\n## Notes\nThe okapi retired.\n' > "$RKB/entries/archive/r-old.md"

# A bare mktemp can ignore TMPDIR (macOS), so record what each call was given.
mkdir -p "$WORK/mktempshim"
printf '#!/bin/sh\nprintf "mktemp %%s\\n" "$*" >> "%s"\nexec "%s" "$@"\n' "$WORK/mktemp.log" "$(command -v mktemp)" > "$WORK/mktempshim/mktemp"
chmod +x "$WORK/mktempshim/mktemp"

tree_of() { (cd "$1" && find . | LC_ALL=C sort); }
# cached ARGS... -> output and exit status of a search on the read-only KB.
cached() {
  local rc=0
  env -u KB_USAGE_LOG KB_CACHE_DIR="$RCACHE" PATH="$WORK/mktempshim:$PATH" "$RKB/search-kb.sh" "$@" 2>&1 || rc=$?
  echo "rc=$rc"
}

before=$(tree_of "$RKB")
chmod -R a-w "$RKB"
out=$(cached okapi)
assert_contains "cache dir: ranked search on a read-only kb" "$out" "r-live"
assert_contains "cache dir: ranked search exits 0" "$out" "rc=0"
out=$(cached r-live --full)
assert_contains "cache dir: --full" "$out" "The okapi grazes."
assert_contains "cache dir: --full exits 0" "$out" "rc=0"
out=$(cached okapi --section notes)
assert_contains "cache dir: --section" "$out" "=== r-live ==="
assert_contains "cache dir: --section exits 0" "$out" "rc=0"
out=$(cached okapi --include-archive --all)
assert_contains "cache dir: --include-archive" "$out" "r-old [archived]"
out=$(cached --rebuild-index okapi)
assert_contains "cache dir: --rebuild-index" "$out" "rc=0"
chmod -R u+w "$RKB"
assert_equals "cache dir: kb tree gains no file" "$before" "$(tree_of "$RKB")"
assert_equals "cache dir: holds the index and usage log only" "index.db index.tsv usage.log " "$(ls -A "$RCACHE" 2>/dev/null | tr '\n' ' ')"
assert_equals "cache dir: every temp file is made inside it" "" "$(grep -v "^mktemp $RCACHE/" "$WORK/mktemp.log" 2>/dev/null || true)"

write_entry ../ro-kb/entries r-new project active "" "added later" "The okapi returns."
assert_contains "cache dir: a new entry is picked up" "$(cached okapi)" "r-new"

env -u KB_USAGE_LOG "$RKB/search-kb.sh" r-live --full >/dev/null
assert_equals "cache dir unset: index and usage log stay in the kb" "yes" \
  "$([[ -f "$RKB/index.tsv" && -f "$RKB/usage.log" ]] && echo yes || echo no)"

echo ""
echo "$((TESTS - FAILURES))/$TESTS passed"
[[ "$FAILURES" -eq 0 ]]
