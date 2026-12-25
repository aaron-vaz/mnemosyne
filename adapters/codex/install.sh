#!/usr/bin/env bash
#
# Codex CLI links. Usage: install.sh [--dry-run]
# Run by the repo-root install.sh; safe to run on its own.

set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd -P)
CONFIG_DIR="$HOME/.config/mnemosyne"
# The root that owns the links: the repo-root install.sh sets it (the previous root, or this clone on a fresh machine or --adopt); run alone, the alias file names it.
OWNER_ROOT="${MNEMOSYNE_OWNER_ROOT-$(head -n 1 "$CONFIG_DIR/root" 2>/dev/null || true)}"
CODEX_SRC="$ROOT/adapters/codex"
CODEX_DIR="${CODEX_HOME:-$HOME/.codex}"
# Codex's user skills dir. Other tools share it, so each skill gets its own link.
SKILLS_DIR="$HOME/.agents/skills"
# shellcheck source=/dev/null
source "$ROOT/kb/clone.sh"

DRY_RUN=0
for arg in "$@"; do
  [[ "$arg" == --dry-run ]] && DRY_RUN=1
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

# Link $2 -> $1. Never replaces anything it did not create: a regular file or
# directory, or a symlink to another target, is skipped with a warning.
# True when $1 is another mnemosyne clone's link for the item $2 is (same path below the root).
other_root_link () {
  local current="$1" src="$2" rel="${2#"$ROOT"/}"
  [[ "$current" != "$src" && "$current" == */"$rel" ]] && is_mnemosyne_root "${current%/"$rel"}"
}

# True when $1, the text of a dangling link, names a clone that is gone: this item's path below some root. No
# old-default-dir rule: the skills dir is shared with other tools, so that rule would claim their dangling links.
stale_clone_link () {
  local current="$1" rel="${2#"$ROOT"/}"
  [[ "$current" == */"$rel" ]]
}

link_one () {
  local src="$1" dst="$2" current
  if [[ -L "$dst" ]]; then
    current=$(readlink "$dst")
    if [[ "$current" == "$src" ]]; then
      success "$dst: ok, already linked"
    elif other_root_link "$current" "$src"; then
      # Only the clone that owns the links may take them over from another clone.
      if [[ "$OWNER_ROOT" != "$ROOT" ]]; then
        other_root_note "$dst is a symlink to $current, another mnemosyne root, not $src; skipped"
      elif [[ "$DRY_RUN" == 1 ]]; then
        info "would relink $dst -> $src (was $current)"
      else
        if ! ln -sfn "$src" "$dst"; then
          failed "could not relink $dst -> $src (was $current)"
          return 0
        fi
        success "$dst -> $src relinked (was $current)"
      fi
    elif [[ ! -e "$dst" && ( -z "$OWNER_ROOT" || "$OWNER_ROOT" == "$ROOT" ) ]] && stale_clone_link "$current" "$src"; then
      if [[ "$DRY_RUN" == 1 ]]; then
        info "would replace dangling link $dst (was -> $current)"
      else
        if ! ln -sfn "$src" "$dst"; then
          failed "could not replace dangling link $dst (was -> $current)"
          return 0
        fi
        info "replaced dangling link $dst (was -> $current)"
      fi
    else
      warn "$dst is a symlink to $current, not $src; skipped"
    fi
    return 0
  fi
  if [[ -e "$dst" ]]; then
    warn "$dst exists and is not a symlink; skipped"
    return 0
  fi
  if [[ -n "$OWNER_ROOT" && "$OWNER_ROOT" != "$ROOT" ]]; then
    info "$dst is not linked: mnemosyne is installed from $OWNER_ROOT, not $ROOT"
    return 0
  fi
  if [[ "$DRY_RUN" == 1 ]]; then
    info "would link $dst -> $src"
    return 0
  fi
  if ! ln -s "$src" "$dst"; then
    failed "could not link $dst -> $src"
    return 0
  fi
  success "$dst -> $src linked"
}

owns_install () { [[ -z "$OWNER_ROOT" || "$OWNER_ROOT" == "$ROOT" ]]; }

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

link_agents_md () {
  local target="$CODEX_DIR/AGENTS.md" backup=""
  if not_a_dir "$CODEX_DIR"; then
    warn "$CODEX_DIR is not a directory: AGENTS.md not linked"
    return 0
  fi
  if [[ ! -d "$CODEX_DIR" && "$DRY_RUN" != 1 ]] && owns_install; then
    if ! mkdir -p "$CODEX_DIR"; then
      failed "could not create $CODEX_DIR: AGENTS.md not linked"
      return 0
    fi
  fi
  if [[ -e "$CODEX_DIR/AGENTS.override.md" || -L "$CODEX_DIR/AGENTS.override.md" ]]; then
    warn "$CODEX_DIR/AGENTS.override.md exists: Codex reads it instead of AGENTS.md"
  fi
  if [[ -f "$target" && ! -L "$target" ]] && owns_install; then
    backup="$target.pre-mnemosyne"
    if [[ -e "$backup" || -L "$backup" ]]; then
      backup="$backup.$(date +%Y%m%d%H%M%S)"
    fi
    if [[ "$DRY_RUN" == 1 ]]; then
      info "would move existing $target to $backup"
      info "would link $target -> $CODEX_SRC/AGENTS.md"
      return 0
    fi
    if ! mv "$target" "$backup"; then
      failed "could not move $target to $backup: AGENTS.md not linked"
      return 0
    fi
    info "moved existing $target to $backup"
  fi
  link_one "$CODEX_SRC/AGENTS.md" "$target"
  # The link failed: Codex must not be left with no instruction file.
  if [[ -n "$backup" && ! -e "$target" && ! -L "$target" ]]; then
    if mv "$backup" "$target"; then
      info "moved $backup back to $target"
    else
      failed "could not move $target back: your file is at $backup"
    fi
  fi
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

# One warning for the whole directory instead of one failed link per skill.
report_unwritable () {
  local name src dst pending=0
  while IFS= read -r name; do
    [[ -n "$name" && -d "$ROOT/skills/$name" ]] || continue
    src="$ROOT/skills/$name" dst="$SKILLS_DIR/$name"
    # A dry probe first: link_one must not try to write here, and only an entry it would write is pending.
    if [[ "$(DRY_RUN=1; link_one "$src" "$dst" 2>&1)" == *' ] would '* ]]; then
      pending=1
    else
      link_one "$src" "$dst"
    fi
  done < <(own_skills)
  if [[ "$pending" == 1 ]]; then
    failed "$SKILLS_DIR is not writable: skills not linked"
  fi
}

link_skills () {
  local agents_dir link name target unwritable=0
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
  if [[ ! -d "$SKILLS_DIR" && "$DRY_RUN" != 1 ]] && owns_install; then
    if ! mkdir -p "$SKILLS_DIR"; then
      failed "could not create $SKILLS_DIR: skills not linked"
      return 0
    fi
  fi

  if [[ -d "$SKILLS_DIR" && ( ! -w "$SKILLS_DIR" || ! -x "$SKILLS_DIR" ) ]] && owns_install; then
    unwritable=1
  fi

  # links to our skills that no longer exist
  if owns_install; then
    for link in "$SKILLS_DIR"/*; do
      [[ -L "$link" && ! -e "$link" ]] || continue
      target=$(readlink "$link")
      [[ "$target" == "$ROOT/skills/"* && "${target#"$ROOT/skills/"}" != */* ]] || continue
      if [[ "$unwritable" == 1 ]]; then
        failed "could not remove dangling link $link: $SKILLS_DIR is not writable"
      elif [[ "$DRY_RUN" == 1 ]]; then
        info "would remove dangling link $link"
      else
        if ! rm "$link"; then
          failed "could not remove dangling link $link"
          continue
        fi
        info "removed dangling link $link"
      fi
    done
  fi

  if [[ "$unwritable" == 1 ]]; then
    report_unwritable
    return 0
  fi

  while IFS= read -r name; do
    [[ -n "$name" && -d "$ROOT/skills/$name" ]] || continue
    link_one "$ROOT/skills/$name" "$SKILLS_DIR/$name"
  done < <(own_skills)
}

echo ''
if [[ ! -d "$CODEX_DIR" ]] && ! command -v codex >/dev/null 2>&1; then
  info 'codex not set up, skipped'
  exit 0
fi
info 'setting up codex'
link_agents_md
link_skills

if [[ "$INCOMPLETE" == 1 ]]; then
  warn 'codex configuration not fully installed (see above)'
else
  success 'codex configuration installed'
fi
