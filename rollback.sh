#!/usr/bin/env bash
#
# Undoes cutover.sh. Usage: rollback.sh <backup-meta-dir> [--dry-run]
#
# Removes the contract links that point into ~/.agents and the alias file the cutover created,
# moves the new ~/.agents to ~/.agents.failed-<ts> (never deleted), moves ~/.agents.pre-move-<ts>
# back, and recreates the old links recorded in the meta dir. Refuses if the backup is gone.
# Also removes the Codex links the cutover made, puts Codex's config.toml back, and removes the Codex
# state directory if the cutover created it. A config.toml that changed since the install stays, with
# the hooks, the rules and the state it relies on. Codex is left alone when another clone owns the install.

set -euo pipefail

META=""
DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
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
# The guard links the cutover made that stay because of it, one per line.
KEPT_LINKS=""
BRIDGED=0
HOOKS_BROKEN=0

# Another clone's installer uses the same Codex paths and state, so only the alias file tells them apart.
OTHER_OWNER=""
if [[ -e "$META/swapped" ]]; then
  owner=$(head -n 1 "$HOME/.config/mnemosyne/root" 2>/dev/null || true)
  if [[ -n "$owner" && "$owner" != "$AGENTS_REAL" && ! "$owner" -ef "$AGENTS" ]]; then OTHER_OWNER="$owner"; fi
fi

other_owners () {
  [[ -n "$OTHER_OWNER" && "$1" == "$CODEX_DIR"/* ]]
}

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

# Needs the new clone, so it runs before the swap back. A dry run asks the same questions, on a state
# outside the meta dir, and changes nothing.
restore_codex_config () {
  local live="$CODEX_DIR/config.toml" saved="$META/codex-config.toml" scratch="$META/codex-restore-state"
  local written="$CODEX_STATE/config.written.toml" codex="$AGENTS/adapters/codex" py="" f out restorable=0
  # The install ran only after a completed swap.
  [[ -n "$CODEX_STATE" && -e "$META/swapped" && -z "$OTHER_OWNER" ]] || return 0
  [[ -f "$saved" || -e "$META/no-codex-config" ]] || return 0
  if config_is_as_before; then return 0; fi
  if [[ -e "$META/codex-config-not-written" ]]; then
    # Nothing of ours unless a later install wrote one; that one is not the cutover's, so it stays.
    [[ -f "$written" ]] || return 0
    written=""
  elif [[ -f "$META/codex-config.installed.toml" ]]; then
    written="$META/codex-config.installed.toml"
  fi
  if [[ -f "$codex/find-python.sh" && -f "$codex/activate.py" ]]; then
    # shellcheck source=/dev/null
    py=$(. "$codex/find-python.sh" && codex_python) || py=""
  fi
  if [[ -n "$py" ]]; then
    # A state of its own: the real one may hold the backup of an install older than this cutover.
    if [[ "$DRY_RUN" == 1 ]]; then scratch=$(mktemp -d); fi
    mkdir -p "$scratch"
    chmod 700 "$scratch"
    if [[ -f "$saved" ]]; then echo "$saved"; else echo none; fi > "$scratch/first-backup"
    rm -f "$scratch/config.written.toml"
    for f in config.owned.toml config.generated.toml; do
      if [[ -f "$CODEX_STATE/$f" ]]; then cp "$CODEX_STATE/$f" "$scratch/$f"; fi
    done
    if [[ -f "$written" ]]; then cp "$written" "$scratch/config.written.toml"; fi
    if [[ "$DRY_RUN" == 1 ]]; then
      if out=$("$py" -I -B "$codex/activate.py" --restore --dry-run --home "$HOME" --codex-home "$CODEX_DIR" --state "$scratch") \
        && [[ "$out" != *'left alone'* ]]; then restorable=1; fi
      rm -rf "$scratch"
    # activate.py drops first-backup when it restores; it may keep entries Codex added, so the files can differ.
    elif "$py" -I -B "$codex/activate.py" --restore --home "$HOME" --codex-home "$CODEX_DIR" --state "$scratch" \
      && [[ ! -e "$scratch/first-backup" ]]; then
      say "$live is restored to what it was before the cutover"
      return 0
    fi
  elif [[ -f "$written" && ! -L "$live" ]] && cmp -s "$written" "$live"; then
    restorable=1
    if [[ "$DRY_RUN" != 1 ]]; then
      (umask 077 && cp "$live" "$META/codex-config.replaced.toml")
      say "replaced file backed up to $META/codex-config.replaced.toml"
      if [[ -f "$saved" ]]; then cp "$saved" "$live"; else rm "$live"; fi
    fi
  fi
  if [[ "$DRY_RUN" == 1 && "$restorable" == 1 ]]; then
    say "would put $live back"
    return 0
  fi
  if config_is_as_before; then
    say "$live is as it was before the cutover"
    return 0
  fi
  CONFIG_KEPT=1
  local fate='left as is'
  if [[ "$DRY_RUN" == 1 ]]; then fate='would be left as is'; fi
  if [[ -f "$saved" ]]; then
    say "WARNING: $live changed since the install, $fate; the config from before the cutover is $saved"
  else
    say "WARNING: $live changed since the install, $fate; there was no config before the cutover"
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
  if [[ -f "$state/config.written.toml" && -e "$CODEX_DIR/config.toml" ]]; then
    say "WARNING: $CODEX_DIR/config.toml left in place; the install may have written it, and it then names the clone that is being moved"
  fi
}

# Links into the rendered output that were not there, with the same target, before the cutover.
remove_codex_links () {
  local link target
  [[ -z "$OTHER_OWNER" ]] || return 0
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
    if [[ "$CONFIG_KEPT" == 1 ]] && { [[ "$link" == "$CODEX_DIR/hooks.json" ]] || [[ "$link" == "$CODEX_DIR/rules/mnemosyne.rules" ]]; }; then
      say "keep $link -> $target: config.toml relies on it"
      KEPT_LINKS="$KEPT_LINKS$link"$'\n'
      continue
    fi
    say "remove $link -> $target"
    run rm "$link"
  done
}

remove_codex_state () {
  [[ -n "$CODEX_STATE" && -e "$META/swapped" && -z "$OTHER_OWNER" ]] || return 0
  if [[ "$CONFIG_KEPT" == 1 ]]; then
    say "kept $CODEX_STATE: config.toml relies on it"
    return 0
  fi
  if [[ ! -e "$META/no-codex-state" ]]; then
    if [[ -d "$CODEX_STATE/out" ]]; then
      say "WARNING: $CODEX_STATE/out was rendered again for the new clone; run the earlier Codex installer again"
      if [[ "$BRIDGED" == 1 ]]; then
        say "WARNING: until then the Codex hooks run through $AGENTS/adapters: keep that link and $FAILED"
      fi
    fi
    return 0
  fi
  [[ -d "$CODEX_STATE" && "$CODEX_STATE" == /?* && "$HOME/" != "$CODEX_STATE/"* ]] || return 0
  if [[ -s "$CODEX_STATE/replaced-links.tsv" ]]; then
    say "kept $CODEX_STATE: replaced-links.tsv records links replaced since the cutover"
  else
    local keep="$META/codex-state-backups"
    if [[ -e "$keep" ]]; then keep="$keep.$TS"; fi
    if [[ -d "$CODEX_STATE/backups" ]]; then
      say "move $CODEX_STATE/backups to $keep"
      if ! run mv "$CODEX_STATE/backups" "$keep"; then
        say "WARNING: could not move $CODEX_STATE/backups; $CODEX_STATE is kept"
        return 0
      fi
    fi
    say "remove $CODEX_STATE (created by the cutover)"
    run rm -rf "$CODEX_STATE" || say "WARNING: could not remove all of $CODEX_STATE; remove it by hand"
  fi
}

# "path<TAB>backup" rows of the files the install moved aside.
moved_rows () {
  if [[ -f "$META/moved-aside.tsv" ]]; then
    cat "$META/moved-aside.tsv"
    return 0
  fi
  # An interrupted cutover has no such file, only the lists it made before the install.
  [[ -e "$META/swapped" && -f "$META/regular-files.txt" && -f "$META/aside-before.tsv" ]] || return 0
  local dst b
  while IFS= read -r dst; do
    for b in "$dst".pre-mnemosyne*; do
      [[ -e "$b" || -L "$b" ]] || continue
      grep -qxF -- "$dst"$'\t'"$b" "$META/aside-before.tsv" || printf '%s\t%s\n' "$dst" "$b"
    done
  done < "$META/regular-files.txt"
}

# True when a hooks.json that names the new clone stays live: with the kept config, or as the link of
# an earlier install, whose output the cutover rendered again.
hooks_stay () {
  [[ "$SWAPPED" == 1 && -n "$CODEX_STATE" && -z "$OTHER_OWNER" ]] || return 1
  [[ "$CONFIG_KEPT" == 0 ]] || return 0
  [[ -e "$META/swapped" && ! -e "$META/no-codex-state" && -d "$CODEX_STATE/out" && -L "$CODEX_DIR/hooks.json" ]] || return 1
  grep -qF -- "$CODEX_DIR/hooks.json"$'\t'"$CODEX_STATE/out/" "$META/links.tsv"
}

keep_guards_working () {
  hooks_stay || return 0
  # A dry run has not swapped the trees back.
  local tree="$AGENTS" moved="$FAILED"
  if [[ "$DRY_RUN" == 1 ]]; then tree="$PRE" moved="$AGENTS"; fi
  # hooks.json and config.toml name files below ~/.agents/adapters, which just moved with the new tree.
  if [[ ! -e "$tree/adapters" && ! -L "$tree/adapters" && -d "$moved/adapters" ]]; then
    say "link $AGENTS/adapters -> $FAILED/adapters: the Codex hooks run from there"
    run ln -s "$FAILED/adapters" "$AGENTS/adapters"
    BRIDGED=1
  else
    HOOKS_BROKEN=1
    say "WARNING: THE CODEX HOOKS MAY NOT RUN: $AGENTS/adapters is taken, do not start Codex before you finish by hand"
  fi
}

print_finish_steps () {
  [[ "$CONFIG_KEPT" == 1 && "$DRY_RUN" != 1 ]] || return 0
  local live="$CODEX_DIR/config.toml" saved="$META/codex-config.toml" dst backup
  echo ''
  echo "WARNING: $live changed since the install, so it is kept, and the hooks and rules links with it."
  echo 'Every sandboxed Codex command FAILS until you finish these steps: the old layout has a symlinked'
  echo 'kb/entries, which Codex rejects as a writable root. Do them before you use Codex.'
  echo 'To finish by hand, in this order:'
  local aside="$META/codex-config.replaced.toml"
  # The next steps overwrite the live file, which may hold the only copy of the user's edits.
  # Every step can run again, and a second run must not replace that copy.
  printf '  [ -e %q ] || cp -p %q %q\n' "$aside" "$live" "$aside"
  # A config edited after an earlier run gets a copy of its own.
  local known
  known=$(printf 'cmp -s %q %q' "$live" "$aside")
  if [[ -f "$saved" ]]; then known+=$(printf ' || cmp -s %q %q' "$live" "$saved"); fi
  printf '  [ ! -e %q ] || %s || cp -p %q "$(mktemp %q.XXXXXX)"\n' "$live" "$known" "$live" "$aside"
  if [[ -f "$saved" ]]; then
    printf '  # copy the edits you want from %q into %q first\n' "$aside" "$saved"
    printf '  cp %q %q\n' "$saved" "$live"
  else
    printf '  rm -f %q\n' "$live"
  fi
  local link old
  while IFS= read -r link; do
    [[ -n "$link" ]] || continue
    printf '  [ ! -L %q ] || rm %q\n' "$link" "$link"
    old=$(awk -F'\t' -v p="$link" '$1 == p { print $2; exit }' "$META/links.tsv")
    if [[ -n "$old" ]]; then printf '  [ -e %q ] || [ -L %q ] || ln -s %q %q\n' "$link" "$link" "$old" "$link"; fi
  done <<< "$KEPT_LINKS"
  while IFS=$'\t' read -r dst backup; do
    [[ -n "$dst" && -e "$backup" ]] || continue
    if grep -qxF -- "$dst" <<< "$KEPT_LINKS"; then printf '  [ ! -e %q ] || mv %q %q\n' "$backup" "$backup" "$dst"; fi
  done < <(moved_rows)
  # Before the link goes: what is rendered now names the hooks below it.
  if [[ ! -e "$META/no-codex-state" && -d "$CODEX_STATE/out" ]]; then
    print_root_note
    echo '  # run the earlier Codex installer again: the state was rendered for the new clone'
    echo '  # (from a mnemosyne clone that is adapters/codex/install.sh; its install.sh leaves Codex alone here)'
  fi
  if [[ -L "$AGENTS/adapters" && "$(readlink "$AGENTS/adapters")" == "$FAILED/adapters" ]]; then
    # An earlier install's hooks run through the link until its installer ran.
    if [[ ! -e "$META/no-codex-state" && -d "$CODEX_STATE/out" ]]; then
      echo '  # run the next line again after the installer ran'
    fi
    print_link_removal
  fi
  [[ -e "$META/no-codex-state" ]] || return 0
  if [[ -s "$CODEX_STATE/replaced-links.tsv" ]]; then
    printf '  # keep %q: replaced-links.tsv records links replaced since the cutover\n' "$CODEX_STATE"
    return 0
  fi
  if [[ -d "$CODEX_STATE/backups" ]]; then
    printf '  [ ! -d %q ] || mv %q %q\n' "$CODEX_STATE/backups" "$CODEX_STATE/backups" "$META/codex-state-backups"
  fi
  printf '  rm -rf %q\n' "$CODEX_STATE"
}

# An alias file from before the cutover stays, and an earlier installer of another clone then does nothing.
root_file_blocks () {
  [[ -n "$CODEX_STATE" && -e "$META/swapped" && -z "$OTHER_OWNER" && ! -e "$META/no-root-file" ]] || return 1
  [[ ! -e "$META/no-codex-state" && -d "$CODEX_STATE/out" ]] || return 1
  [[ -n "$(head -n 1 "$HOME/.config/mnemosyne/root" 2>/dev/null)" ]]
}

print_root_note () {
  root_file_blocks || return 0
  local alias_file="$HOME/.config/mnemosyne/root"
  echo "  # $alias_file names $AGENTS: an earlier installer in another clone does nothing until it is gone"
  printf '  rm -f %q\n' "$alias_file"
}

# The old layout had no alias file, and with it an earlier Codex installer from another clone does nothing.
remove_root_file () {
  local alias_file="$HOME/.config/mnemosyne/root"
  if root_file_blocks; then
    say "WARNING: $alias_file names $AGENTS: an earlier Codex installer in another clone does nothing until you remove that file"
  fi
  [[ -e "$META/no-root-file" && -e "$META/swapped" && -z "$OTHER_OWNER" && -f "$alias_file" && ! -L "$alias_file" ]] || return 0
  say "remove $alias_file (written by the cutover)"
  run rm "$alias_file" || say "WARNING: could not remove $alias_file; an earlier Codex installer does nothing until you remove it"
}

# A command that keeps ~/.agents/adapters for as long as the live hooks.json runs from it.
print_link_removal () {
  local link="$AGENTS/adapters"
  local hooks="$CODEX_DIR/hooks.json"
  # hooks.json holds the path shell-quoted and JSON-encoded, so only this tail matches for every HOME.
  # Only grep's "no match" (1) lets the link go; a file it cannot read keeps it.
  printf '  if { [ ! -e %q ] && [ ! -L %q ]; } || { grep -qsF /.agents/adapters/ %q; [ $? = 1 ]; }; then [ ! -L %q ] || rm %q; else echo "link kept: hooks.json still names it or cannot be read"; fi\n' \
    "$hooks" "$hooks" "$hooks" "$link" "$link"
}

# Links into the owning clone, or into the state it shares, that moved away with ~/.agents.
restore_owner_skills () {
  [[ -n "$OTHER_OWNER" && "$SWAPPED" == 1 ]] || return 0
  local from="$FAILED/skills" tree="$AGENTS" state owner link target dst
  if [[ "$DRY_RUN" == 1 ]]; then from="$AGENTS/skills" tree="$PRE"; fi
  state="${CODEX_STATE:-${MNEMOSYNE_CODEX_STATE:-$HOME/.config/mnemosyne/state/codex}}"
  state="${state%/}"
  owner=$(cd "$OTHER_OWNER" 2>/dev/null && pwd -P || echo "$OTHER_OWNER")
  for link in "$from"/*; do
    [[ -L "$link" ]] || continue
    target=$(readlink "$link")
    case "$target" in
      "$OTHER_OWNER/"*|"$owner/"*|"$state/out/"*) ;;
      *) continue ;;
    esac
    dst="$tree/skills/${link##*/}"
    [[ ! -L "$dst" || "$(readlink "$dst")" != "$target" ]] || continue
    # Never over an entry, and never through a link into another tree.
    if [[ ! -e "$dst" && ! -L "$dst" && ! -L "$tree/skills" ]]; then
      say "put back $AGENTS/skills/${link##*/} -> $target"
      if run mkdir -p "$tree/skills" && run ln -s "$target" "$dst"; then continue; fi
    fi
    local first=""
    if [[ ! -L "$tree/skills" && ( -e "$dst" || -L "$dst" ) ]]; then first="move $AGENTS/skills/${link##*/} away first, then "; fi
    say "WARNING: skill link not put back: $AGENTS/skills/${link##*/} -> $target; ${first}run $OTHER_OWNER/install.sh"
  done
}

step '1. restore the Codex config and remove the links that point into ~/.agents'
restore_codex_config
remove_codex_links
if [[ -n "$OTHER_OWNER" ]]; then
  say "WARNING: mnemosyne is now installed from $OTHER_OWNER; its files in $CODEX_DIR and its Codex state are left alone"
fi
while IFS= read -r p; do
  [[ -L "$p" ]] || continue
  ! other_owners "$p" || continue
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

remove_root_file
restore_owner_skills
keep_guards_working

step '3. put back the files the install moved aside'
while IFS=$'\t' read -r dst backup; do
  [[ -n "$dst" ]] || continue
  ! other_owners "$dst" || continue
  if [[ ! -e "$backup" && ! -L "$backup" ]]; then
    say "WARNING: $backup is gone, $dst not restored"
    continue
  fi
  if [[ -L "$dst" ]] && into_agents "$(readlink "$dst")"; then run rm "$dst"; fi
  # A dry run has removed nothing, so only a link it would keep is known to be in the way.
  if [[ "$DRY_RUN" != 1 && ( -e "$dst" || -L "$dst" ) ]] || grep -qxF -- "$dst" <<< "$KEPT_LINKS"; then
    say "WARNING: $dst exists, left alone (the old file stays at $backup)"
    continue
  fi
  say "restore $dst from $backup"
  run mv "$backup" "$dst"
done < <(moved_rows)

step '4. recreate the old links'
while IFS=$'\t' read -r path target; do
  [[ -n "$path" ]] || continue
  ! other_owners "$path" || continue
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
print_finish_steps

if [[ "$DRY_RUN" != 1 ]]; then
  touch "$META/rolled-back"
  echo ''
  echo 'rolled back'
  if [[ "$SWAPPED" == 1 ]]; then echo "  the mnemosyne tree is kept at $FAILED"; fi
  if [[ "$HOOKS_BROKEN" == 1 && "$CONFIG_KEPT" == 1 ]]; then
    echo '  Codex is NOT rolled back: its hooks may not run and sandboxed commands fail, do not use it before you finish the steps above'
  elif [[ "$HOOKS_BROKEN" == 1 ]]; then
    echo '  Codex is NOT rolled back: its hooks may not run, do not use it before the earlier Codex installer ran'
  elif [[ "$CONFIG_KEPT" == 1 ]]; then
    echo '  Codex is NOT rolled back: sandboxed commands fail until you finish the steps above'
  elif [[ "$BRIDGED" == 1 ]]; then
    print_root_note
    echo '  after the earlier Codex installer ran (adapters/codex/install.sh of its clone, not install.sh), remove the link:'
    print_link_removal
    echo "  the Codex hooks run from that tree: do not delete it before the earlier Codex installer ran"
  fi
fi
