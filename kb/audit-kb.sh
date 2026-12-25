#!/usr/bin/env bash
# audit-kb.sh — Audit knowledge base for stale entries and promotion candidates
# Usage: audit-kb.sh [--dry-run|--apply] [--no-private|--only-private] [--feedback-dupes]
# --feedback-dupes only lists evergreen entries sharing 2+ tags, then exits 0.
# PLAN_MAX_BYTES (default 40960) sets the OVERSIZED plan limit.

set -euo pipefail

KB_ROOT="$(cd "$(dirname "$0")" && pwd)"
PUBLIC_DIR="$KB_ROOT/entries"
PRIVATE_DIR="${KB_PRIVATE_DIR:-$KB_ROOT/private}"
LOG="$KB_ROOT/audit-log.txt"
DRY_RUN=true
VISIBILITY=""  # "" = both | public | private
FEEDBACK_DUPES=false

while [[ $# -gt 0 ]]; do
  case $1 in
    --apply)        DRY_RUN=false; shift ;;
    --dry-run)      DRY_RUN=true;  shift ;;
    --no-private)   VISIBILITY="public";  shift ;;
    --only-private) VISIBILITY="private"; shift ;;
    --feedback-dupes) FEEDBACK_DUPES=true; shift ;;
    *)              shift ;;
  esac
done

TODAY=$(date +%Y-%m-%d)
stale_count=0
review_count=0
untagged_count=0
nested_count=0
missing_count=0
long_desc_count=0
invalid_critical_count=0
over_budget_count=0
dup_count=0
unfiled_count=0
misfiled_count=0
MAX_DESC_CHARS=300
PLAN_MAX_BYTES=${PLAN_MAX_BYTES:-40960}
oversized_count=0
noresume_count=0
badphase_count=0
# Keep in sync with write-resume-block.sh.
VALID_PHASES="plan-review worktree-setup implementation pre-commit verification commit pr done"

# One record per file: fields split by US (\037), newlines inside a value by RS
# (\036). One awk per store, because exec is slow on some machines.
READ_ENTRIES='
  # Test membership before assigning: mawk creates val[key] before it evaluates
  # the right-hand side.
  function add(key, value) {
    if (key in val) val[key] = val[key] "\n" value
    else val[key] = value
  }
  function field(key,    v) {
    v = (key in val) ? val[key] : ""
    sub(/\n+$/, "", v)
    gsub(/[\036\037]/, "?", v)
    gsub(/\n/, "\036", v)
    return v
  }
  function fenced(line,    n) {
    sub(/^ ? ? ?/, "", line)
    if (match(line, /^(```+|~~~+)/)) {
      n = RLENGTH
      if (fc == "") { fc = substr(line, 1, 1); fl = n; return 1 }
      if (substr(line, 1, 1) == fc && n >= fl && substr(line, n + 1) ~ /^[ \t\r]*$/) { fc = ""; return 1 }
    }
    return fc != ""
  }
  function entry(path,    line, rc, nr, found, fm, fence, block, done, phase, v, len, i) {
    split("", val)
    fc = ""; fl = 0
    while ((rc = (getline line < path)) > 0) {
      nr++
      if (!done) {
        if (nr == 1 && line == "---") fm = 1
        else if (fm == 1) { if (line == "---") fm = 0 }
        else {
          fence = fenced(line)
          if (!fence && line ~ /^## /) { if (block) done = 1; else if (line ~ /^## Resume point/) block = 1 }
          else if (block && line ~ /^phase:/) {
            v = line
            sub(/^phase: */, "", v); sub(/[ \t\r]+$/, "", v); gsub(/[\036\037]/, "?", v); phase = v; done = 1
          }
        }
      }
      if (line == "---") { found++; continue }
      if (found != 1) continue
      v = line
      if (line ~ /^status:/)      { sub(/status: */, "", v); add("status", v) }
      else if (line ~ /^expires:/) { sub(/expires: */, "", v); add("expires", v) }
      else if (line ~ /^name:/)    { sub(/name: *"*/, "", v); sub(/"$/, "", v); add("name", v) }
      else if (line ~ /^type:/)    { sub(/type: */, "", v); add("type", v) }
      else if (line ~ /^tags:/)    { sub(/tags: *\[/, "", v); sub(/\]/, "", v); add("tags", v) }
      else if (line ~ /^description:/) { sub(/description: *"*/, "", v); sub(/"$/, "", v); add("desc", v) }
      else if (line ~ /^critical:/) {
        if ("critical" in val) continue
        sub(/^critical:[ \t\r\f\v]*/, "", v); sub(/[ \t\r\f\v]*$/, "", v)
        if (v ~ /^".*"$/) v = substr(v, 2, length(v) - 2)
        if (v ~ /^\047.*\047$/) v = substr(v, 2, length(v) - 2)
        add("critical", v)
      }
      else if (line ~ /^[ \t\r\f\v]+type:/ && !("nested" in val)) { sub(/.*type: */, "", v); add("nested", v) }
    }
    if (rc < 0) { print "audit-kb: cannot read " path > "/dev/stderr"; exit 2 }
    close(path)
    # Characters, not bytes: drop the UTF-8 continuation bytes before counting.
    v = (("desc" in val) ? val["desc"] : "")
    sub(/\n+$/, "", v)
    gsub(/[\200-\277]/, "", v)
    len = length(v)
    # print, not printf: mawk limits the size of a printf result.
    print field("status"), field("expires"), field("name"), field("type"), field("tags"), field("desc"), len, \
      (("critical" in val) ? 1 : 0), field("critical"), (("nested" in val) ? 1 : 0), field("nested"), \
      (block ? "block " phase : "none"), "."
  }
  BEGIN { OFS = "\037"; for (i = 1; i < ARGC; i++) entry(ARGV[i]) }'

US=$'\037'
RSEP=$'\036'
NL=$'\n'

# Sets FILES to the entries of a store and RECORDS to one record for each.
read_store() {
  local f
  FILES=()
  RECORDS=""
  # The live corpus folders; search-kb.sh reads the same ones.
  for f in "$1"/*.md "$1"/rules/*.md "$1"/projects/*/*.md; do
    [[ -f "$f" ]] || continue
    case "${f##*/}" in AGENTS.md|README.md) continue ;; esac
    FILES+=("$f")
  done
  [[ ${#FILES[@]} -gt 0 ]] || return 0
  RECORDS=$(LC_ALL=C awk "$READ_ENTRIES" "${FILES[@]}")
}

# Reads the next record from fd 3 into the entry variables.
next_record() {
  IFS="$US" read -r status expires title type tags desc desc_len has_critical critical has_nested nested state _ <&3
  status=${status//$RSEP/$NL}; expires=${expires//$RSEP/$NL}; title=${title//$RSEP/$NL}
  type=${type//$RSEP/$NL}; tags=${tags//$RSEP/$NL}; desc=${desc//$RSEP/$NL}
  # The only value used in arithmetic, which would execute a $(...) inside it.
  if [[ ! "$desc_len" =~ ^[0-9]+$ ]]; then
    echo "audit-kb: malformed record" >&2
    exit 2
  fi
}

# Both entry stores — auditing only entries/ after the public/private split would
# silently skip half the KB and report a clean bill of health for the other half.
SCAN_DIRS=()
for d in "$PUBLIC_DIR" "$PRIVATE_DIR"; do
  [[ -d "$d" ]] || continue
  v="public"; [[ "$d" == "$PRIVATE_DIR" ]] && v="private"
  [[ -n "$VISIBILITY" ]] && [[ "$VISIBILITY" != "$v" ]] && continue
  SCAN_DIRS+=("$d")
done

if [[ "$FEEDBACK_DUPES" == true ]]; then
  echo "=== Evergreen Tag-Overlap Audit: $TODAY ==="
  echo ""
  # bash 3.2 treats an empty array as unset under set -u.
  for dir in ${SCAN_DIRS[@]+"${SCAN_DIRS[@]}"}; do
    suffix=""; [[ "$dir" == "$PRIVATE_DIR" ]] && suffix=" [private]"
    read_store "$dir"
    [[ ${#FILES[@]} -gt 0 ]] || continue
    for f in "${FILES[@]}"; do
      next_record
      case "$type" in feedback|user|reference|preference) ;; *) continue ;; esac
      [[ "$status" == "active" ]] || continue
      printf '%s\t%s\n' "${f#"$dir"/}$suffix" "$tags"
    done 3<<<"$RECORDS"
  done | awk -F '\t' '
    {
      file[++n] = $1
      list = $2
      gsub(/["\047 ]/, "", list)
      count = split(list, part, ",")
      for (i = 1; i <= count; i++) if (part[i] != "") has[n, part[i]] = 1
    }
    END {
      for (key in has) { split(key, k, SUBSEP); tags[k[1]] = tags[k[1]] "," k[2] }
      for (a = 1; a <= n; a++) {
        count = split(tags[a], part, ",")
        for (b = a + 1; b <= n; b++) {
          shared = 0
          for (i = 1; i <= count; i++) if (part[i] != "" && (b, part[i]) in has) shared++
          if (shared < 2) continue
          printf "  MERGE CANDIDATE (shared %d tags):\n         %s\n         %s\n\n", shared, file[a], file[b]
          found++
        }
      }
      printf "=== Summary ===\n  Evergreen entries scanned: %d\n", n
      printf "  Merge candidates (2+ shared tags): %d\n", found
    }'
  exit 0
fi

# An expiry before this day is more than 90 days old.
PRUNE_CUTOFF=$(date -v-90d +%Y-%m-%d 2>/dev/null || date -d "$TODAY - 90 days" +%Y-%m-%d 2>/dev/null || echo "")

is_past_prune() {
  # A real calendar date needs no date call; anything else goes to date, which
  # decides what it accepts.
  if [[ "$1" =~ ^[0-9]{4}-((0[1-9]|1[0-2])-(0[1-9]|1[0-9]|2[0-8])|(0[13-9]|1[0-2])-(29|30)|(0[13578]|1[02])-31)$ ]]; then
    [[ -n "$PRUNE_CUTOFF" && "$1" < "$PRUNE_CUTOFF" ]]
    return
  fi
  local prune_date
  prune_date=$(date -v+90d -j -f "%Y-%m-%d" "$1" +%Y-%m-%d 2>/dev/null || \
    date -d "$1 + 90 days" +%Y-%m-%d 2>/dev/null || echo "")
  [[ -n "$prune_date" && "$prune_date" < "$TODAY" ]]
}

echo "=== Knowledge Base Audit: $TODAY ==="
echo ""

for dir in "${SCAN_DIRS[@]}"; do
vis="public"; [[ "$dir" == "$PRIVATE_DIR" ]] && vis="private"
read_store "$dir"
[[ ${#FILES[@]} -gt 0 ]] || continue
for f in "${FILES[@]}"; do
  next_record

  rel="${f#"$dir"/}"
  fname="$rel"
  [[ "$vis" == "private" ]] && fname="$fname [private]"

  # search-kb.sh --brief shows the description as the only routing text, --type
  # filters on type, and name is the slug. An entry missing any of them is
  # effectively unroutable, so this is the one check that fails the audit. Empty
  # means empty after stripping quotes/whitespace (`name: ""` counts). Runs before
  # the evergreen `continue` below so every entry type is covered.
  missing=""
  [[ -z "${title//[[:space:]\"\']/}" ]] && missing="$missing name"
  [[ -z "${type//[[:space:]\"\']/}" ]] && missing="$missing type"
  [[ -z "${desc//[[:space:]\"\']/}" ]] && missing="$missing description"
  if [[ -n "$missing" ]]; then
    echo "  MISSING METADATA: $fname"
    echo "         Missing or empty:${missing}"
    echo "         Unroutable — search-kb.sh needs name (slug), type (--type) and description (--brief)."
    echo ""
    missing_count=$((missing_count + 1))
  fi

  # Long descriptions bloat every --brief result row, which is the routing text
  # loaded into context. Warn only. Count characters, not bytes: descriptions
  # carry em-dashes (READ_ENTRIES does).
  if [[ "$desc_len" -gt "$MAX_DESC_CHARS" ]]; then
    echo "  LONG DESCRIPTION: $fname"
    echo "         ${desc_len} chars (max ${MAX_DESC_CHARS}) — sharpen to the load-bearing point."
    echo ""
    long_desc_count=$((long_desc_count + 1))
  fi

  # Only a literal true is honoured at session start, so "yes" or "True" would
  # silently never be injected. Quotes are stripped as kbentry.py strips them.
  if [[ "$has_critical" == 1 ]]; then
    critical=${critical//$RSEP/$NL}
    if [[ "$critical" != "true" && "$critical" != "false" ]]; then
      echo "  INVALID CRITICAL: $fname"
      echo "         critical: must be true or false (found '$critical')."
      echo ""
      invalid_critical_count=$((invalid_critical_count + 1))
    fi
  fi

  # An entry carrying `metadata:\n  type: X` instead of a top-level `type: X` is
  # invisible to search-kb.sh's --type/--tag filters AND to this audit's own
  # checks below, which both read the flat key. That schema comes from Claude
  # Code's built-in auto-memory format; entries written or migrated from it slip
  # through with a real rule nobody can retrieve. never-commit-to-main sat like
  # that and never surfaced under the `--type feedback` lookup AGENTS.md marks MUST.
  if [[ -z "$type" && "$has_nested" == 1 ]]; then
    echo "  NESTED SCHEMA: $fname"
    echo "         \"$title\""
    echo "         type is nested under metadata: (found '$nested') — invisible to --type/--tag lookups."
    echo "         Fix: move it to a top-level 'type: $nested' key."
    echo ""
    nested_count=$((nested_count + 1))
  fi

  # A type:feedback/user/reference/preference entry with no tags is invisible to
  # the --type + --tag trigger patterns in AGENTS.md (e.g. "--type feedback --tag
  # slack") — it only surfaces via --type alone, which nothing in AGENTS.md queries
  # bare. Flag it regardless of staleness rules below.
  case "$type" in
    feedback|user|reference|preference)
      if [[ -z "${tags//[[:space:]]/}" ]]; then
        echo "  UNTAGGED $type: $fname"
        echo "         \"$title\""
        echo "         No tags — invisible to --type + --tag trigger lookups"
        echo ""
        untagged_count=$((untagged_count + 1))
      fi
      ;;
  esac

  # Filing checks. A top-level entry is only unfiled, never also misfiled.
  misfiled=""
  case "$rel" in
    rules/*)
      case "$type" in project|knowledge|plan) misfiled="type $type does not belong in rules/" ;; esac ;;
    projects/*)
      case "$type" in feedback|user|reference|preference) misfiled="type $type belongs in rules/" ;; esac ;;
    *)
      echo "  UNFILED: $fname"
      echo "         Top level of the store: move it to rules/ or projects/<name>/."
      echo ""
      unfiled_count=$((unfiled_count + 1))
      ;;
  esac
  if [[ -n "$misfiled" ]]; then
    echo "  MISFILED: $fname"
    echo "         $misfiled."
    echo ""
    misfiled_count=$((misfiled_count + 1))
  fi

  if [[ "$type" == "plan" ]]; then
    # Redirected, so a newline in the name cannot split the output; BSD pads it.
    bytes=$(wc -c < "$f")
    bytes=${bytes//[[:space:]]/}
    if [[ "$bytes" -gt "$PLAN_MAX_BYTES" ]]; then
      echo "  OVERSIZED plan: $fname"
      echo "         ${bytes} bytes (limit ${PLAN_MAX_BYTES}): prune the ## Log section."
      echo ""
      oversized_count=$((oversized_count + 1))
    fi
    phase="${state#block }"
    if [[ "$state" == "none" ]]; then
      echo "  NO RESUME BLOCK: $fname"
      echo "         Add '## Resume point' with write-resume-block.sh."
      echo ""
      noresume_count=$((noresume_count + 1))
    elif [[ -n "$phase" && ( "$phase" == *" "* || " $VALID_PHASES " != *" $phase "* ) ]]; then
      echo "  UNPARSEABLE PHASE: $fname"
      echo "         phase: '$phase' is not one of: $VALID_PHASES"
      echo ""
      badphase_count=$((badphase_count + 1))
    fi
  fi

  # feedback/user/reference entries are durable facts, not session logs — they
  # don't decay on a 90-day clock, so skip staleness aging regardless of expires.
  case "$type" in feedback|user|reference|preference) continue ;; esac

  # Check active entries past expiry
  if [[ "$status" == "active" ]] && [[ -n "$expires" ]] && [[ "$expires" < "$TODAY" ]]; then
    echo "  STALE: $fname"
    echo "         \"$title\""
    echo "         Expired: $expires"
    echo ""
    stale_count=$((stale_count + 1))
    if [[ "$DRY_RUN" == false ]]; then
      if ! LC_ALL=C sed -i.bak "s/^status: active/status: stale/" "$f"; then
        rm -f "$f.bak"
        echo "audit-kb: failed to mark $f stale" >&2
        exit 1
      fi
      rm -f "$f.bak"
      echo "$(date +%Y-%m-%d) | STALE | $fname | Expired $expires" >> "$LOG"
    fi
  fi

  # Check stale entries past 90 extra days (candidates for pruning)
  if [[ "$status" == "stale" ]] && [[ -n "$expires" ]]; then
    if is_past_prune "$expires"; then
      echo "  PRUNE CANDIDATE: $fname"
      echo "         \"$title\""
      echo "         Stale since: $expires"
      echo ""
      review_count=$((review_count + 1))
    fi
  fi
done 3<<<"$RECORDS"
done

# A slug is the file name minus .md, and --full and [[links]] resolve by it alone,
# so it must be unique across both stores, archives included.
slug_dirs=()
for dir in "${SCAN_DIRS[@]}"; do
  slug_dirs+=("$dir" "$dir/rules" "$dir"/projects/* "$dir/archive" "$dir/archive/rules" "$dir"/archive/projects/*)
done

duplicates=$(
  for folder in "${slug_dirs[@]}"; do
    for f in "$folder"/*.md; do
      [[ -f "$f" ]] || continue
      slug="${f##*/}"
      # bash 3.2 needs the opening parenthesis: case inside $( ).
      case "$slug" in (AGENTS.md|README.md) continue ;; esac
      printf '%s\t%s\n' "${slug%.md}" "${f#"$KB_ROOT"/}"
    done
  done | awk -F '\t' '
    !($1 in paths) { order[++n] = $1; paths[$1] = $2; next }
    { paths[$1] = paths[$1] ", " $2; dup[$1] = 1 }
    END { for (i = 1; i <= n; i++) if (order[i] in dup) print "DUPLICATE SLUG: " order[i] " (" paths[order[i]] ")" }'
)
if [[ -n "$duplicates" ]]; then
  echo "$duplicates" | sed 's/^/  /'
  echo ""
  dup_count=$(echo "$duplicates" | wc -l | tr -d ' ')
fi

# Mandatory rules are never truncated at session start, so oversubscription can
# only be caught here. Informational: a failure must not fail the audit.
KB_PY="${KB_HOOK_PYTHON:-python3}"
if [[ -f "$KB_ROOT/kb_context.py" ]] && "$KB_PY" -c 'import sys; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1; then
  audit_args=(audit --kb-root "$KB_ROOT" --private-dir "$PRIVATE_DIR")
  [[ -n "$VISIBILITY" ]] && audit_args+=(--visibility "$VISIBILITY")
  budget_warnings=$(PYTHONDONTWRITEBYTECODE=1 "$KB_PY" -B "$KB_ROOT/kb_context.py" "${audit_args[@]}" 2>/dev/null || true)
  if [[ -n "$budget_warnings" ]]; then
    echo "$budget_warnings" | sed 's/^/  /'
    echo ""
    over_budget_count=$(echo "$budget_warnings" | grep -c '^WARN:' || true)
  fi
fi

echo "=== Summary ==="
echo "  Scanned: $(for d in "${SCAN_DIRS[@]}"; do basename "$d"; done | tr '\n' ' ')"
echo "  Stale entries marked: $stale_count"
echo "  Prune candidates:     $review_count"
echo "  Untagged evergreen entries (invisible to trigger lookups): $untagged_count"
echo "  Nested-schema entries (type: under metadata:, invisible to --type):  $nested_count"
echo "  Missing metadata (name/type/description absent or empty, FAILS audit): $missing_count"
echo "  Long descriptions (> $MAX_DESC_CHARS chars, warning only): $long_desc_count"
echo "  Invalid critical: values (not true/false, warning only): $invalid_critical_count"
echo "  Mandatory context over budget (warning only): $over_budget_count"
echo "  Duplicate slugs (FAILS audit): $dup_count"
echo "  Unfiled entries (warning only): $unfiled_count"
echo "  Misfiled entries (warning only): $misfiled_count"
echo "  Oversized plan entries (> $PLAN_MAX_BYTES bytes, warning only): $oversized_count"
echo "  Plan entries with no ## Resume point (warning only): $noresume_count"
echo "  Resume blocks with an unparseable phase (warning only): $badphase_count"
if [[ "$DRY_RUN" == true ]] && [[ $stale_count -gt 0 ]]; then
  echo ""
  echo "  Run with --apply to mark stale entries."
fi
echo ""
echo "  Promotion note: Review stale entries. If content is fully captured"
echo "  in a skill or reference, update status: promoted and promoted_to: <path>."

# Only missing metadata and duplicate slugs fail the audit; the rest is informational.
[[ $missing_count -eq 0 && $dup_count -eq 0 ]] || exit 1
