#!/usr/bin/env bash
#
# Links each item of one kind into the real directory ~/.claude/<kind>: this repo's items first, then each overlay's.
# Drops our links to items that are gone or excluded.
# Usage: link-items.sh <skills|agents|rules|references|scripts|workflows> [--dry-run]

set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd -P)
CONFIG_DIR="$HOME/.config/mnemosyne"
# The root that owns the links: the repo-root install.sh sets it (the previous root, or this clone on a fresh machine or --adopt); run alone, the alias file names it.
OWNER_ROOT="${MNEMOSYNE_OWNER_ROOT-$(head -n 1 "$CONFIG_DIR/root" 2>/dev/null || true)}"
# shellcheck source=/dev/null
source "$ROOT/kb/clone.sh"
# shellcheck source=/dev/null
source "$ROOT/adapters/claude/overlay-lib.sh"

kind="${1:?usage: link-items.sh <kind> [--dry-run]}"
shift
case "$kind" in
  skills) SRC="$ROOT/skills"; overlay_path=skills ;;
  agents|rules|references|scripts|workflows) SRC="$ROOT/adapters/claude/$kind"; overlay_path="adapters/claude/$kind" ;;
  *) echo "link-items.sh: unknown kind: $kind" >&2; exit 2 ;;
esac
dir="$HOME/.claude/$kind"

DRY_RUN=0
for arg in "$@"; do
  [[ "$arg" == --dry-run ]] && DRY_RUN=1
done
[[ -n "${MNEMOSYNE_DRY_RUN:-}" && "${MNEMOSYNE_DRY_RUN}" != 0 ]] && DRY_RUN=1

OWNS=1
[[ -z "$OWNER_ROOT" || "$OWNER_ROOT" == "$ROOT" ]] || OWNS=0
[[ "$OWNS" == 0 ]] || overlays_available || exit 3
# Set for a directory this installer made per item for an overlay: only such a directory goes back to one link.
MARKER="$CONFIG_DIR/state/per-item/$kind"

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

# True when nothing in the directory is anyone else's.
only_our_links () {
  local entry name current
  for entry in "$dir"/* "$dir"/.[!.]*; do
    [[ -e "$entry" || -L "$entry" ]] || continue
    name=$(basename "$entry")
    [[ "$name" != .DS_Store ]] || continue
    [[ -L "$entry" ]] || return 1
    current=$(readlink "$entry")
    [[ "$current" == "$SRC/$name" ]] || overlay_link "$current" "$kind" "$name" \
      || other_root_link "$current" "$SRC/$name" || return 1
  done
}

# With the last overlay gone, put the one directory link back. Off macOS skills are always per item.
if [[ "$OWNS" == 1 && -f "$MARKER" && -d "$dir" && ! -L "$dir" ]] && ! has_overlay \
  && [[ "$kind" != skills || "$(uname -s)" == Darwin ]] && only_our_links; then
  if [[ "$DRY_RUN" == 1 ]]; then
    info "would put the link $dir -> $SRC back"
  else
    for entry in "$dir"/*; do
      [[ ! -L "$entry" ]] || rm "$entry"
    done
    rm -f "$dir/.DS_Store" "$MARKER"
    rmdir "$dir"
    ln -s "$SRC" "$dir"
    success "$dir -> $SRC linked again (no overlay adds to it)"
  fi
  exit 0
fi

# A dry run has not replaced the directory link, so what is behind it must not be inspected.
PENDING=0
if [[ -L "$dir" ]]; then
  current=$(readlink "$dir")
  if [[ "$current" == "$SRC" ]] \
    || { [[ "$OWNS" == 1 ]] && { other_root_link "$current" "$SRC" || { [[ ! -e "$dir" ]] && stale_clone_link "$current" "$SRC"; }; }; }; then
    if [[ "$DRY_RUN" == 1 ]]; then
      info "would replace our symlink $dir with a real directory"
      PENDING=1
    else
      rm "$dir"
    fi
  else
    warn "$dir is a symlink that is not ours, $kind not linked"
    exit 0
  fi
elif [[ -e "$dir" && ! -d "$dir" ]]; then
  warn "$dir exists and is not a directory, $kind not linked"
  exit 0
fi
if [[ "$DRY_RUN" != 1 ]]; then
  # Mark only what this run makes: a directory that was already there stays one.
  if [[ ! -d "$dir" && "$OWNS" == 1 ]] && has_overlay; then
    mkdir -p "$(dirname "$MARKER")"
    touch "$MARKER"
  fi
  mkdir -p "$dir"
fi

NAMES=()
SOURCES=()

# Prints the source wanted under a name, or fails when there is none.
wanted () {
  local i
  for ((i = 0; i < ${#NAMES[@]}; i++)); do
    if [[ "${NAMES[$i]}" == "$1" ]]; then
      printf '%s' "${SOURCES[$i]}"
      return 0
    fi
  done
  return 1
}

want () { # name, source. The first source of a name wins.
  local winner
  if winner=$(wanted "$1"); then
    warn "$2 is not linked: $winner has the same name and wins"
    return 0
  fi
  NAMES+=("$1")
  SOURCES+=("$2")
}

listed () { # name: not a hidden file, backup or cache
  case "$1" in .*|*.bak|__pycache__) return 1 ;; esac
}

excluded () { [[ "$OWNS" == 1 ]] && is_excluded "$kind/$1"; }

for item in "$SRC"/*; do
  name=$(basename "$item")
  [[ -e "$item" ]] || continue
  listed "$name" || continue
  excluded "$name" || want "$name" "$item"
done
if [[ "$OWNS" == 1 ]]; then
  while IFS= read -r overlay; do
    for item in "$overlay/$overlay_path"/*; do
      name=$(basename "$item")
      [[ -e "$item" ]] || continue
      listed "$name" || continue
      want "$name" "$item"
    done
    if [[ "$kind" == rules && -f "$overlay/global/AGENTS.md" ]]; then
      want "overlay-$(basename "$overlay").md" "$overlay/global/AGENTS.md"
    fi
  done < <(overlay_list)
fi

# Our links that point at the wrong source, or at nothing wanted.
for link in "$dir"/*; do
  [[ "$PENDING" == 0 && -L "$link" ]] || continue
  name=$(basename "$link")
  current=$(readlink "$link")
  ours=0
  if [[ "$current" == "$SRC"/* ]]; then
    ours=1
  elif [[ "$OWNS" == 1 ]]; then
    ! overlay_link "$current" "$kind" "$name" || ours=1
    ! other_root_link "$current" "$SRC/$name" || ours=1
  fi
  [[ "$ours" == 1 ]] || continue
  if src=$(wanted "$name"); then
    [[ "$current" != "$src" ]] || continue
    if [[ "$DRY_RUN" == 1 ]]; then
      info "would relink $link -> $src (was $current)"
    else
      ln -sfn "$src" "$link"
      success "$link -> $src relinked (was $current)"
    fi
  elif [[ ! -e "$link" || "$current" == "$OVERLAYS"/* ]] || excluded "$name"; then
    if [[ "$DRY_RUN" == 1 ]]; then
      info "would remove link $link"
    else
      rm "$link"
      info "removed link $link (was -> $current)"
    fi
  fi
done

for ((i = 0; i < ${#NAMES[@]}; i++)); do
  link="$dir/${NAMES[$i]}"
  src="${SOURCES[$i]}"
  if [[ "$PENDING" == 1 || ! -d "$dir" ]]; then
    info "would link $link -> $src"
    continue
  fi
  # A dry run already reported the relink above.
  if [[ "$DRY_RUN" == 1 && -L "$link" ]]; then
    case "$(readlink "$link")" in "$OVERLAYS"/*|"$SRC"/*) [[ "$(readlink "$link")" == "$src" ]] || continue ;; esac
  fi
  link_one "$src" "$link"
done

success "$kind/ entries symlinked"
