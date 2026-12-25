#!/usr/bin/env bash
#
# opencode links. Usage: install.sh [--dry-run]
# Run by the repo-root install.sh; safe to run on its own.

set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd -P)
CONFIG_DIR="$HOME/.config/mnemosyne"
# The root that owns the links: the repo-root install.sh sets it (the previous root, or this clone on a fresh machine or --adopt); run alone, the alias file names it.
OWNER_ROOT="${MNEMOSYNE_OWNER_ROOT-$(head -n 1 "$CONFIG_DIR/root" 2>/dev/null || true)}"
OPENCODE_SRC="$ROOT/adapters/opencode"
OPENCODE_HOME="$HOME/.config/opencode"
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
# The repo-root install.sh already warned once that another root owns the install; its children only report.
other_root_note () { if [[ -n "${MNEMOSYNE_OWNER_ROOT+set}" ]]; then info "$1"; else warn "$1"; fi; }

# Link $2 -> $1. Never replaces anything it did not create: a regular file or
# directory, or a symlink to another target, is skipped with a warning.
# True when $1 is another mnemosyne clone's link for the item $2 is (same path below the root).
other_root_link () {
  local current="$1" src="$2" rel="${2#"$ROOT"/}"
  [[ "$current" != "$src" && "$current" == */"$rel" ]] && is_mnemosyne_root "${current%/"$rel"}"
}

# True when $1, the text of a dangling link, names a clone that is gone: the old default dir, or this item's path below some root.
stale_clone_link () {
  local current="$1" rel="${2#"$ROOT"/}"
  case "$current" in
    */.agent[s]|*/.agent[s]/*) return 0 ;;  # the old default dir, spelled so the relocatable scan skips it
  esac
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
        ln -sfn "$src" "$dst"
        success "$dst -> $src relinked (was $current)"
      fi
    elif [[ ! -e "$dst" && ( -z "$OWNER_ROOT" || "$OWNER_ROOT" == "$ROOT" ) ]] && stale_clone_link "$current" "$src"; then
      if [[ "$DRY_RUN" == 1 ]]; then
        info "would replace dangling link $dst (was -> $current)"
      else
        ln -sfn "$src" "$dst"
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
  ln -s "$src" "$dst"
  success "$dst -> $src linked"
}

echo ''
if [[ ! -d "$OPENCODE_HOME" ]] && ! command -v opencode >/dev/null 2>&1; then
  info 'opencode not set up, skipped'
  exit 0
fi
info 'setting up opencode config directory'
if [[ "$DRY_RUN" != 1 ]]; then
  mkdir -p "$OPENCODE_HOME"
fi

# A regular AGENTS.md or settings.json of the user is kept once as <name>.pre-mnemosyne
# (a move, not a delete) before the link takes its place.
link_file () {
  local src="$1" target="$2" backup
  if [[ -f "$target" && ! -L "$target" && ( -z "$OWNER_ROOT" || "$OWNER_ROOT" == "$ROOT" ) ]]; then
    backup="$target.pre-mnemosyne"
    if [[ -e "$backup" || -L "$backup" ]]; then
      backup="$backup.$(date +%Y%m%d%H%M%S)"
    fi
    if [[ "$DRY_RUN" == 1 ]]; then
      info "would move existing $target to $backup"
    else
      mv "$target" "$backup"
      info "moved existing $target to $backup"
    fi
  fi
  if [[ "$DRY_RUN" == 1 && ! -d "$OPENCODE_HOME" ]]; then
    info "would link $target -> $src"
    return 0
  fi
  link_one "$src" "$target"
}

owns_install () { [[ -z "$OWNER_ROOT" || "$OWNER_ROOT" == "$ROOT" ]]; }

# True when $1 is a link to $2, by the rules under which link_one takes a link over.
ours_link () {
  local dst="$1" src="$2" current
  [[ -L "$dst" ]] || return 1
  current=$(readlink "$dst")
  [[ "$current" == "$src" ]] || other_root_link "$current" "$src" \
    || { [[ ! -e "$dst" ]] && stale_clone_link "$current" "$src"; }
}

# Narrower than ours_link, because a release deletes the link: a dangling one must name a path where an installer put this file.
releasable_link () {
  local dst="$1" src="$2" current
  [[ -L "$dst" ]] || return 1
  current=$(readlink "$dst")
  [[ "$current" == "$src" ]] && return 0
  other_root_link "$current" "$src" && return 0
  [[ ! -e "$dst" ]] || return 1
  case "$current" in
    */adapters/opencode/opencode.json|*/opencode/.opencode/opencode.json) return 0 ;;
  esac
  return 1
}

# opencode.json is the user's file again: drop the link an earlier install made and put their backup back.
release_config () {
  local target="$OPENCODE_HOME/opencode.json" src="$OPENCODE_SRC/opencode.json"
  local current candidate backup="" others=""
  [[ -L "$target" ]] || return 0
  current=$(readlink "$target")
  if ! releasable_link "$target" "$src"; then
    info "$target is a symlink to $current, not ours; left as it is"
    return 0
  fi
  if ! owns_install; then
    other_root_note "$target is a symlink to $current; kept, mnemosyne is installed from $OWNER_ROOT, not $ROOT"
    return 0
  fi
  if [[ -d "$target" ]]; then
    warn "$target leads to a directory; left as it is"
    return 0
  fi

  # Later wins: the oldest layout's name, then ours, then the timestamped ones in name order.
  for candidate in "$target.pre-agent-home" "$target.pre-mnemosyne" "$target".pre-mnemosyne.[0-9]*; do
    [[ -f "$candidate" ]] || continue
    if [[ -n "$backup" ]]; then
      others="$others $backup"
    fi
    backup="$candidate"
  done

  if [[ "$DRY_RUN" == 1 ]]; then
    if [[ -n "$backup" ]]; then
      info "would restore $backup to $target (now a link to $current)"
    else
      info "would remove link $target (was -> $current), no backup to restore"
    fi
  elif [[ -n "$backup" ]]; then
    # One rename over the link: there is no moment without a config file.
    if ! mv -f "$backup" "$target"; then
      warn "could not restore $backup to $target"
      return 0
    fi
    success "restored $backup to $target"
  else
    if ! rm "$target"; then
      warn "could not remove link $target"
      return 0
    fi
    success "removed link $target (was -> $current), no backup to restore"
  fi
  if [[ -n "$others" ]]; then
    info "other backups left in place:$others"
  fi
}

link_plugin () {
  local dir="$OPENCODE_HOME/plugins"
  if [[ ( -e "$dir" || -L "$dir" ) && ! -d "$dir" ]]; then
    warn "$dir is not a directory: mnemosyne plugin not linked"
    return 0
  fi
  local probe="$dir"
  [[ -d "$probe" ]] || probe="$OPENCODE_HOME"
  if owns_install && [[ -d "$probe" && ( ! -w "$probe" || ! -x "$probe" ) && "$(readlink "$dir/mnemosyne" 2>/dev/null || true)" != "$OPENCODE_SRC/plugin" ]]; then
    warn "$probe is not writable: mnemosyne plugin not linked"
    return 0
  fi
  if [[ ! -d "$dir" && "$DRY_RUN" != 1 ]] && owns_install; then
    if ! mkdir -p "$dir"; then
      warn "could not create $dir: mnemosyne plugin not linked"
      return 0
    fi
  fi
  link_one "$OPENCODE_SRC/plugin" "$dir/mnemosyne"
}

link_plugin_config () {
  local src="$OPENCODE_SRC/opencode.jsonc" dst="$OPENCODE_HOME/opencode.jsonc" name
  link_one "$src" "$dst"
  if [[ ( -e "$dst" || -L "$dst" ) ]] && ! ours_link "$dst" "$src"; then
    info "$dst is yours; to get the plugins, run:"
    for name in cc-safety-net envsitter-guard opencode-notify; do
      info "  opencode plugin add $name"
    done
    info "and copy the \"agents\" block from $src, which keeps plan and review read-only"
  fi
}

# A real skills directory holds other skills too, so each of ours gets its own link there.
link_skill_entries () {
  local dir="$OPENCODE_HOME/skills" src link target
  if [[ ! -w "$dir" || ! -x "$dir" ]]; then
    warn "$dir is not writable: skills not linked"
    return 0
  fi
  if owns_install; then
    for link in "$dir"/*; do
      [[ -L "$link" && ! -e "$link" ]] || continue
      target=$(readlink "$link")
      [[ "$target" == "$OPENCODE_SRC/skills/"* && "${target#"$OPENCODE_SRC/skills/"}" != */* ]] || continue
      if [[ "$DRY_RUN" == 1 ]]; then
        info "would remove dangling link $link"
      else
        rm "$link"
        info "removed dangling link $link"
      fi
    done
  fi
  for src in "$OPENCODE_SRC"/skills/*; do
    # A source that does not resolve would be linked here and removed above on every run.
    [[ -e "$src" ]] || continue
    link_one "$src" "$dir/${src##*/}"
  done
}

release_config
link_plugin
link_plugin_config

for f in AGENTS.md settings.json; do
  if [[ -f "$OPENCODE_SRC/$f" ]]; then
    link_file "$OPENCODE_SRC/$f" "$OPENCODE_HOME/$f"
  fi
done

for d in skills snippet learnings; do
  if [[ "$d" == skills && -d "$OPENCODE_HOME/$d" && ! -L "$OPENCODE_HOME/$d" ]]; then
    link_skill_entries
  elif [[ -d "$OPENCODE_SRC/$d" ]]; then
    link_one "$OPENCODE_SRC/$d" "$OPENCODE_HOME/$d"
  fi
done

success 'opencode configuration installed'
