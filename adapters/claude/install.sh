#!/usr/bin/env bash
#
# Claude Code links. Usage: install.sh [--dry-run]
# Run by the repo-root install.sh; safe to run on its own.

set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd -P)
CONFIG_DIR="$HOME/.config/mnemosyne"
# The root that owns the links: the repo-root install.sh sets it (the previous root, or this clone on a fresh machine or --adopt); run alone, the alias file names it.
OWNER_ROOT="${MNEMOSYNE_OWNER_ROOT-$(head -n 1 "$CONFIG_DIR/root" 2>/dev/null || true)}"
CLAUDE_SRC="$ROOT/adapters/claude"
CLAUDE_HOME="$HOME/.claude"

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

# shellcheck source=/dev/null
source "$ROOT/kb/clone.sh"
# shellcheck source=/dev/null
source "$CLAUDE_SRC/overlay-lib.sh"
OWNS=1
[[ -z "$OWNER_ROOT" || "$OWNER_ROOT" == "$ROOT" ]] || OWNS=0

link_items () { # kind
  if [[ "$DRY_RUN" == 1 ]]; then
    "$CLAUDE_SRC/link-items.sh" "$1" --dry-run
  else
    "$CLAUDE_SRC/link-items.sh" "$1"
  fi
}

# True when ~/.claude/$1 takes one link per item: an overlay adds to it, or it is already a real directory of our links.
per_item () {
  local dir="$CLAUDE_HOME/$1" src="$CLAUDE_SRC/$1" link current
  [[ "$OWNS" == 1 ]] || return 1
  ! has_overlay || return 0
  [[ -d "$dir" && ! -L "$dir" ]] || return 1
  [[ ! -f "$CONFIG_DIR/state/per-item/$1" ]] || return 0
  for link in "$dir"/*; do
    [[ -L "$link" ]] || continue
    current=$(readlink "$link")
    [[ "$current" == "$src/$(basename "$link")" ]] && return 0
    overlay_link "$current" "$1" "$(basename "$link")" && return 0
    other_root_link "$current" "$src/$(basename "$link")" && return 0
  done
  return 1
}

# A config the overlays add to or exclude from is generated; otherwise, with no earlier output, it stays a link.
config_file () { # name in adapters/claude, destination, state name
  local src="$CLAUDE_SRC/$1" dst="$2" state="$CONFIG_DIR/state/$3" overlay server args=() drop=()
  if [[ "$OWNS" == 1 ]]; then
    while IFS= read -r overlay; do
      [[ ! -f "$overlay/adapters/claude/$1" ]] || args+=("$overlay/adapters/claude/$1")
    done < <(overlay_list)
    if [[ "$1" == mcp.json ]]; then
      while IFS= read -r server; do
        drop+=("--exclude-mcp=$server")
      done < <(excluded_mcp_servers)
    fi
  fi
  if [[ "$OWNS" == 1 && ( ${#args[@]} -gt 0 || ${#drop[@]} -gt 0 || -f "$state" ) ]]; then
    local flags=()
    [[ "$DRY_RUN" != 1 ]] || flags=(--dry-run)
    ! ours_link "$dst" "$src" || flags+=(--ours)
    if python3 -I -B "$CLAUDE_SRC/gen-config.py" --base "$src" --dest "$dst" --state "$state" \
      ${flags[@]+"${flags[@]}"} \
      ${drop[@]+"${drop[@]}"} ${args[@]+"${args[@]}"}; then
      # With no overlay file or exclude and nothing left to restore, fall through to the plain link.
      [[ ! -e "$dst" && ! -L "$dst" && ${#args[@]} -eq 0 && ${#drop[@]} -eq 0 ]] || return 0
    else
      warn "$dst was not generated"
      # A missing config would lose the base deny list; an existing file keeps what it has.
      [[ ! -e "$dst" || -L "$dst" ]] || return 0
      # The plain link would bring an excluded server back.
      [[ ${#drop[@]} -eq 0 ]] || return 0
    fi
  fi
  link_one "$src" "$dst"
}

# True when $1 is a link that link_one would keep or replace for source $2.
ours_link () {
  local current
  [[ -L "$1" ]] || return 1
  current=$(readlink "$1")
  [[ "$current" == "$2" ]] || other_root_link "$current" "$2" || { [[ ! -e "$1" ]] && stale_clone_link "$current" "$2"; }
}

warn_unknown_excludes () {
  local entry kind name base
  while IFS= read -r entry; do
    [[ "$entry" != plugins && "$entry" != mcp/?* ]] || continue  # gen-config.py reports unknown servers
    kind="${entry%%/*}"
    name="${entry#*/}"
    case "$kind" in
      skills) base="$ROOT/skills" ;;
      agents|rules|references|scripts|workflows) base="$CLAUDE_SRC/$kind" ;;
      *) base="" ;;
    esac
    if [[ -z "$base" || "$entry" != */* || -z "$name" || "$name" == */* || ! -e "$base/$name" ]]; then
      warn "unknown exclude entry: $entry"
    fi
  done < <(exclude_entries)
}

echo ''
if [[ ! -d "$CLAUDE_HOME" ]]; then
  info 'no ~/.claude, Claude Code not set up'
  exit 0
fi
info 'setting up Claude Code config directory'

[[ "$OWNS" == 0 ]] || overlays_available || exit 3

if [[ -e "$CLAUDE_HOME/AGENTS.md" || -L "$CLAUDE_HOME/AGENTS.md" ]]; then
  warn "$CLAUDE_HOME/AGENTS.md exists: it makes the global instructions load twice (CLAUDE.md already imports them); not removed"
fi

link_one "$CLAUDE_SRC/CLAUDE.md" "$CLAUDE_HOME/CLAUDE.md"
link_one "$ROOT/global/persona.md" "$CLAUDE_HOME/persona.md"
[[ "$OWNS" == 0 ]] || warn_unknown_excludes

[[ ! -f "$CLAUDE_SRC/settings.json" ]] || config_file settings.json "$CLAUDE_HOME/settings.json" claude-settings.json
[[ ! -f "$CLAUDE_SRC/mcp.json" ]] || config_file mcp.json "$CLAUDE_HOME/mcp.json" claude-mcp.json
[[ ! -f "$CLAUDE_SRC/README.md" ]] || link_one "$CLAUDE_SRC/README.md" "$CLAUDE_HOME/README.md"

# hooks, startup and tests stay directory links: overlay scripts run from their own paths.
for d in agents hooks rules references scripts startup tests workflows; do
  [[ -d "$CLAUDE_SRC/$d" ]] || continue
  case "$d" in
    agents|rules|references|scripts|workflows)
      if per_item "$d"; then link_items "$d"; continue; fi ;;
  esac
  link_one "$CLAUDE_SRC/$d" "$CLAUDE_HOME/$d"
done

if [[ -d "$ROOT/skills" ]]; then
  # off macOS, or once the directory is real, one link per skill so that others can share it
  if [[ "$(uname -s)" != Darwin || ( -d "$CLAUDE_HOME/skills" && ! -L "$CLAUDE_HOME/skills" ) ]] \
    || { [[ "$OWNS" == 1 ]] && has_overlay; }; then
    link_items skills
  else
    link_one "$ROOT/skills" "$CLAUDE_HOME/skills"
  fi
fi

# The KB link (~/.claude/kb) is made by kb/install.sh.

for d in sessions learnings logs ideas costs; do
  if [[ -d "$CLAUDE_HOME/$d" ]]; then
    success "$d/: ok, already exists"
  elif [[ "$DRY_RUN" == 1 ]]; then
    info "would create $CLAUDE_HOME/$d"
  else
    mkdir -p "$CLAUDE_HOME/$d"
    success "$d/ created"
  fi
done

[[ ! -f "$CLAUDE_SRC/mcp.json" ]] || config_file mcp.json "$HOME/.mcp.json" home-mcp.json

# The hooks ship as a plugin (plugin/), served by the marketplace at the repo
# root. A local-directory plugin loads in place, so a pull reaches the next session.
# MNEMOSYNE_CLAUDE_BIN names the claude binary (tests use a fake one).
claude_bin="${MNEMOSYNE_CLAUDE_BIN:-claude}"
# The mods (agent rows, health row and pane) are plugins of the same marketplace.
mod_plugins="mnemosyne-agents mnemosyne-health"
# Registered marketplace names, one per line: the list command, else the keys of known_marketplaces.json.
registered_marketplaces () {
  local names known_file="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/known_marketplaces.json"
  if names=$("$claude_bin" plugin marketplace list --json 2>/dev/null); then
    printf '%s\n' "$names" | { grep -o '"name"[[:space:]]*:[[:space:]]*"[^"]*"' || true; } | sed 's/^[^:]*:[[:space:]]*"//; s/"$//'
  elif [[ -f "$known_file" ]]; then
    { grep -o '"[^"]*"[[:space:]]*:[[:space:]]*{' "$known_file" || true; } | sed 's/^"//; s/".*//'
  fi
}

if [[ -n "$OWNER_ROOT" && "$OWNER_ROOT" != "$ROOT" ]]; then
  other_root_note "hooks and mod plugins left as registered from $OWNER_ROOT (the mnemosyne root in use, not $ROOT; install.sh --adopt moves it)"
elif is_excluded plugins; then
  info "plugins excluded by an overlay: no marketplace or plugin install. Load them with CLAUDE_CODE_PLUGIN_DIRS, and uninstall any mnemosyne plugin installed earlier, or its hooks run twice"
elif [[ -L "$CLAUDE_HOME/settings.json" ]] && ! ours_link "$CLAUDE_HOME/settings.json" "$CLAUDE_SRC/settings.json"; then
  warn "$CLAUDE_HOME/settings.json is a symlink to $(readlink "$CLAUDE_HOME/settings.json"), not ours: plugin step skipped, since claude would write into that file. Remove the link and rerun"
elif ! command -v "$claude_bin" >/dev/null 2>&1; then
  warn "no claude on PATH: hooks plugin not installed; rerun this installer once Claude Code is installed"
elif [[ "$DRY_RUN" == 1 ]]; then
  info "would add the marketplace at $ROOT and install mnemosyne@mnemosyne (hooks)"
  for mod in $mod_plugins; do info "would install $mod@mnemosyne"; done
else
  # marketplace add writes this machine's absolute path into user settings. When
  # those are this repo's settings.json, put its bytes back: the plugin still
  # loads from ~/.claude/plugins/known_marketplaces.json.
  # A generated settings.json gets the same treatment, or the write reads as a user edit on the next run.
  settings_backup=""
  settings_restore=""
  if [[ "$CLAUDE_HOME/settings.json" -ef "$CLAUDE_SRC/settings.json" ]]; then
    settings_restore="$CLAUDE_SRC/settings.json"
  elif [[ -f "$CLAUDE_HOME/settings.json" && ! -L "$CLAUDE_HOME/settings.json" && -f "$CONFIG_DIR/state/claude-settings.json" ]]; then
    settings_restore="$CLAUDE_HOME/settings.json"
  fi
  if [[ -n "$settings_restore" ]]; then
    settings_backup=$(mktemp)
    cp -p "$settings_restore" "$settings_backup"
  fi
  registered=$(registered_marketplaces)
  if [[ "${MNEMOSYNE_ADOPT:-0}" == 1 ]] && printf '%s\n' "$registered" | grep -qx 'mnemosyne'; then
    "$claude_bin" plugin marketplace remove mnemosyne >/dev/null 2>&1 \
      || warn "could not remove the marketplace mnemosyne: run '$claude_bin plugin marketplace remove mnemosyne'"
  fi
  if "$claude_bin" plugin marketplace add "$ROOT" --scope user >/dev/null 2>&1 \
    && "$claude_bin" plugin install mnemosyne@mnemosyne --scope user >/dev/null 2>&1; then
    success 'hooks plugin mnemosyne@mnemosyne installed'
  else
    warn "hooks plugin not installed: run '$claude_bin plugin marketplace add $ROOT' and '$claude_bin plugin install mnemosyne@mnemosyne'"
  fi
  for mod in $mod_plugins; do
    if "$claude_bin" plugin install "$mod@mnemosyne" --scope user >/dev/null 2>&1; then
      success "mod plugin $mod@mnemosyne installed"
    else
      warn "mod plugin not installed: run '$claude_bin plugin install $mod@mnemosyne --scope user'"
    fi
  done
  if [[ -n "$settings_backup" ]]; then
    if ! cmp -s "$settings_backup" "$settings_restore"; then
      cat "$settings_backup" > "$settings_restore"
      touch -r "$settings_backup" "$settings_restore"
    fi
    rm -f "$settings_backup"
  fi
fi

# The removed subagent tracker left a cache that only it wrote. Only the owning clone cleans it up.
subagent_cache="${CLAUDE_CONFIG_DIR:-$CLAUDE_HOME}/state/subagents"
if [[ ( -z "$OWNER_ROOT" || "$OWNER_ROOT" == "$ROOT" ) && ( -e "$subagent_cache" || -L "$subagent_cache" ) ]]; then
  if [[ "$DRY_RUN" == 1 ]]; then
    info "would delete the old subagent cache $subagent_cache"
  else
    rm -rf "$subagent_cache"
    success "old subagent cache $subagent_cache deleted"
  fi
fi

# Make scripts executable (inside the repo only)
if [[ "$DRY_RUN" == 1 ]]; then
  info 'would make hooks, scripts and tests executable'
else
  for d in hooks scripts tests; do
    for s in "$CLAUDE_SRC/$d/"*.sh; do
      [[ -e "$s" ]] || continue
      chmod +x "$s"
    done
  done
  success 'scripts made executable'
fi

success 'Claude Code configuration installed'
