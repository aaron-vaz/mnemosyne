# Sourced by the Claude installers. An overlay is a directory (usually a symlink into another repo) under
# ~/.config/mnemosyne/overlays that mirrors this repo's layout and only adds to it.
# shellcheck shell=bash

OVERLAYS="$HOME/.config/mnemosyne/overlays"

# One overlay per line, in name order. Paths go through OVERLAYS, so a link below it stays recognisable as ours.
overlay_list () {
  local overlay
  for overlay in "$OVERLAYS"/*; do
    [[ -d "$overlay" ]] && printf '%s\n' "$overlay"
  done
  return 0
}

# A link whose target is missing is an overlay that is not available, not one that was removed.
# Fails, with a warning per link, when there is one.
overlays_available () {
  local overlay status=0
  for overlay in "$OVERLAYS"/*; do
    [[ -L "$overlay" && ! -e "$overlay" ]] || continue
    printf '  [ WARN ] overlay %s points at %s, which is missing: nothing changed. Restore the target or remove the link, then rerun\n' \
      "$overlay" "$(readlink "$overlay")" >&2
    status=1
  done
  return "$status"
}

has_overlay () { [[ -n "$(overlay_list)" ]]; }

# Every entry of every overlay's adapters/claude/exclude.
exclude_entries () {
  local overlay line
  while IFS= read -r overlay; do
    [[ -f "$overlay/adapters/claude/exclude" ]] || continue
    while IFS= read -r line || [[ -n "$line" ]]; do
      line="${line%%#*}"
      line="${line#"${line%%[![:space:]]*}"}"
      line="${line%"${line##*[![:space:]]}"}"
      [[ -z "$line" ]] || printf '%s\n' "$line"
    done < "$overlay/adapters/claude/exclude"
  done < <(overlay_list)
}

# Server names from the "mcp/<server>" entries.
excluded_mcp_servers () {
  local entry
  while IFS= read -r entry; do
    [[ "$entry" != mcp/?* ]] || printf '%s\n' "${entry#mcp/}"
  done < <(exclude_entries)
}

is_excluded () { # entry. The files are read on the first call only.
  [[ -n "${EXCLUDES+x}" ]] || EXCLUDES=$(exclude_entries)
  [[ $'\n'"$EXCLUDES"$'\n' == *$'\n'"$1"$'\n'* ]]
}

# True when a link's target is what the installer itself makes from an overlay, so a hand-made link into one stays.
overlay_link () { # target, kind, link name
  local rest name sub
  [[ "$1" == "$OVERLAYS"/* ]] || return 1
  rest="${1#"$OVERLAYS"/}"
  name="${rest%%/*}"
  sub="${rest#*/}"
  case "$2" in
    skills) [[ "$sub" == "skills/$3" ]] ;;
    rules) [[ "$sub" == "adapters/claude/rules/$3" || ( "$sub" == global/AGENTS.md && "$3" == "overlay-$name.md" ) ]] ;;
    *) [[ "$sub" == "adapters/claude/$2/$3" ]] ;;
  esac
}
