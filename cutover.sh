#!/usr/bin/env bash
#
# Moves this machine from the old layout (~/.agents as a plain directory, harness
# configs linked into the dotfiles repo) onto the mnemosyne repo at ~/.agents.
# Usage: cutover.sh [--dry-run] [--source <git url or path>] [--old-root <dir>] [--skip-claude-check]
#
#   --dry-run            print every step, change nothing
#   --source             where to clone mnemosyne from (default: origin of the repo this script is in)
#   --old-root           the old dotfiles root (default: derived from ~/.claude/settings.json)
#   --skip-claude-check  skip the headless claude hook check
#
# Nothing is deleted: the old ~/.agents is moved to ~/.agents.pre-move-<ts>, per-machine
# state is copied (not moved) into the clone, and the links that are retargeted are
# recorded in ~/.agents-cutover-<ts>/ so rollback.sh can recreate them. Codex's config.toml,
# which the install rewrites, is copied there too.
# On a verify failure the script prints the rollback command and exits non-zero; it
# never rolls back by itself.

set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd -P)

DRY_RUN=0
SOURCE=""
OLD_ROOT=""
SKIP_CLAUDE_CHECK=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --source) SOURCE="${2:?--source needs a value}"; shift 2 ;;
    --old-root) OLD_ROOT="${2:?--old-root needs a value}"; shift 2 ;;
    --skip-claude-check) SKIP_CLAUDE_CHECK=1; shift ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

TS=$(date +%Y%m%d-%H%M%S)
AGENTS="$HOME/.agents"
META="$HOME/.agents-cutover-$TS"
NEW="$HOME/.agents.new-$TS"
PRE="$HOME/.agents.pre-move-$TS"
PRIV="$AGENTS/kb/private"
CODEX_DIR="${CODEX_HOME:-$HOME/.codex}"
CODEX_DIR="${CODEX_DIR%/}"
# As adapters/codex/install.sh builds it.
CODEX_STATE="${MNEMOSYNE_CODEX_STATE:-$HOME/.config/mnemosyne/state/codex}"
CODEX_STATE="${CODEX_STATE%/}"

STARTED=0
step () { printf '\n== %s\n' "$1"; }
say () { printf '  %s\n' "$1"; }
die () { printf 'ABORT: %s\n' "$1" >&2; exit 1; }
run () {
  if [[ "$DRY_RUN" == 1 ]]; then
    printf '  would: %s\n' "$*"
  else
    "$@"
  fi
}

on_exit () {
  local rc=$?
  if [[ "$rc" -ne 0 && "$STARTED" == 1 ]]; then
    {
      echo ''
      echo "cutover FAILED (exit $rc). Nothing was deleted. To roll back:"
      echo "  $META/rollback.sh $META"
    } >&2
  fi
}
trap on_exit EXIT

# Fixed query set: the same output before and after is the proof the KB survived.
QUERIES=(
  "--all --brief --no-private"
  "--type feedback --brief --no-private"
  "--brief --no-private hooks"
  "--brief --no-private git"
  "--all --brief --only-private"
)

run_queries () { # agents dir, output dir
  local root="$1" out="$2" i=0 q
  mkdir -p "$out"
  for q in "${QUERIES[@]}"; do
    i=$((i + 1))
    # shellcheck disable=SC2086
    (cd "$HOME" && "$root/kb/search-kb.sh" $q) > "$out/q$i.txt" 2>&1 || echo "exit=$?" >> "$out/q$i.txt"
  done
}

list_links () { # path<TAB>target for every harness link
  local d src
  {
    [[ -d "$HOME/.claude/" ]] && find "$HOME/.claude/" -maxdepth 1 -type l
    [[ -d "$HOME/.claude/skills" && ! -L "$HOME/.claude/skills" ]] && find "$HOME/.claude/skills" -maxdepth 1 -type l
    [[ -d "$HOME/.opencode/" ]] && find "$HOME/.opencode/" -maxdepth 1 -type l
    [[ -d "$HOME/.config/opencode/" ]] && find "$HOME/.config/opencode/" -maxdepth 1 -type l
    # Only what the installer manages: a user's own nested link must be neither recorded nor removed.
    d="$HOME/.config/opencode/plugins"
    if [[ -d "$d" && ! -L "$d" && -w "$d" && -x "$d" && -L "$d/mnemosyne" ]]; then echo "$d/mnemosyne"; fi
    d="$HOME/.config/opencode/skills"
    # A link in an unwritable dir cannot be removed; verify warns about it instead.
    if [[ -d "$d" && ! -L "$d" && -w "$d" && -x "$d" ]]; then
      for src in "$SCRIPT_DIR"/adapters/opencode/skills/*; do
        if [[ -e "$src" && -L "$d/${src##*/}" ]]; then echo "$d/${src##*/}"; fi
      done
    fi
    [[ -d "$CODEX_DIR/" ]] && find "$CODEX_DIR/" -maxdepth 1 -type l
    for d in "$CODEX_DIR/rules" "$CODEX_DIR/agents"; do
      if [[ -d "$d" && ! -L "$d" ]]; then find "$d" -maxdepth 1 -type l; fi
    done
    [[ -L "$HOME/.mcp.json" ]] && echo "$HOME/.mcp.json"
    true
  } | sed 's|//|/|g' | sort -u | while IFS= read -r p; do
    printf '%s\t%s\n' "$p" "$(readlink "$p")"
  done
}

in_old_root () {
  case "$1" in
    "$OLD_ROOT/claude/.claude"|"$OLD_ROOT/claude/.claude/"*) return 0 ;;
    "$OLD_ROOT/kb"|"$OLD_ROOT/kb/"*) return 0 ;;
    "$OLD_ROOT/opencode/.opencode"|"$OLD_ROOT/opencode/.opencode/"*) return 0 ;;
  esac
  return 1
}

# Same contract as install.sh: dst<TAB>src for every link it should have made.
contract_links () {
  local root="$1" c="$1/adapters/claude" o="$1/adapters/opencode" f d
  if [[ -d "$HOME/.claude" ]]; then
    printf '%s\t%s\n' "$HOME/.claude/CLAUDE.md" "$c/CLAUDE.md"
    printf '%s\t%s\n' "$HOME/.claude/persona.md" "$root/global/persona.md"
    for f in settings.json mcp.json README.md; do
      if [[ -f "$c/$f" ]]; then printf '%s\t%s\n' "$HOME/.claude/$f" "$c/$f"; fi
    done
    for d in agents hooks rules references scripts startup workflows tests; do
      if [[ -d "$c/$d" ]]; then printf '%s\t%s\n' "$HOME/.claude/$d" "$c/$d"; fi
    done
    if [[ "$(uname -s)" == Darwin && -d "$root/skills" ]]; then
      printf '%s\t%s\n' "$HOME/.claude/skills" "$root/skills"
    fi
    printf '%s\t%s\n' "$HOME/.claude/kb" "$root/kb"
    if [[ -f "$c/mcp.json" ]]; then printf '%s\t%s\n' "$HOME/.mcp.json" "$c/mcp.json"; fi
  fi
  if [[ -d "$HOME/.opencode" ]]; then
    printf '%s\t%s\n' "$HOME/.opencode/kb" "$root/kb"
  fi
  if [[ -d "$HOME/.config/opencode" ]]; then
    for f in AGENTS.md settings.json opencode.jsonc oh-my-opencode.json; do
      if [[ -f "$o/$f" ]]; then printf '%s\t%s\n' "$HOME/.config/opencode/$f" "$o/$f"; fi
    done
    if [[ -d "$o/plugin" ]]; then printf '%s\t%s\n' "$HOME/.config/opencode/plugins/mnemosyne" "$o/plugin"; fi
    for d in skills kb snippet learnings; do
      local dst="$HOME/.config/opencode/$d" src
      if [[ "$d" == skills && -d "$dst" && ! -L "$dst" ]]; then
        if [[ -w "$dst" && -x "$dst" ]]; then
          for src in "$o"/skills/*; do
            if [[ -e "$src" ]]; then printf '%s\t%s\n' "$dst/${src##*/}" "$src"; fi
          done
        fi
      elif [[ -d "$o/$d" ]]; then
        printf '%s\t%s\n' "$dst" "$o/$d"
      fi
    done
  fi
  if [[ -d "$CODEX_DIR" && -f "$root/adapters/codex/AGENTS.md" ]]; then
    if codex_rendered "$root"; then
      printf '%s\t%s\n' "$CODEX_DIR/AGENTS.md" "$CODEX_STATE/out/AGENTS.md"
      printf '%s\t%s\n' "$CODEX_DIR/hooks.json" "$CODEX_STATE/out/hooks.json"
      printf '%s\t%s\n' "$CODEX_DIR/rules/mnemosyne.rules" "$CODEX_STATE/out/rules/default.rules"
    else
      printf '%s\t%s\n' "$CODEX_DIR/AGENTS.md" "$root/adapters/codex/AGENTS.md"
    fi
  fi
}

# True when the install could render the full Codex config.
codex_rendered () { # clone
  [[ -f "$CODEX_STATE/out/AGENTS.md" && -f "$1/adapters/codex/find-python.sh" ]] || return 1
  # shellcheck source=/dev/null
  (. "$1/adapters/codex/find-python.sh" && codex_python) >/dev/null 2>&1
}

# The first link of an older generated Codex layout: beside one, the adapter changes nothing.
# Same test as old_generated in adapters/codex/install.sh.
codex_old_link () {
  local link target dir
  for link in "$CODEX_DIR"/* "$CODEX_DIR"/rules/* "$CODEX_DIR"/agents/* "$HOME/.agents/skills"/*; do
    [[ -L "$link" ]] || continue
    target=$(readlink "$link")
    [[ "$target" == /*/out/* ]] || continue
    dir="${target%/out/*}"
    [[ "$dir" != "$CODEX_STATE" && ! "$dir" -ef "$CODEX_STATE" ]] || continue
    if [[ -f "$dir/out/.cdx-generated" || ( ! -e "$dir/out" && "$dir" == */codex ) ]]; then
      echo "$link"
      return 0
    fi
  done
}

list_stray () { # real files and dirs that are neither links, generated, nor carried
  local p name
  while IFS= read -r p; do
    name=$(basename "$p")
    case "$name" in kb|skills|.DS_Store) continue ;; esac
    echo "$p"
  done < <(find "$AGENTS" -mindepth 1 -maxdepth 1 ! -type l | sort)
  while IFS= read -r p; do
    name=$(basename "$p")
    case "$name" in
      private|action-routes.local.json|usage.log|index.*|__pycache__|.DS_Store) continue ;;
    esac
    echo "$p"
  done < <(find "$AGENTS/kb" -mindepth 1 -maxdepth 1 ! -type l | sort)
}

# ---------------------------------------------------------------- 1. preflight
step '1. preflight'
[[ -d "$AGENTS" && ! -L "$AGENTS" ]] || die "$AGENTS is not a plain directory"
if [[ -e "$AGENTS/.git" ]]; then
  origin=$(git -C "$AGENTS" remote get-url origin 2>/dev/null || echo 'no origin')
  die "$AGENTS is already a git clone ($origin); nothing to cut over"
fi
[[ -x "$AGENTS/kb/search-kb.sh" ]] || die "$AGENTS/kb/search-kb.sh is missing; the old layout is not what this script expects"

if [[ -z "$SOURCE" ]]; then
  SOURCE=$(git -C "$SCRIPT_DIR" remote get-url origin 2>/dev/null || true)
  [[ -n "$SOURCE" ]] || die 'no --source given and this script is not in a repo with an origin'
fi
if [[ -z "$OLD_ROOT" ]]; then
  settings_target=$(readlink "$HOME/.claude/settings.json" 2>/dev/null || true)
  case "$settings_target" in
    */claude/.claude/settings.json) OLD_ROOT="${settings_target%/claude/.claude/settings.json}" ;;
    *) die "cannot derive the old dotfiles root from ~/.claude/settings.json (${settings_target:-not a symlink}); pass --old-root" ;;
  esac
fi
OLD_ROOT="${OLD_ROOT%/}"
git ls-remote --exit-code "$SOURCE" HEAD >/dev/null 2>&1 || die "cannot read HEAD of $SOURCE"
say "source: $SOURCE"
say "old root: $OLD_ROOT"

if [[ -e "$PRIV" || -L "$PRIV" ]]; then
  [[ -e "$PRIV/.git" ]] || die "$PRIV exists but is not a git clone"
  [[ -z "$(git -C "$PRIV" status --porcelain)" ]] || die "$PRIV has uncommitted changes; commit or push them first"
  say "kb/private: git clone, clean, HEAD $(git -C "$PRIV" rev-parse --short HEAD 2>/dev/null || echo none)"
else
  say 'kb/private: absent'
fi

OC="$HOME/.config/opencode"
if [[ "$DRY_RUN" == 1 ]]; then
  say "would create $META and record: search-kb baselines (${#QUERIES[@]} queries), the private HEAD, every harness link"
  say 'harness links that would be recorded:'
  list_links | sed 's/^/    /'
else
  mkdir "$META"
  STARTED=1
  cp "$SCRIPT_DIR/rollback.sh" "$META/rollback.sh"
  printf '%s\n' "$HOME" > "$META/home"
  printf '%s\n' "$OLD_ROOT" > "$META/old-root"
  printf '%s\n' "$SOURCE" > "$META/source"
  printf '%s\n' "$PRE" > "$META/pre-move-path"
  if [[ ! -e "$OC/plugins" && ! -L "$OC/plugins" ]]; then touch "$META/no-opencode-plugins"; fi
  printf '%s\n' "$CODEX_DIR" > "$META/codex-home"
  printf '%s\n' "$CODEX_STATE" > "$META/codex-state"
  if [[ ! -e "$CODEX_STATE" && ! -L "$CODEX_STATE" ]]; then touch "$META/no-codex-state"; fi
  if [[ ! -e "$HOME/.config/mnemosyne/root" && ! -L "$HOME/.config/mnemosyne/root" ]]; then touch "$META/no-root-file"; fi
  # A symlinked config.toml gets neither file: the install never writes through one.
  if [[ -f "$CODEX_DIR/config.toml" && ! -L "$CODEX_DIR/config.toml" ]]; then
    (umask 077 && cp "$CODEX_DIR/config.toml" "$META/codex-config.toml")
  elif [[ ! -e "$CODEX_DIR/config.toml" && ! -L "$CODEX_DIR/config.toml" ]]; then
    touch "$META/no-codex-config"
  fi
  list_links > "$META/links.tsv"
  if [[ -e "$PRIV/.git" ]]; then git -C "$PRIV" rev-parse HEAD > "$META/private-head"; else echo none > "$META/private-head"; fi
  run_queries "$AGENTS" "$META/baseline"
  say "backup meta: $META ($(wc -l < "$META/links.tsv" | tr -d ' ') links, ${#QUERIES[@]} baseline queries)"
fi

# -------------------------------------------------------------------- 2. clone
step "2. clone $SOURCE"
run git clone --quiet "$SOURCE" "$NEW"

# ---------------------------------------------------------------- 3. carry state
step '3. carry per-machine state (copy; the originals stay in the backup)'
if [[ -d "$PRIV" ]]; then
  run cp -Rp "$PRIV" "$NEW/kb/private"
fi
for f in action-routes.local.json usage.log; do
  if [[ -f "$AGENTS/kb/$f" ]]; then run cp -p "$AGENTS/kb/$f" "$NEW/kb/$f"; fi
done

carried=()
if [[ -d "$AGENTS/skills" ]]; then
  while IFS= read -r p; do
    name=$(basename "$p")
    if [[ "$DRY_RUN" == 1 ]]; then
      say "would carry skills/$name unless the clone tracks it (decided after the clone)"
    elif [[ -e "$NEW/skills/$name" || -L "$NEW/skills/$name" ]]; then
      if diff -rq "$p" "$NEW/skills/$name" >/dev/null 2>&1; then
        say "skills/$name: in the repo, identical to the installed copy; repo copy kept"
      else
        say "skills/$name: in the repo, DIFFERS from the installed copy; repo copy kept (the old one stays in the backup)"
      fi
    else
      cp -Rp "$p" "$NEW/skills/$name"
      carried+=("skills/$name")
      say "skills/$name: installer content, carried"
    fi
  done < <(find "$AGENTS/skills" -mindepth 1 -maxdepth 1 | sort)
fi

if [[ -d "$OLD_ROOT/claude/.claude/skills" ]]; then
  while IFS= read -r p; do
    name=$(basename "$p")
    if [[ "$DRY_RUN" == 1 ]]; then
      say "would carry the old dotfiles skills/$name unless the clone tracks it (decided after the clone)"
    elif [[ -e "$NEW/skills/$name" || -L "$NEW/skills/$name" ]]; then
      say "skills/$name: in the repo or already carried; kept (the old dotfiles copy stays where it is)"
    else
      cp -Rp "$p" "$NEW/skills/$name"
      carried+=("skills/$name")
      say "skills/$name: untracked content of the old dotfiles skills dir, carried"
    fi
  done < <(find "$OLD_ROOT/claude/.claude/skills/" -mindepth 1 -maxdepth 1 | sort)
fi

stray=$(list_stray || true)
if [[ -n "$stray" ]]; then
  say 'not carried, stays in the backup (not a link, not generated):'
  printf '%s\n' "$stray" | sed "s|^$HOME|    ~|"
fi
if [[ "$DRY_RUN" != 1 ]]; then
  printf '%s\n' "$stray" > "$META/stray.txt"
  if [[ ${#carried[@]} -gt 0 ]]; then printf '%s\n' "${carried[@]}" > "$META/carried.txt"; else : > "$META/carried.txt"; fi
fi

# ----------------------------------------------------------------- 4. retarget
step "4. retarget: remove the links into $OLD_ROOT"
removed=0
if [[ "$DRY_RUN" == 1 ]]; then
  LINKS_FILE=$(mktemp)
  list_links > "$LINKS_FILE"
else
  LINKS_FILE="$META/links.tsv"
fi
# A link whose target is another recorded harness link (~/.mcp.json -> ~/.claude/mcp.json)
# counts as pointing into the old root when that link's own target does. One hop only,
# resolved from the recorded list before anything is removed.
via_recorded_link () {
  local hop
  hop=$(awk -F'\t' -v p="$1" '$1 == p { print $2; exit }' "$LINKS_FILE")
  [[ -n "$hop" ]] && in_old_root "$hop"
}

# The links in CH/rules and CH/agents that the install puts its own link over; the others are the user's.
codex_replaced_names () {
  local clone="$NEW" dir f
  if [[ "$DRY_RUN" == 1 ]]; then clone="$SCRIPT_DIR"; fi
  # Without Python, or beside old generated links, the install links neither.
  [[ -z "$(codex_old_link)" && -f "$clone/adapters/codex/find-python.sh" ]] || return 0
  # shellcheck source=/dev/null
  (. "$clone/adapters/codex/find-python.sh" && codex_python) >/dev/null 2>&1 || return 0
  echo "$CODEX_DIR/rules/mnemosyne.rules"
  for dir in "$clone" "$HOME/.config/mnemosyne/overlays"/*; do
    for f in "$dir/adapters/claude/agents"/*.md; do
      [[ -e "$f" ]] || continue
      f="${f##*/}"
      if ! grep -qsE "^[[:space:]]*agents/${f%.md}\.md[[:space:]]*(#.*)?$" "$HOME/.config/mnemosyne/overlays"/*/adapters/{claude,codex}/exclude; then
        echo "$CODEX_DIR/agents/${f%.md}.toml"
      fi
    done
  done
}
REPLACED_NAMES=$(codex_replaced_names)
users_codex_link () {
  case "$1" in
    "$CODEX_DIR/rules/"*|"$CODEX_DIR/agents/"*) ! grep -qxF -- "$1" <<< "$REPLACED_NAMES" ;;
    *) return 1 ;;
  esac
}
while IFS=$'\t' read -r path target; do
  [[ -n "$path" ]] || continue
  in_old_root "$target" || via_recorded_link "$target" || continue
  if users_codex_link "$path"; then
    say "keep $path -> $target: the install does not replace it, so it still points into the old root"
    continue
  fi
  if [[ -L "$path" ]]; then
    say "remove $path -> $target"
    if [[ "$DRY_RUN" != 1 ]]; then
      rm "$path"
      printf '%s\t%s\n' "$path" "$target" >> "$META/removed.tsv"
    fi
    removed=$((removed + 1))
  fi
done < "$LINKS_FILE"
if [[ "$DRY_RUN" == 1 ]]; then rm -f "$LINKS_FILE"; fi
say "$removed links"

# --------------------------------------------------------------------- 5. swap
step '5. swap'
# The marker goes first: if the second mv fails, rollback still knows ~/.agents may be missing.
if [[ "$DRY_RUN" != 1 ]]; then touch "$META/swapping"; fi
run mv "$AGENTS" "$PRE"
if [[ "$DRY_RUN" != 1 && "${MNEMOSYNE_CUTOVER_FAIL_AFTER_FIRST_MV:-}" == 1 ]]; then
  die 'test hook: stopping after the first mv'
fi
run mv "$NEW" "$AGENTS"
if [[ "$DRY_RUN" != 1 ]]; then touch "$META/swapped"; fi

# ------------------------------------------------------------------ 6. install
step '6. install'
if [[ "$DRY_RUN" == 1 ]]; then
  say "would run $AGENTS/install.sh"
  step 'dry run done, nothing changed'
  exit 0
fi
# The paths where the install may move a file aside. The Codex ones are listed whatever is rendered,
# so that the lists before and after the install cover the same paths.
aside_paths () {
  {
    contract_links "$AGENTS" | cut -f1
    printf '%s\n' "$CODEX_DIR/AGENTS.md" "$CODEX_DIR/hooks.json"
  } | sort -u
}
aside_list () { # dst<TAB>backup for every <dst>.pre-mnemosyne* that exists
  local dst b
  while IFS= read -r dst; do
    for b in "$dst".pre-mnemosyne*; do
      if [[ -e "$b" || -L "$b" ]]; then printf '%s\t%s\n' "$dst" "$b"; fi
    done
  done < <(aside_paths)
}
while IFS= read -r dst; do
  if [[ -f "$dst" && ! -L "$dst" ]]; then echo "$dst"; fi
done < <(aside_paths) > "$META/regular-files.txt"
aside_list | sort > "$META/aside-before.tsv"
install_rc=0
"$AGENTS/install.sh" || install_rc=$?
# rollback counts config.toml as unchanged only while it equals this copy.
record_codex_config () {
  local live="$CODEX_DIR/config.toml"
  if [[ -f "$CODEX_STATE/config.written.toml" && -f "$live" && ! -L "$live" ]] && ! cmp -s "$META/codex-config.toml" "$live"; then
    (umask 077 && cp "$live" "$META/codex-config.installed.toml")
  else
    touch "$META/codex-config-not-written"
  fi
}
record_codex_config
# The opencode and Codex installers move a regular file aside; record it so rollback can put it back
aside_list | sort > "$META/aside-after.tsv"
grep -vxFf "$META/aside-before.tsv" "$META/aside-after.tsv" > "$META/moved-aside.tmp" || true
# Renamed into place: rollback derives the rows itself when this file is missing, not when it is cut short.
mv "$META/moved-aside.tmp" "$META/moved-aside.tsv"
if [[ -s "$META/moved-aside.tsv" ]]; then say "files moved aside by the install: $(wc -l < "$META/moved-aside.tsv" | tr -d ' ') (recorded in moved-aside.tsv)"; fi
[[ "$install_rc" -eq 0 ]] || exit "$install_rc"

# ------------------------------------------------------------------- 7. verify
step '7. verify'
bad=0
ok () { say "ok: $1"; }
nok () { say "FAIL: $1"; bad=$((bad + 1)); }

AGENTS_REAL=$(cd "$AGENTS" && pwd -P)

run_queries "$AGENTS" "$META/after"
if diff -r "$META/baseline" "$META/after" > "$META/search.diff"; then
  ok "search-kb: ${#QUERIES[@]} queries identical to the baseline"
else
  nok "search-kb output differs from the baseline (see $META/search.diff)"
  head -20 "$META/search.diff" | sed 's/^/    /'
fi

before_head=$(cat "$META/private-head")
if [[ "$before_head" == none ]]; then
  if [[ -e "$PRIV" ]]; then nok 'kb/private appeared from nowhere'; else ok 'kb/private: absent before and after'; fi
elif [[ ! -e "$PRIV/.git" ]]; then
  nok 'kb/private is missing'
else
  if [[ "$(git -C "$PRIV" rev-parse HEAD)" == "$before_head" ]]; then ok 'kb/private HEAD unchanged'; else nok 'kb/private HEAD changed'; fi
  if [[ -z "$(git -C "$PRIV" status --porcelain)" ]]; then ok 'kb/private clean'; else nok 'kb/private is dirty'; fi
fi

# Items the opencode installer links only into a free path.
oc_user_item () {
  case "$1" in
    "$OC/opencode.jsonc"|"$OC/plugins/mnemosyne"|"$OC/skills"|"$OC/skills/"*) return 0 ;;
  esac
  return 1
}
# The directory that keeps the installer from making the plugin link, if any.
oc_plugin_blocker () {
  local d="$OC/plugins"
  [[ -d "$d" ]] || d="$OC"
  if [[ ! -w "$d" || ! -x "$d" ]]; then echo "$d"; fi
}
# True when $1 is a link to something that is not this item in any mnemosyne tree.
foreign_link () { # path, expected source
  local target
  [[ -L "$1" ]] || return 1
  target=$(readlink "$1")
  [[ "$target" != "$2" && "$target" != */"${2#"$AGENTS_REAL"/}" ]] && ! in_old_root "$target"
}

inside_clone () { # dir
  local dir
  dir=$(cd "$1" 2>/dev/null && pwd -P) || return 1
  while [[ "$dir" != "$HOME" && "$dir" != / ]]; do
    # shellcheck source=/dev/null
    ! (. "$AGENTS/kb/clone.sh" && is_mnemosyne_root "$dir") || return 0
    dir=$(dirname "$dir")
  done
  return 1
}
# Why the Codex install leaves $1 as it is; nothing when it should have linked it.
codex_left () { # path
  [[ "$1" == "$CODEX_DIR"/* ]] || return 0
  if [[ -n "$OLD_CODEX" ]]; then
    echo 'is not linked while old generated links are in place'
  elif [[ -L "$1" ]]; then
    local target
    target=$(readlink "$1")
    if [[ "$target" != */adapters/codex/AGENTS.md && "$target" != "$CODEX_STATE/out/"* ]]; then
      echo "is a link to $target; install never replaces it, left as is"
    fi
  elif [[ -d "$1" ]]; then
    echo 'is a directory; install never overwrites it, left as is'
  elif [[ "$1" == "$CODEX_DIR/rules/"* ]]; then
    if [[ -e "$1" ]]; then
      echo 'is a real file; install never overwrites it, left as is'
    elif [[ -e "$CODEX_DIR/rules" && ! -d "$CODEX_DIR/rules" ]] || inside_clone "$CODEX_DIR/rules"; then
      echo "is not linked: $CODEX_DIR/rules is not a directory of its own, left as is"
    fi
  fi
}
OLD_CODEX=$(codex_old_link)
if [[ -n "$OLD_CODEX" ]]; then
  say "WARN: the Codex install left old generated links alone ($OLD_CODEX); to switch: $AGENTS/adapters/codex/install.sh --replace-generated"
fi

while IFS=$'\t' read -r dst src; do
  left=$(codex_left "$dst")
  if [[ -L "$dst" && "$(readlink "$dst")" == "$src" && -e "$dst" ]]; then
    ok "$dst"
  elif [[ "$dst" == "$OC/plugins/mnemosyne" && ( -e "$OC/plugins" || -L "$OC/plugins" ) && ! -d "$OC/plugins" ]]; then
    say "WARN: $OC/plugins is not a directory; plugin not linked, left as is"
  elif [[ "$dst" == "$OC/plugins/mnemosyne" && -n "$(oc_plugin_blocker)" ]]; then
    say "WARN: $(oc_plugin_blocker) is not writable; plugin not linked, left as is"
  elif oc_user_item "$dst" && foreign_link "$dst" "$src"; then
    say "WARN: $dst is a link to $(readlink "$dst"); install never replaces it, left as is"
  elif oc_user_item "$dst" && [[ -f "$dst" && ! -L "$dst" ]]; then
    say "WARN: $dst is a real file or directory; install never overwrites it, left as is"
  elif [[ -n "$left" ]]; then
    say "WARN: $dst $left"
  elif [[ -d "$dst" && ! -L "$dst" && "$dst" == "$HOME/.config/opencode"/* ]]; then
    say "WARN: $dst is a real file or directory; install never overwrites it, left as is"
    if [[ -d "$dst" ]]; then
      while IFS= read -r nested; do
        nested_target=$(readlink "$nested")
        if in_old_root "$nested_target"; then
          say "WARN: $nested -> $nested_target left pointing into the old root"
        fi
      done < <(find "$dst" -mindepth 1 -maxdepth 1 -type l | sort)
    fi
  else
    nok "$dst should resolve to $src (is: $(readlink "$dst" 2>/dev/null || echo 'not a link'))"
  fi
done < <(contract_links "$AGENTS_REAL")

# A real skills or plugins dir has no row of its own, so its leftover links are reported here.
if [[ -d "$OC/skills" && ! -L "$OC/skills" && ( ! -w "$OC/skills" || ! -x "$OC/skills" ) ]]; then
  say "WARN: $OC/skills is not writable; skills not linked, left as is"
fi
for d in "$OC/skills" "$OC/plugins"; do
  [[ -d "$d" && ! -L "$d" ]] || continue
  while IFS= read -r nested; do
    nested_target=$(readlink "$nested")
    if in_old_root "$nested_target"; then
      say "WARN: $nested -> $nested_target left pointing into the old root"
    fi
  done < <(find "$d" -mindepth 1 -maxdepth 1 -type l | sort)
done

if [[ -e "$HOME/.claude/AGENTS.md" || -L "$HOME/.claude/AGENTS.md" ]]; then
  nok '~/.claude/AGENTS.md still exists (loads the global instructions twice)'
else
  ok 'no ~/.claude/AGENTS.md'
fi

hook_check () {
  if [[ "$SKIP_CLAUDE_CHECK" == 1 ]]; then
    say 'skipped: claude hook check (--skip-claude-check)'
    return 0
  fi
  if ! command -v claude >/dev/null 2>&1; then
    # no claude on this machine: at least run a hook directly with a sample payload
    if printf '{"prompt":"hello"}' | "$HOME/.claude/hooks/plan-model-reminder.sh" >/dev/null 2>&1; then
      ok 'claude not installed; hook plan-model-reminder.sh exits 0 on a sample payload'
    else
      nok 'hook plan-model-reminder.sh failed on a sample payload'
    fi
    return 0
  fi
  # The PostToolUse Bash hook (log-bash-command.sh) appends the command to ~/.claude/command-log.txt.
  local marker="mnemosyne-cutover-check-$TS" cwd="$META/claude-check-cwd" limit="" prompt
  mkdir "$cwd"
  if command -v gtimeout >/dev/null 2>&1; then limit=gtimeout; elif command -v timeout >/dev/null 2>&1; then limit=timeout; fi
  prompt="Run this exact shell command with the Bash tool and reply with its output only: echo $marker"
  if [[ -n "$limit" ]]; then
    (cd "$cwd" && "$limit" 180 claude -p "$prompt" --allowedTools Bash) > "$META/claude-check.out" 2>&1 || true
  else
    (cd "$cwd" && claude -p "$prompt" --allowedTools Bash) > "$META/claude-check.out" 2>&1 || true
  fi
  if grep -qF "$marker" "$HOME/.claude/command-log.txt" "$HOME/.claude/command-log.txt.1" 2>/dev/null; then
    ok 'headless claude fired the PostToolUse Bash hook (marker in ~/.claude/command-log.txt)'
  else
    nok "headless claude did not fire the hook: marker missing from ~/.claude/command-log.txt (see $META/claude-check.out)"
  fi
}
hook_check

echo ''
if [[ "$bad" -ne 0 ]]; then
  echo "verify: $bad check(s) failed" >&2
  exit 1
fi
echo 'cutover OK'
echo "  backup meta:        $META"
echo "  previous ~/.agents: $PRE"
echo "  roll back with:     $META/rollback.sh $META"
