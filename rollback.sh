#!/usr/bin/env bash
#
# Undoes cutover.sh. Usage: rollback.sh <backup-meta-dir> [--dry-run]
#
# Removes the contract links that point into ~/.agents, moves the new ~/.agents to
# ~/.agents.failed-<ts> (never deleted), moves ~/.agents.pre-move-<ts> back, and
# recreates the old links recorded in the meta dir. Refuses if the backup is gone.
# Also removes the Codex links the cutover made, puts Codex's config.toml back unless it changed
# since the install, and removes the Codex state directory if the cutover created it.

set -euo pipefail

META=""
DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    -*) echo "unknown argument: $arg" >&2; exit 2 ;;
    *) META="$arg" ;;
  esac
done
[[ -n "$META" ]] || { echo "usage: rollback.sh <backup-meta-dir> [--dry-run]" >&2; exit 2; }

die () { printf 'ABORT: %s\n' "$1" >&2; exit 1; }
say () { printf '  %s\n' "$1"; }
step () { printf '\n== %s\n' "$1"; }
run () {
  if [[ "$DRY_RUN" == 1 ]]; then
    printf '  would: %s\n' "$*"
  else
    "$@"
  fi
}

[[ -d "$META" ]] || die "$META is not a directory"
META=$(cd "$META" && pwd -P)
for f in home pre-move-path links.tsv; do
  [[ -f "$META/$f" ]] || die "$META/$f is missing; not a cutover backup"
done
[[ "$(cat "$META/home")" == "$HOME" ]] || die "backup was made for HOME=$(cat "$META/home"), this is HOME=$HOME"

if [[ -e "$META/rolled-back" ]]; then
  echo "already rolled back ($META/rolled-back)"
  exit 0
fi

TS=$(date +%Y%m%d-%H%M%S)
AGENTS="$HOME/.agents"
PRE=$(cat "$META/pre-move-path")
FAILED="$HOME/.agents.failed-$TS"
SWAPPED=0
if [[ -e "$META/swapped" ]]; then
  SWAPPED=1
  [[ -d "$PRE" ]] || die "the backup $PRE is gone; nothing to restore"
elif [[ -d "$PRE" ]]; then
  # "swapping" marker, or ~/.agents missing: the first mv happened, the second may not have
  if [[ -e "$META/swapping" || ( ! -e "$AGENTS" && ! -L "$AGENTS" ) ]]; then SWAPPED=1; fi
elif [[ ! -e "$AGENTS" && ! -L "$AGENTS" ]]; then
  die "~/.agents is missing and the backup $PRE is gone; nothing to restore"
fi
AGENTS_REAL=$(cd "$AGENTS" 2>/dev/null && pwd -P || echo "$AGENTS")

# A meta dir from before the Codex records leaves CODEX_STATE empty: nothing Codex-specific is done.
CODEX_DIR="${CODEX_HOME:-$HOME/.codex}"
CODEX_STATE=""
if [[ -f "$META/codex-home" && -f "$META/codex-state" ]]; then
  CODEX_DIR=$(cat "$META/codex-home")
  CODEX_STATE=$(cat "$META/codex-state")
fi
CODEX_DIR="${CODEX_DIR%/}"
CONFIG_KEPT=0

into_agents () {
  case "$1" in
    "$AGENTS"|"$AGENTS/"*|"$AGENTS_REAL"|"$AGENTS_REAL/"*) return 0 ;;
  esac
  return 1
}

contract_paths () {
  local f d
  for f in CLAUDE.md persona.md settings.json mcp.json README.md agents hooks rules references scripts startup workflows tests skills kb; do
    echo "$HOME/.claude/$f"
  done
  echo "$HOME/.mcp.json"
  echo "$HOME/.opencode/kb"
  echo "$CODEX_DIR/AGENTS.md"
  # opencode.json: linked by earlier installs
  for f in AGENTS.md settings.json opencode.json opencode.jsonc oh-my-opencode.json skills kb snippet learnings plugins/mnemosyne; do
    echo "$HOME/.config/opencode/$f"
  done
  if [[ -d "$HOME/.config/opencode/skills" && ! -L "$HOME/.config/opencode/skills" ]]; then
    for d in "$HOME/.config/opencode/skills"/*; do
      [[ -L "$d" ]] || continue
      # A user's own link elsewhere into ~/.agents is not the installer's.
      case "$(readlink "$d")" in
        "$AGENTS/adapters/opencode/skills/"*|"$AGENTS_REAL/adapters/opencode/skills/"*) echo "$d" ;;
      esac
    done
  fi
  if [[ -d "$HOME/.claude/skills" && ! -L "$HOME/.claude/skills" ]]; then
    for d in "$HOME/.claude/skills"/*; do echo "$d"; done
  fi
}

config_is_as_before () {
  local live="$CODEX_DIR/config.toml"
  if [[ -f "$META/codex-config.toml" ]]; then
    [[ ! -L "$live" ]] && cmp -s "$META/codex-config.toml" "$live"
  else
    [[ ! -e "$live" && ! -L "$live" ]]
  fi
}

# Needs the new clone, so it runs before the swap back.
restore_codex_config () {
  local live="$CODEX_DIR/config.toml" saved="$META/codex-config.toml" scratch="$META/codex-restore-state"
  local written="$CODEX_STATE/config.written.toml" codex="$AGENTS/adapters/codex" py=""
  # The install ran only after a completed swap.
  [[ -n "$CODEX_STATE" && -e "$META/swapped" ]] || return 0
  [[ -f "$saved" || -e "$META/no-codex-config" ]] || return 0
  if config_is_as_before; then return 0; fi
  if [[ "$DRY_RUN" == 1 ]]; then
    say "would put $live back if it is still what the install wrote"
    return 0
  fi
  if [[ -f "$codex/find-python.sh" && -f "$codex/activate.py" ]]; then
    # shellcheck source=/dev/null
    py=$(. "$codex/find-python.sh" && codex_python) || py=""
  fi
  if [[ -n "$py" ]]; then
    # A state of its own: the real one may hold the backup of an install older than this cutover.
    mkdir -p "$scratch"
    chmod 700 "$scratch"
    if [[ -f "$saved" ]]; then echo "$saved"; else echo none; fi > "$scratch/first-backup"
    if [[ -f "$written" ]]; then cp "$written" "$scratch/config.written.toml"; fi
    "$py" -I -B "$codex/activate.py" --restore --home "$HOME" --codex-home "$CODEX_DIR" --state "$scratch" || true
  elif [[ -f "$written" && ! -L "$live" ]] && cmp -s "$written" "$live"; then
    (umask 077 && cp "$live" "$META/codex-config.replaced.toml")
    say "replaced file backed up to $META/codex-config.replaced.toml"
    if [[ -f "$saved" ]]; then cp "$saved" "$live"; else rm "$live"; fi
  fi
  if config_is_as_before; then
    say "$live is as it was before the cutover"
    return 0
  fi
  CONFIG_KEPT=1
  if [[ -f "$saved" ]]; then
    say "WARNING: $live changed since the install, left as is; the config from before the cutover is $saved"
  else
    say "WARNING: $live changed since the install, left as is; there was no config before the cutover"
  fi
}

# Without the Codex records nothing proves the cutover made a link, so these are only reported.
warn_unrecorded_codex_links () {
  local link state="${MNEMOSYNE_CODEX_STATE:-$HOME/.config/mnemosyne/state/codex}"
  state="${state%/}"
  for link in "$CODEX_DIR"/* "$CODEX_DIR"/rules/* "$CODEX_DIR"/agents/*; do
    [[ -L "$link" && "$(readlink "$link")" == "$state/out/"* ]] || continue
    say "WARNING: $link left in place; it uses the clone that is being moved, so remove it or run the earlier Codex installer again"
  done
}

# Links into the rendered output that were not there, with the same target, before the cutover.
remove_codex_links () {
  local link target
  if [[ -z "$CODEX_STATE" ]]; then
    warn_unrecorded_codex_links
    return 0
  fi
  [[ -e "$META/swapped" ]] || return 0
  for link in "$CODEX_DIR"/* "$CODEX_DIR"/rules/* "$CODEX_DIR"/agents/*; do
    [[ -L "$link" ]] || continue
    target=$(readlink "$link")
    [[ "$target" == "$CODEX_STATE/out/"* ]] || continue
    ! grep -qxF "$link"$'\t'"$target" "$META/links.tsv" || continue
    say "remove $link -> $target"
    run rm "$link"
  done
}

remove_codex_state () {
  [[ -n "$CODEX_STATE" && -e "$META/swapped" ]] || return 0
  if [[ ! -e "$META/no-codex-state" ]]; then
    if [[ -d "$CODEX_STATE/out" ]]; then
      say "WARNING: $CODEX_STATE/out was rendered again for the new clone; run the earlier Codex installer again"
    fi
    return 0
  fi
  [[ -d "$CODEX_STATE" && "$CODEX_STATE" == /?* && "$HOME/" != "$CODEX_STATE/"* ]] || return 0
  if [[ -s "$CODEX_STATE/replaced-links.tsv" ]]; then
    say "kept $CODEX_STATE: replaced-links.tsv records links replaced since the cutover"
  elif [[ "$CONFIG_KEPT" == 1 && -d "$CODEX_STATE/backups" ]]; then
    run find "$CODEX_STATE" -mindepth 1 -maxdepth 1 ! -name backups -exec rm -rf {} +
    say "kept $CODEX_STATE/backups: config.toml was not restored"
  else
    say "remove $CODEX_STATE (created by the cutover)"
    run rm -rf "$CODEX_STATE"
  fi
}

step '1. restore the Codex config and remove the links that point into ~/.agents'
restore_codex_config
remove_codex_links
while IFS= read -r p; do
  [[ -L "$p" ]] || continue
  into_agents "$(readlink "$p")" || continue
  say "remove $p -> $(readlink "$p")"
  run rm "$p"
done < <(contract_paths)
# off macOS the install made ~/.claude/skills a real directory of per-skill links; empty now, it would block the old link in step 4
if [[ -d "$HOME/.claude/skills" && ! -L "$HOME/.claude/skills" ]]; then
  run rmdir "$HOME/.claude/skills" 2>/dev/null || true
fi
# the install made this plugins dir; a plugin added since keeps it
if [[ -e "$META/no-opencode-plugins" && -d "$HOME/.config/opencode/plugins" && ! -L "$HOME/.config/opencode/plugins" ]]; then
  run rmdir "$HOME/.config/opencode/plugins" 2>/dev/null || true
fi

step '2. restore ~/.agents'
if [[ "$SWAPPED" == 1 ]]; then
  if [[ -e "$AGENTS/kb/private/.git" && -e "$PRE/kb/private/.git" ]]; then
    new_head=$(git -C "$AGENTS/kb/private" rev-parse HEAD 2>/dev/null || true)
    old_head=$(git -C "$PRE/kb/private" rev-parse HEAD 2>/dev/null || true)
    if [[ "$new_head" != "$old_head" ]]; then
      say "WARNING: kb/private moved on since the cutover ($old_head -> $new_head); the newer commits stay in $FAILED/kb/private"
    fi
  fi
  if [[ -e "$AGENTS" || -L "$AGENTS" ]]; then
    run mv "$AGENTS" "$FAILED"
  fi
  run mv "$PRE" "$AGENTS"
  for leftover in "$AGENTS".new-*; do
    [[ -e "$leftover" ]] || continue
    say "leftover clone from the cutover, not touched: $leftover"
  done
else
  say "the cutover stopped before the swap; ~/.agents is still the old tree"
fi

step '3. put back the files the install moved aside'
if [[ -f "$META/moved-aside.tsv" ]]; then
  while IFS=$'\t' read -r dst backup; do
    [[ -n "$dst" ]] || continue
    if [[ ! -e "$backup" && ! -L "$backup" ]]; then
      say "WARNING: $backup is gone, $dst not restored"
      continue
    fi
    if [[ -L "$dst" ]] && into_agents "$(readlink "$dst")"; then run rm "$dst"; fi
    if [[ "$DRY_RUN" != 1 && ( -e "$dst" || -L "$dst" ) ]]; then
      say "WARNING: $dst exists, left alone (the old file stays at $backup)"
      continue
    fi
    say "restore $dst from $backup"
    run mv "$backup" "$dst"
  done < "$META/moved-aside.tsv"
fi

step '4. recreate the old links'
while IFS=$'\t' read -r path target; do
  [[ -n "$path" ]] || continue
  if [[ -L "$path" ]]; then
    if [[ "$(readlink "$path")" == "$target" ]]; then
      say "ok: $path already -> $target"
    else
      say "WARNING: $path is a link to $(readlink "$path"), left alone (was -> $target)"
    fi
  elif [[ -e "$path" ]]; then
    say "WARNING: $path exists and is not a link, left alone (was -> $target)"
  elif [[ ! -d "$(dirname "$path")" ]]; then
    say "WARNING: $(dirname "$path") is gone, $path not recreated"
  else
    say "link $path -> $target"
    run ln -s "$target" "$path"
  fi
done < "$META/links.tsv"

remove_codex_state

if [[ "$DRY_RUN" != 1 ]]; then
  touch "$META/rolled-back"
  echo ''
  echo 'rolled back'
  if [[ "$SWAPPED" == 1 ]]; then echo "  the mnemosyne tree is kept at $FAILED"; fi
fi
