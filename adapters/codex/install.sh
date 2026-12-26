#!/usr/bin/env bash
#
# Codex CLI install. Usage: install.sh [--dry-run] [--links-only] [--replace-generated | --restore-generated]
# Run by the repo-root install.sh; safe to run on its own.
#   --links-only          render and link, leave config.toml alone; exit 1 unless the hooks and the rules are in place
#   --replace-generated   record the links of the old generated layout, then replace them
#   --restore-generated   put the recorded links and config.toml back

set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd -P)
CONFIG_DIR="$HOME/.config/mnemosyne"
# The root that owns the links: the repo-root install.sh sets it (the previous root, or this clone on a fresh machine or --adopt); run alone, the alias file names it.
OWNER_ROOT="${MNEMOSYNE_OWNER_ROOT-$(head -n 1 "$CONFIG_DIR/root" 2>/dev/null || true)}"
CODEX_SRC="$ROOT/adapters/codex"
CODEX_DIR="${CODEX_HOME:-$HOME/.codex}"
# Codex's user skills dir. Other tools share it, so each skill gets its own link.
SKILLS_DIR="$HOME/.agents/skills"
export MNEMOSYNE_CODEX_STATE="${MNEMOSYNE_CODEX_STATE:-$CONFIG_DIR/state/codex}"
STATE="${MNEMOSYNE_CODEX_STATE%/}"
OUT="$STATE/out"
RECORD="$STATE/replaced-links.tsv"
# "path<TAB>backup" of the plain files that were moved aside while a record exists.
MOVED="$STATE/moved-aside.tsv"
TAB=$'\t'
# shellcheck source=/dev/null
source "$ROOT/kb/clone.sh"
# shellcheck source=/dev/null
source "$ROOT/adapters/claude/overlay-lib.sh"
# shellcheck source=/dev/null
source "$CODEX_SRC/find-python.sh"

DRY_RUN=0 LINKS_ONLY=0 REPLACE=0 RESTORE=0 RECORDING=0
# Newline-framed lists: paths a dry run said it would change, and directory links it would replace.
PLANNED=$'\n' REPLACED_DIRS=$'\n'
PARTIAL=0 NOTHING=0 KEPT=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    --links-only) LINKS_ONLY=1 ;;
    --replace-generated) REPLACE=1 ;;
    --restore-generated) RESTORE=1 ;;
    *) echo "install.sh: unknown argument: $arg" >&2; exit 2 ;;
  esac
done
[[ -n "${MNEMOSYNE_DRY_RUN:-}" && "${MNEMOSYNE_DRY_RUN}" != 0 ]] && DRY_RUN=1

info ()    { printf '\r  [ \033[00;34m..\033[0m ] %s\n' "$1"; }
success () { printf '\r\033[2K  [ \033[00;32mOK\033[0m ] %s\n' "$1"; }
warn ()    { printf '\r  [ \033[00;33mWARN\033[0m ] %s\n' "$1" >&2; }
INCOMPLETE=0
# A warning for work that was tried and failed; a foreign entry that is skipped on purpose takes warn.
failed () { INCOMPLETE=1; warn "$1"; }
# The repo-root install.sh already warned once that another root owns the install; its children only report.
other_root_note () { if [[ -n "${MNEMOSYNE_OWNER_ROOT+set}" ]]; then info "$1"; else warn "$1"; fi; }

# True when $1 is another mnemosyne clone's link for the item $2 is (same path below the root).
other_root_link () {
  local current="$1" src="$2" rel="${2#"$ROOT"/}"
  [[ "$current" != "$src" && "$current" == */"$rel" ]] && is_mnemosyne_root "${current%/"$rel"}"
}

# True when $1, a link target, is below STATE/out, under any spelling of STATE.
in_state_out () {
  [[ "$1" == */out/* ]] || return 1
  local state="${1%/out/*}"
  [[ "$state/out" == "$OUT" || "$state" -ef "$STATE" ]]
}

# True when $1 is a link target of the old generated layout: <dir>/out/<item>, made by another generator.
old_generated () {
  [[ "$1" == /*/out/* ]] || return 1
  ! in_state_out "$1" || return 1
  local dir="${1%/out/*}"
  [[ -f "$dir/out/.cdx-generated" || ( ! -e "$dir/out" && "$dir" == */codex ) ]]
}

# True when the link target $1 is ours to repoint. $2 is the item's path below a clone, empty when it has none.
ours () {
  ! in_state_out "$1" || return 0
  [[ "$REPLACE" != 1 ]] || ! old_generated "$1" || return 0
  [[ -n "$2" ]] || return 1
  [[ "$1" == "$ROOT/$2" ]] || other_root_link "$1" "$ROOT/$2"
}

# True when $1 is a whole directory linked into the old generated layout.
old_dir_link () {
  [[ -L "$1" ]] && old_generated "$(readlink "$1")"
}

# Every link in the places this installer writes to.
codex_links () {
  local link
  for link in "$CODEX_DIR"/* "$CODEX_DIR"/rules/* "$CODEX_DIR"/agents/* "$SKILLS_DIR"/*; do
    [[ -L "$link" ]] || continue
    # What is behind an old directory link belongs to the old generator.
    [[ "$link" != "$CODEX_DIR"/*/* ]] || ! old_dir_link "${link%/*}" || continue
    printf '%s\n' "$link"
  done
}

# "path<TAB>target" of every link of the old generated layout.
old_links () {
  local link target
  while IFS= read -r link; do
    target=$(readlink "$link")
    ! old_generated "$target" || printf '%s\t%s\n' "$link" "$target"
  done < <(codex_links)
}

# Adds "path<TAB>target" rows from stdin to the record. The first row of a path wins, so a rerun keeps the original.
record_rows () {
  local tmp
  (umask 077 && mkdir -p "$STATE")
  tmp=$(mktemp "$RECORD.XXXXXX")
  { [[ ! -f "$RECORD" ]] || cat "$RECORD"; cat; } | awk -F '\t' '!seen[$1]++' >"$tmp"
  mv "$tmp" "$RECORD"
}

record_move () { # path, where it goes
  (umask 077 && mkdir -p "$STATE")
  grep -qxF -- "$1$TAB$2" "$MOVED" 2>/dev/null || (umask 077 && printf '%s\t%s\n' "$1" "$2" >>"$MOVED")
}

# Drops the earlier rows of $1: a restore brings back $2, the latest file moved aside from there.
retire_moves () {
  local path backup rows="" older=0
  while IFS="$TAB" read -r path backup; do
    if [[ "$path" == "$1" && "$backup" != "$2" ]]; then
      older=1
      [[ ! -e "$backup" && ! -L "$backup" ]] \
        || info "your older file stays at $backup: a restore brings back the later one, $2"
      continue
    fi
    rows="$rows$path$TAB$backup"$'\n'
  done <"$MOVED"
  [[ "$older" != 1 ]] || keep_rows "$rows" "$MOVED"
}

remove_link () { # link, what it is
  if [[ "$DRY_RUN" == 1 ]]; then
    PLANNED="$PLANNED$1"$'\n'
    info "would remove $2 $1"
    return 0
  fi
  if ! rm "$1"; then
    failed "could not remove $2 $1"
    return 0
  fi
  info "removed $2 $1"
}

# Link $2 -> $1; $3 as in ours. Never replaces anything that is not ours: such an entry is skipped with a warning.
# Fails when the link is not in place afterwards (in a dry run: would not be).
link_one () {
  local src="$1" dst="$2" rel="$3" current
  if [[ "$DRY_RUN" == 1 && "$REPLACED_DIRS" == *$'\n'"${dst%/*}"$'\n'* ]]; then
    info "would link $dst -> $src"
    return 0
  fi
  if [[ -L "$dst" ]]; then
    current=$(readlink "$dst")
    if [[ "$current" == "$src" ]]; then
      success "$dst: ok, already linked"
    elif ours "$current" "$rel"; then
      if [[ "$DRY_RUN" == 1 ]]; then
        PLANNED="$PLANNED$dst"$'\n'
        info "would relink $dst -> $src (was $current)"
        return 0
      fi
      if ! ln -sfn "$src" "$dst"; then
        failed "could not relink $dst -> $src (was $current)"
        return 1
      fi
      success "$dst -> $src relinked (was $current)"
    elif [[ -e "$dst" && "$dst" -ef "$src" ]]; then
      success "$dst: ok, already the same file"
    elif [[ ! -e "$dst" && -n "$rel" && -e "$ROOT/$rel" && "$current" == */"$rel" ]]; then
      # A clone that is gone. The item's path must match: other tools share these dirs.
      if [[ "$DRY_RUN" == 1 ]]; then
        info "would replace dangling link $dst (was -> $current)"
        return 0
      fi
      if ! ln -sfn "$src" "$dst"; then
        failed "could not replace dangling link $dst (was -> $current)"
        return 1
      fi
      info "replaced dangling link $dst (was -> $current)"
    else
      warn "$dst is a symlink to $current, not $src; skipped"
      return 1
    fi
    return 0
  fi
  if [[ -e "$dst" ]]; then
    if [[ "$dst" -ef "$src" ]]; then
      success "$dst: ok, already the same file"
      return 0
    fi
    warn "$dst exists and is not a symlink; skipped"
    return 1
  fi
  if [[ "$DRY_RUN" == 1 ]]; then
    info "would link $dst -> $src"
    return 0
  fi
  # Before the link: a restore removes what a replace run added.
  [[ "$RECORDING" != 1 ]] || printf '%s\t-\n' "$dst" | record_rows
  if ! ln -s "$src" "$dst"; then
    failed "could not link $dst -> $src"
    return 1
  fi
  success "$dst -> $src linked"
}

# link_one, after moving a plain file at $2 aside. $4 is added to the message about the move.
link_over_file () {
  local src="$1" dst="$2" rel="$3" note="${4:-}" backup="" status=0
  if [[ -f "$dst" && ! -L "$dst" ]]; then
    backup="$dst.pre-mnemosyne"
    if [[ -e "$backup" || -L "$backup" ]]; then
      backup="$backup.$(date +%Y%m%d%H%M%S)"
    fi
    if [[ "$DRY_RUN" == 1 ]]; then
      info "would move existing $dst to $backup$note"
      info "would link $dst -> $src"
      return 0
    fi
    # Also without a replace record: rows that a restore kept are still to come back.
    [[ "$RECORDING" != 1 && ! -s "$MOVED" ]] || record_move "$dst" "$backup"
    if ! mv "$dst" "$backup"; then
      failed "could not move $dst to $backup: ${dst##*/} not linked"
      return 1
    fi
    if [[ -n "$note" ]]; then warn "moved existing $dst to $backup$note"; else info "moved existing $dst to $backup"; fi
  fi
  link_one "$src" "$dst" "$rel" || status=1
  # Only now: after a failed move or link, the earlier row is still the one to restore.
  [[ "$status" != 0 || -z "$backup" || ! -s "$MOVED" ]] || retire_moves "$dst" "$backup"
  # The link failed: Codex must not lose the file it had.
  if [[ -n "$backup" && ! -e "$dst" && ! -L "$dst" ]]; then
    if mv "$backup" "$dst"; then
      info "moved $backup back to $dst"
    else
      failed "could not move $dst back: your file is at $backup"
    fi
  fi
  return "$status"
}

# True when $1 exists (a dangling link included) and is not a directory.
not_a_dir () { [[ ( -e "$1" || -L "$1" ) && ! -d "$1" ]]; }

# True when the directory $1 is physically inside a mnemosyne clone. The walk stops at HOME.
inside_clone () {
  local dir home
  dir=$(cd "$1" 2>/dev/null && pwd -P) || return 1
  home=$(cd "$HOME" && pwd -P) || return 1
  while [[ "$dir" != "$home" && "$dir" != / ]]; do
    ! is_mnemosyne_root "$dir" || return 0
    dir=$(dirname "$dir")
  done
  return 1
}

# The names of this repo's own skills: the tracked ones in a git clone, so a local or ignored skill stays out.
own_skills () {
  local top path
  top=$(git -C "$ROOT" rev-parse --show-toplevel 2>/dev/null) || top=""
  if [[ -n "$top" && "$(cd "$top" && pwd -P)" == "$ROOT" ]]; then
    git -C "$ROOT" ls-files -- ':(glob)skills/*/SKILL.md' | while IFS= read -r path; do
      path="${path%/SKILL.md}"
      printf '%s\n' "${path#skills/}"
    done
    return 0
  fi
  for path in "$ROOT"/skills/*/SKILL.md; do
    path="${path%/SKILL.md}"
    if [[ -f "$path/SKILL.md" && ! -L "$path" ]]; then
      basename "$path"
    fi
  done
}

# Makes $1 for links of kind $2; fails when it cannot hold them.
usable_dir () {
  if not_a_dir "$1"; then
    warn "$1 is not a directory: $2 not linked"
    return 1
  fi
  if [[ ! -d "$1" && "$DRY_RUN" != 1 ]] && ! mkdir -p "$1"; then
    failed "could not create $1: $2 not linked"
    return 1
  fi
}

link_agents_md () { # source
  usable_dir "$CODEX_DIR" AGENTS.md || return 0
  if [[ -e "$CODEX_DIR/AGENTS.override.md" || -L "$CODEX_DIR/AGENTS.override.md" ]]; then
    warn "$CODEX_DIR/AGENTS.override.md exists: Codex reads it instead of AGENTS.md"
  fi
  # A foreign link is the user's choice: warned, not counted against the install.
  link_over_file "$1" "$CODEX_DIR/AGENTS.md" adapters/codex/AGENTS.md || true
}

# Sets HOOKS_OK and RULES_OK to 1 when the link is in place.
link_hooks_and_rules () {
  usable_dir "$CODEX_DIR" 'hooks and rules' || return 0
  if link_over_file "$OUT/hooks.json" "$CODEX_DIR/hooks.json" "" ': its hooks no longer run'; then
    HOOKS_OK=1
  else
    INCOMPLETE=1
  fi
  usable_dir "$CODEX_DIR/rules" rules || return 0
  if inside_clone_dir "$CODEX_DIR/rules" rules; then return 0; fi
  if link_one "$OUT/rules/default.rules" "$CODEX_DIR/rules/mnemosyne.rules" ""; then
    RULES_OK=1
  else
    INCOMPLETE=1
  fi
}

# True, with a note, when the directory $1 is inside a clone, so nothing is written there.
inside_clone_dir () {
  [[ -d "$1" ]] || return 1
  inside_clone "$1" || return 1
  info "$1 is inside a mnemosyne clone: $2 not linked"
}

link_agents () {
  local agent
  [[ -n "$(find "$BUILT/agents" -name '*.toml' 2>/dev/null)" ]] || return 0
  usable_dir "$CODEX_DIR/agents" agents || return 0
  if inside_clone_dir "$CODEX_DIR/agents" agents; then return 0; fi
  for agent in "$BUILT"/agents/*.toml; do
    link_one "$OUT/agents/${agent##*/}" "$CODEX_DIR/agents/${agent##*/}" "" || true
  done
}

# The "skills/<name>" style entries of every overlay's exclude files.
codex_excludes () {
  local overlay harness line
  while IFS= read -r overlay; do
    for harness in claude codex; do
      [[ -f "$overlay/adapters/$harness/exclude" ]] || continue
      while IFS= read -r line || [[ -n "$line" ]]; do
        line="${line%%#*}"
        line="${line#"${line%%[![:space:]]*}"}"
        line="${line%"${line##*[![:space:]]}"}"
        [[ -z "$line" ]] || printf '%s\n' "$line"
      done < "$overlay/adapters/$harness/exclude"
    done
  done < <(overlay_list)
}

# "name<TAB>source" of every skill to link: this repo's own, then the rendered ones when BUILT is set.
skill_rows () {
  local name excluded linked=$'\n' entry
  excluded=$'\n'$(codex_excludes)$'\n'
  while IFS= read -r name; do
    [[ -n "$name" && -d "$ROOT/skills/$name" ]] || continue
    [[ "$excluded" != *$'\n'"skills/$name"$'\n'* ]] || continue
    linked="$linked$name"$'\n'
    printf '%s\t%s\n' "$name" "$ROOT/skills/$name"
  done < <(own_skills)
  [[ -n "$BUILT" ]] || return 0
  for entry in "$BUILT"/agents-skills/*; do
    name="${entry##*/}"
    [[ ( -e "$entry" || -L "$entry" ) && "$linked" != *$'\n'"$name"$'\n'* ]] || continue
    printf '%s\t%s\n' "$name" "$OUT/agents-skills/$name"
  done
}

# Removes our direct link to an own skill that an overlay now excludes and that no rendered skill replaces.
remove_excluded_skills () { # the rows that are linked
  local entry name link
  while IFS= read -r entry; do
    [[ "$entry" == skills/?* ]] || continue
    name="${entry#skills/}"
    link="$SKILLS_DIR/$name"
    [[ -L "$link" && $'\n'"$1" != *$'\n'"$name$TAB"* ]] || continue
    ! in_state_out "$(readlink "$link")" || continue
    ! ours "$(readlink "$link")" "skills/$name" || remove_link "$link" 'link to the excluded skill'
  done < <(codex_excludes)
}

# One warning for the whole directory instead of one failed link per skill.
report_unwritable () { # rows
  local name src pending=0
  while IFS="$TAB" read -r name src; do
    [[ -n "$name" ]] || continue
    # A dry probe first: link_one must not try to write here, and only an entry it would write is pending.
    if [[ "$(DRY_RUN=1; link_one "$src" "$SKILLS_DIR/$name" "skills/$name" 2>&1)" == *' ] would '* ]]; then
      pending=1
    else
      link_one "$src" "$SKILLS_DIR/$name" "skills/$name" || true
    fi
  done <<<"$1"
  if [[ "$pending" == 1 ]]; then
    failed "$SKILLS_DIR is not writable: skills not linked"
  fi
}

link_skills () {
  local agents_dir rows name src unwritable=0 link target
  agents_dir=$(dirname "$SKILLS_DIR")
  if is_mnemosyne_root "$agents_dir"; then
    info "$agents_dir is a mnemosyne clone: skills not linked; rerun install.sh once that clone is gone"
    return 0
  fi
  if not_a_dir "$agents_dir" || not_a_dir "$SKILLS_DIR"; then
    warn "$SKILLS_DIR is not a directory: skills not linked"
    return 0
  fi
  if { [[ -d "$SKILLS_DIR" ]] && inside_clone "$SKILLS_DIR"; } || { [[ -d "$agents_dir" ]] && inside_clone "$agents_dir"; }; then
    info "$SKILLS_DIR is inside a mnemosyne clone: skills not linked"
    return 0
  fi
  if [[ ! -d "$SKILLS_DIR" && "$DRY_RUN" != 1 ]]; then
    if ! mkdir -p "$SKILLS_DIR"; then
      failed "could not create $SKILLS_DIR: skills not linked"
      return 0
    fi
  fi
  if [[ -d "$SKILLS_DIR" && ( ! -w "$SKILLS_DIR" || ! -x "$SKILLS_DIR" ) ]]; then
    unwritable=1
  fi
  rows=$(skill_rows)

  # links to our skills that no longer exist
  for link in "$SKILLS_DIR"/*; do
    [[ -L "$link" && ! -e "$link" ]] || continue
    target=$(readlink "$link")
    [[ "$target" == "$ROOT/skills/"* && "${target#"$ROOT/skills/"}" != */* ]] || continue
    # A rendered skill of the same name takes the link over.
    [[ $'\n'"$rows" != *$'\n'"${link##*/}$TAB"* ]] || continue
    if [[ "$unwritable" == 1 ]]; then
      failed "could not remove dangling link $link: $SKILLS_DIR is not writable"
    else
      remove_link "$link" 'dangling link'
    fi
  done

  if [[ "$unwritable" == 1 ]]; then
    report_unwritable "$rows"
    return 0
  fi
  remove_excluded_skills "$rows"
  while IFS="$TAB" read -r name src; do
    [[ -n "$name" ]] || continue
    link_one "$src" "$SKILLS_DIR/$name" "skills/$name" || true
  done <<<"$rows"
}

# Drops links into STATE/out to items that the render no longer has.
prune_rendered () {
  local link target
  while IFS= read -r link; do
    target=$(readlink "$link")
    in_state_out "$target" || continue
    [[ ! -e "$BUILT/${target##*/out/}" && ! -L "$BUILT/${target##*/out/}" ]] || continue
    remove_link "$link" 'dangling link'
  done < <(codex_links)
}

# The hooks and the rules link resolve to the rendered files.
guards_in_place () {
  [[ "$CODEX_DIR/hooks.json" -ef "$OUT/hooks.json" && "$CODEX_DIR/rules/mnemosyne.rules" -ef "$OUT/rules/default.rules" ]]
}

activate () { # extra args
  "$PY" -I -B "$CODEX_SRC/activate.py" --root "$ROOT" --home "$HOME" --codex-home "$CODEX_DIR" --state "$STATE" "$@"
}

# Renders into $BUILT: STATE/out, or a temporary directory in a dry run.
render () {
  BUILT="$OUT"
  if [[ "$DRY_RUN" == 1 ]]; then
    SCRATCH=$(mktemp -d)
    BUILT="$SCRATCH/out"
  fi
  "$CODEX_SRC/build.sh" --out "$BUILT" >/dev/null
}

install_fallback () {
  local kept=""
  link_agents_md "$CODEX_SRC/AGENTS.md"
  link_skills
  # An earlier full install keeps its guards: a Python that is not found must not remove them.
  if [[ -L "$CODEX_DIR/hooks.json" ]] && in_state_out "$(readlink "$CODEX_DIR/hooks.json")"; then
    kept='; those of an earlier install stay as they are'
  fi
  warn "no Python 3.11 or newer found (set CDX_PYTHON): hooks, rules, agents and config.toml are not installed$kept"
}

# An old whole-directory link becomes a real directory, so nothing is written through it.
replace_dir_links () {
  local dir
  for dir in "$CODEX_DIR/rules" "$CODEX_DIR/agents"; do
    old_dir_link "$dir" || continue
    if [[ "$DRY_RUN" == 1 ]]; then
      info "would replace old generated link $dir with a directory"
      PLANNED="$PLANNED$dir"$'\n'
      REPLACED_DIRS="$REPLACED_DIRS$dir"$'\n'
    elif rm "$dir" && mkdir "$dir"; then
      info "replaced old generated link $dir with a directory"
    else
      failed "could not replace old generated link $dir with a directory"
    fi
  done
}

install_full () {
  local old="$1" link fresh=()
  [[ "$REPLACE" != 1 ]] || fresh=(--new-record)
  if ! render; then
    failed 'the Codex config was not rendered (see above): the earlier links and config.toml are kept'
    # Without an earlier render Codex still gets instructions; old links are not touched.
    BUILT=""
    if [[ -z "$old" && ! -f "$OUT/AGENTS.md" ]]; then
      link_agents_md "$CODEX_SRC/AGENTS.md"
      link_skills
    fi
    return 0
  fi
  if [[ "$REPLACE" == 1 && "$DRY_RUN" != 1 && ( -n "$old" || -f "$RECORD" ) ]]; then
    RECORDING=1
    [[ -z "$old" ]] || printf '%s\n' "$old" | record_rows
  fi
  [[ "$REPLACE" != 1 ]] || replace_dir_links
  link_agents_md "$OUT/AGENTS.md"
  # Without the Codex home, a mkdir of a directory below it would create the home after all.
  if [[ -d "$CODEX_DIR" || "$DRY_RUN" == 1 ]]; then
    link_hooks_and_rules
    link_agents
  fi
  link_skills
  if [[ "$REPLACE" == 1 ]]; then
    # What was not relinked above has no successor at the same path.
    while IFS="$TAB" read -r link _; do
      [[ -n "$link" && "$PLANNED" != *$'\n'"$link"$'\n'* ]] || continue
      ! old_generated "$(readlink "$link" 2>/dev/null)" || remove_link "$link" 'old generated link'
    done <<<"$old"
  fi
  prune_rendered
  [[ "$LINKS_ONLY" != 1 ]] || return 0
  if [[ "$DRY_RUN" != 1 ]] && ! guards_in_place; then
    HOOKS_OK=0
  fi
  if [[ "$HOOKS_OK" != 1 || "$RULES_OK" != 1 ]]; then
    failed 'config.toml not written: it needs both the hooks and the rules link'
    return 0
  fi
  if [[ "$DRY_RUN" == 1 ]]; then
    activate --out "$BUILT" --dry-run ${fresh[@]+"${fresh[@]}"} || failed 'config.toml cannot be merged (see above)'
  else
    activate --out "$BUILT" ${fresh[@]+"${fresh[@]}"} || failed 'config.toml not written (see above)'
  fi
}

# True when the directory $1 holds nothing but links into STATE/out, which a restore removes.
only_ours () {
  local entry
  while IFS= read -r entry; do
    [[ -L "$entry" ]] && in_state_out "$(readlink "$entry")" || return 1
  done < <(find "$1" -mindepth 1 -maxdepth 1)
}

# Puts back what --replace-generated recorded. A real file that has appeared since is never overwritten.
restore_links () { # sets LEFT to the rows that stay in the record
  local path target current link
  LEFT=""
  # Our links go first, so that a directory of them can become a link again.
  if [[ -f "$RECORD" ]]; then
    while IFS="$TAB" read -r path target; do
      [[ "$target" == - && -L "$path" ]] || continue
      current=$(readlink "$path")
      if in_state_out "$current" || [[ "$current" == "$ROOT/"* ]]; then
        remove_link "$path" 'added link'
      fi
    done <"$RECORD"
  fi
  # Our other links would leave two sets of rules and hooks active.
  while IFS= read -r link; do
    ! in_state_out "$(readlink "$link")" || remove_link "$link" 'added link'
  done < <(codex_links)
  [[ -f "$RECORD" ]] || return 0
  while IFS="$TAB" read -r path target; do
    [[ "$target" != - ]] || continue
    current=""
    [[ ! -L "$path" ]] || current=$(readlink "$path")
    [[ "$current" != "$target" ]] || continue
    if [[ -d "$path" && ! -L "$path" ]] && only_ours "$path"; then
      if [[ "$DRY_RUN" == 1 ]]; then
        info "would restore $path -> $target"
      elif rmdir "$path" && ln -s "$target" "$path"; then
        success "$path -> $target restored"
      else
        failed "could not restore $path -> $target"
        LEFT="$LEFT$path$TAB$target"$'\n'
      fi
    elif [[ ( -n "$current" && "$current" != "$ROOT/"* ) && ! $(in_state_out "$current" && echo y) ]] \
      || [[ -z "$current" && -e "$path" ]]; then
      warn "$path is not ours any more; left alone (it pointed at $target)"
      LEFT="$LEFT$path$TAB$target"$'\n'
    elif [[ "$DRY_RUN" == 1 ]]; then
      info "would restore $path -> $target"
    elif mkdir -p "$(dirname "$path")" && ln -sfn "$target" "$path"; then
      success "$path -> $target restored"
    else
      failed "could not restore $path -> $target"
      LEFT="$LEFT$path$TAB$target"$'\n'
    fi
  done <"$RECORD"
}

# Moves back the files that were moved aside, where nothing else is there now.
restore_moved () { # sets MOVED_LEFT to the rows that stay
  local path backup current
  MOVED_LEFT=""
  [[ -f "$MOVED" ]] || return 0
  while IFS="$TAB" read -r path backup; do
    # No backup: the move failed or was undone.
    [[ -e "$backup" || -L "$backup" ]] || continue
    current=""
    [[ ! -L "$path" ]] || current=$(readlink "$path")
    # A dry run has not removed our link yet.
    if [[ "$DRY_RUN" == 1 && -n "$current" ]] && { in_state_out "$current" || [[ "$current" == "$ROOT/"* ]]; }; then
      info "would move $backup back to $path"
    elif [[ -e "$path" || -L "$path" ]]; then
      warn "$path is taken: your earlier file stays at $backup"
      MOVED_LEFT="$path$TAB$backup"$'\n'"$MOVED_LEFT"
    elif [[ "$DRY_RUN" == 1 ]]; then
      info "would move $backup back to $path"
    elif mv "$backup" "$path"; then
      success "moved $backup back to $path"
    else
      failed "could not move $backup back to $path"
      MOVED_LEFT="$path$TAB$backup"$'\n'"$MOVED_LEFT"
    fi
  # Newest first: of two rows for one path, the later file takes it.
  done < <(awk '{ row[NR] = $0 } END { for (i = NR; i; i--) print row[i] }' "$MOVED")
}

keep_rows () { # rows, file
  if [[ -n "$1" ]]; then
    printf '%s' "$1" >"$2"
  else
    rm -f "$2"
  fi
}

# How to finish a restore that was declined because config.toml was edited.
print_finish_steps () {
  local live="$CODEX_DIR/config.toml" record="$STATE/first-backup" saved="" n=1
  if [[ ! -f "$record" ]]; then
    while [[ -f "$STATE/first-backup.$n" ]]; do record="$STATE/first-backup.$n"; n=$((n + 1)); done
  fi
  [[ ! -f "$record" ]] || saved=$(head -n 1 "$record")
  local env_prefix=""
  [[ "$CODEX_DIR" == "$HOME/.codex" ]] || env_prefix+=$(printf 'CODEX_HOME=%q ' "$CODEX_DIR")
  [[ "$STATE" == "$CONFIG_DIR/state/codex" ]] || env_prefix+=$(printf 'MNEMOSYNE_CODEX_STATE=%q ' "$STATE")
  info 'to finish, run these commands, then copy the edits you want from the copy:'
  # A new name on each run: a second run must not replace the copy of the edits.
  [[ ! -e "$live" ]] || printf '    [ ! -e %q ] || cp -p %q "$(mktemp %q.XXXXXX)"\n' "$live" "$live" "$live.edited-"
  case "$saved" in
    "") printf '    # put your config from before the install in place (backups: %q)\n' "$STATE/backups" ;;
    none) printf '    rm -f %q\n' "$live" ;;
    *) printf '    cp %q %q\n' "$saved" "$live" ;;
  esac
  printf '    %s%q --restore-generated\n' "$env_prefix" "$CODEX_SRC/install.sh"
}

# Puts config.toml back, before any link goes. Fails when it stays ours: the hooks and rules must then stay.
restore_config () { # extra args
  local status=0
  if ! PY=$(codex_python); then
    # Without a record, this installer never wrote a config.
    [[ -e "$STATE/first-backup" || -e "$STATE/config.written.toml" ]] || return 0
    failed 'no Python 3.11 or newer found (set CDX_PYTHON): config.toml not restored'
    return 1
  fi
  activate --restore --decline-status "$@" || status=$?
  case "$status" in
    0) return 0 ;;
    3)
      warn "config.toml was edited since the install, so your links, hooks and rules stay as they are (see above)"
      print_finish_steps
      ;;
    *) failed 'config.toml not restored (see above)' ;;
  esac
  return 1
}

restore_generated () {
  local dry=()
  if [[ ! -s "$RECORD" && ! -s "$MOVED" ]]; then
    info "no replaced links are recorded in $RECORD: nothing to restore"
    NOTHING=1
    return 0
  fi
  [[ "$DRY_RUN" != 1 ]] || dry=(--dry-run)
  if ! restore_config ${dry[@]+"${dry[@]}"}; then
    KEPT=1
    return 0
  fi
  restore_links
  restore_moved
  [[ -z "$LEFT$MOVED_LEFT" ]] || PARTIAL=1
  [[ "$DRY_RUN" != 1 ]] || return 0
  keep_rows "$LEFT" "$RECORD"
  keep_rows "$MOVED_LEFT" "$MOVED"
}

finish () {
  if [[ "$KEPT" == 1 ]]; then
    warn 'codex configuration: nothing restored (see above)'
  elif [[ "$INCOMPLETE" == 1 && "$RESTORE" != 1 ]]; then
    warn 'codex configuration not fully installed (see above)'
  elif [[ "$INCOMPLETE" == 1 || "$PARTIAL" == 1 ]]; then
    warn 'codex configuration only partly restored (see above)'
  elif [[ "$NOTHING" == 1 ]]; then
    info 'codex configuration: nothing restored'
  else
    success "codex configuration ${1:-installed}"
  fi
  # The launcher relies on this status.
  if [[ "$LINKS_ONLY" == 1 && "$DRY_RUN" != 1 ]] && ! guards_in_place; then
    exit 1
  fi
  exit 0
}

# Why the paths cannot be used, or nothing. A generated sandbox row with a glob character stops every command.
unusable_path () {
  local path glob='[][*?]'
  if [[ "$STATE" != /* ]]; then
    printf 'MNEMOSYNE_CODEX_STATE is not an absolute path: %s' "$STATE"
    return 0
  fi
  # A restore writes no rows, and undoes an install that has them.
  [[ "$RESTORE" != 1 ]] || return 0
  for path in "$HOME" "$CODEX_DIR" "$STATE" "$ROOT"; do
    [[ "$path" =~ $glob ]] || continue
    printf 'a path holds one of [ ] * ?, which the Codex sandbox reads as a pattern: %s' "$path"
    return 0
  done
}

HOOKS_OK=0 RULES_OK=0 BUILT="" SCRATCH="" PY=""
trap '[[ -z "$SCRATCH" ]] || rm -rf "$SCRATCH"' EXIT

echo ''
if [[ "$RESTORE" != 1 && ! -d "$CODEX_DIR" ]] && ! command -v codex >/dev/null 2>&1; then
  info 'codex not set up, skipped'
  # The launcher takes status 0 to mean the hooks and rules are in place.
  [[ "$LINKS_ONLY" != 1 ]] || exit 1
  exit 0
fi
if [[ -n "$OWNER_ROOT" && "$OWNER_ROOT" != "$ROOT" ]]; then
  other_root_note "codex left alone: mnemosyne is installed from $OWNER_ROOT, not $ROOT"
  [[ "$LINKS_ONLY" != 1 ]] || guards_in_place || exit 1
  exit 0
fi
refused=$(unusable_path)
if [[ -n "$refused" ]]; then
  warn "codex left alone, nothing changed: $refused"
  [[ "$LINKS_ONLY" != 1 ]] || exit 1
  exit 0
fi
info 'setting up codex'
if [[ "$RESTORE" == 1 ]]; then
  restore_generated
  finish restored
fi

# Before anything is linked: beside old generated links a run changes nothing.
old=$(old_links)
if [[ -n "$old" && "$REPLACE" != 1 ]]; then
  failed "links of an older generated Codex config are in place (${old%%$'\n'*}): all left alone, config.toml not written. To switch: $CODEX_SRC/install.sh --replace-generated"
  finish
fi
# What a run adds while a record exists, a restore takes away again.
[[ "$DRY_RUN" == 1 || ! -f "$RECORD" ]] || RECORDING=1
if PY=$(codex_python); then
  install_full "$old"
elif [[ -n "$old" ]]; then
  failed 'no Python 3.11 or newer found (set CDX_PYTHON): the old generated links are left in place'
else
  install_fallback
fi
finish
