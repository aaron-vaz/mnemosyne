#!/usr/bin/env bash
# The cdx launcher. Sourced, never executed, by bash and zsh: no zsh-only syntax, and no local named
# "path" or "status" (zsh special parameters).

if [[ -n "${BASH_SOURCE[0]:-}" ]]; then
    _CDX_SRC_DIR=${BASH_SOURCE[0]}
else
    # bash cannot parse the zsh expansion, hence the eval.
    eval '_CDX_SRC_DIR=${(%):-%x}'
fi
# cd output is discarded: a chpwd hook or CDPATH can print into the substitution.
# builtin: the user's shell can replace cd with a function, and this file is sourced into it.
_CDX_SRC_DIR=$(builtin cd -P "$(dirname "$_CDX_SRC_DIR")" >/dev/null && pwd -P)
# shellcheck source=find-python.sh
source "$_CDX_SRC_DIR/find-python.sh"

cdx() { _cdx_main "$@"; }

_cdx_dir() { printf '%s' "${CDX_CODEX_DIR:-$_CDX_SRC_DIR}"; }

_cdx_root() { (builtin cd -P "$(_cdx_dir)/../.." >/dev/null && pwd -P); }

_cdx_codex_home() { printf '%s' "${CODEX_HOME:-$HOME/.codex}"; }

_cdx_state() { printf '%s' "${MNEMOSYNE_CODEX_STATE:-$HOME/.config/mnemosyne/state/codex}"; }

# True when $1 is a link into the generated dir of an earlier install, outside the state dir $2.
_cdx_old_generated_link() {
    local target base
    [[ -L "$1" ]] || return 1
    target=$(readlink "$1")
    [[ "$target" == /*/out/* ]] || return 1
    base=${target%/out/*}
    [[ "$base/out" != "$2/out" && ! "$base" -ef "$2" ]] || return 1
    [[ -f "$base/out/.cdx-generated" ]] && return 0
    [[ ! -e "$base/out" && "$base" == */codex ]]
}

_cdx_usage() {
    cat <<'EOF'
Usage: cdx [-n|--new [name]] [-m|--multi] [-r|--pick] [codex args / prompt...]
       cdx doctor      check the Codex setup (offline checks run without codex)
       cdx --help

  (no args)   attach to the tmux session for this dir, else offer to resume the last codex session
  -n [name]   force a new tmux session (name: explicit > branch > time)
  -r|--pick   choose a previous session and resume it
  <prompt>    start a new tmux session with that prompt

Without tmux, codex runs directly in this terminal.
Env: CDX_MODEL, CDX_EFFORT, CDX_COMPACT_WINDOW override config.toml defaults for this launch;
     CDX_NO_UPDATE=1 skips "codex update"; CDX_ALLOW_UNSANDBOXED=1 starts codex without a config.toml.
EOF
}

# Fills the global array _CDX_CMD with the codex invocation (before any resume/prompt args).
_cdx_build_cmd() {
    _CDX_CMD=(codex)
    if [[ -n "${CDX_MODEL:-}" ]]; then
        _CDX_CMD+=(-m "$CDX_MODEL")
    fi
    if [[ -n "${CDX_EFFORT:-}" ]]; then
        _CDX_CMD+=(-c "model_reasoning_effort=\"$CDX_EFFORT\"")
    fi
    if [[ -n "${CDX_COMPACT_WINDOW:-}" ]]; then
        _CDX_CMD+=(-c "model_auto_compact_token_limit=$CDX_COMPACT_WINDOW")
    fi
}

_cdx_overlay_dirs() {
    find "$HOME/.config/mnemosyne/overlays" -mindepth 1 -maxdepth 1 2>/dev/null | LC_ALL=C sort
}

_cdx_unset_overlay_hooks() {
    unset -f cdx_overlay_pre_launch 2>/dev/null
    unset -f cdx_overlay_install_hint 2>/dev/null
    return 0
}

# Sources every overlay's cdx.sh in name order. Mode "launch" runs its pre-launch hook; mode "hint"
# collects the install hints into _CDX_HINT. The list is read on fd 3 so that hooks keep the real stdin.
_cdx_overlays() {
    local mode="$1" overlay script hint
    _CDX_HINT=""
    while IFS= read -r overlay <&3; do
        script="$overlay/adapters/codex/cdx.sh"
        [[ -f "$script" ]] || continue
        _cdx_unset_overlay_hooks
        if ! source "$script" 3<&-; then
            echo "WARN $script failed to load, continuing" >&2
            continue
        fi
        if [[ "$mode" == launch ]]; then
            typeset -f cdx_overlay_pre_launch >/dev/null 2>&1 || continue
            cdx_overlay_pre_launch 3<&- || echo "WARN cdx_overlay_pre_launch from $script failed, continuing" >&2
        else
            typeset -f cdx_overlay_install_hint >/dev/null 2>&1 || continue
            hint=$(cdx_overlay_install_hint 3<&-) || continue
            [[ -z "$hint" ]] || _CDX_HINT="$_CDX_HINT; $hint"
        fi
    done 3< <(_cdx_overlay_dirs)
    _cdx_unset_overlay_hooks
}

# Builds and links. After a failure codex starts only when the hooks and the forbidding rules are
# still in place, so the sandbox never runs without them by accident.
_cdx_sync_config() {
    local dir codex_home hooks rules legacy=0
    # The installed hooks need it too, so an earlier install does not help.
    if ! codex_python >/dev/null; then
        echo "no Python 3.11+ found (set CDX_PYTHON): the hooks cannot run; not launching codex" >&2
        return 1
    fi
    dir=$(_cdx_dir)
    codex_home=$(_cdx_codex_home)
    hooks="$codex_home/hooks.json"
    rules="$codex_home/rules/mnemosyne.rules"
    if [[ ! -e "$rules" && ! -L "$rules" && -f "$codex_home/rules/default.rules" ]] &&
        _cdx_old_generated_link "$codex_home/rules/default.rules" "$(_cdx_state)"; then
        legacy=1
    fi
    if "$dir/install.sh" --links-only >&2; then
        [[ $legacy -eq 0 || -e "$rules" ]] ||
            echo "WARN this machine still uses the old generated links; to switch: $dir/install.sh --replace-generated" >&2
        return 0
    fi
    if [[ -f "$hooks" && -f "$rules" ]]; then
        echo "WARN install.sh failed, launching with the installed hooks and rules (run: cdx doctor)" >&2
        return 0
    fi
    if [[ -f "$hooks" && $legacy -eq 1 ]]; then
        echo "WARN install.sh failed, launching with the old generated links (to switch: $dir/install.sh --replace-generated)" >&2
        return 0
    fi
    echo "install.sh failed and the hooks or rules are missing; not launching codex (run: cdx doctor)" >&2
    return 1
}

# Without the profile codex runs with its own defaults, which deny no credential reads.
_cdx_check_profile() {
    local config install_sh py want active
    config="$(_cdx_codex_home)/config.toml"
    install_sh="$(_cdx_root)/install.sh"
    if [[ ! -f "$config" ]]; then
        echo "WARN no $config: the claude-parity sandbox profile is not installed (run: $install_sh)" >&2
        [[ "${CDX_ALLOW_UNSANDBOXED:-}" != 1 ]] || return 0
        echo "not launching codex (CDX_ALLOW_UNSANDBOXED=1 overrides)" >&2
        return 1
    fi
    py=$(codex_python) || return 1
    want=$(_cdx_default_profile "$py" "$(_cdx_state)/out/config.toml")
    want=${want:-claude-parity}
    active=$(_cdx_default_profile "$py" "$config")
    [[ "$active" == "$want" ]] ||
        echo "WARN the $want sandbox profile is not active in $config (run: $install_sh)" >&2
}

_cdx_default_profile() {
    "$1" -I -c 'import sys, tomllib; print(tomllib.load(open(sys.argv[1], "rb")).get("default_permissions", ""))' \
        "$2" 2>/dev/null
}

# True when the physical directory $1 is one the profile protects: the sandbox gives write on the exact
# cwd, so a session there could change it. The nearest match wins, so the writable directories inside a
# protected one stay usable. -ef sees through links and a case-insensitive filesystem.
_cdx_dir_is_code() {
    local dir="$1" root state candidate overlay
    local protected allowed
    [[ "$dir" == /* ]] || return 0
    root=$(_cdx_root)
    state=$(_cdx_state)
    protected=("$root/adapters" "$root/skills" "$root/global" "$root/docs" "$root/tests" "$root/.claude-plugin"
        "$root/kb" "$(_cdx_codex_home)" "$state" "$HOME/.config/mnemosyne/overlays")
    while IFS= read -r overlay; do
        [[ -z "$overlay" ]] || protected+=("$overlay")
    done <<<"$(_cdx_overlay_dirs)"
    allowed=("$root/kb/entries" "$root/kb/private" "$state/session")
    while :; do
        for candidate in "${protected[@]}"; do
            [[ ! "$dir" -ef "$candidate" ]] || return 0
        done
        for candidate in "${allowed[@]}"; do
            [[ ! "$dir" -ef "$candidate" ]] || return 1
        done
        [[ "$dir" != / ]] || return 1
        dir=$(dirname "$dir")
    done
}

# Sets _CDX_CD to the last -C/--cd directory among the codex args, in every spelling codex accepts.
_cdx_find_cd_arg() {
    local arg take=0
    _CDX_CD=""
    for arg in "$@"; do
        if [[ $take -eq 1 ]]; then
            _CDX_CD="$arg"
            take=0
            continue
        fi
        case "$arg" in
            --) return 0 ;;
            -C | --cd) take=1 ;;
            --cd=*) _CDX_CD="${arg#--cd=}" ;;
            -C=*) _CDX_CD="${arg#-C=}" ;;
            -C?*) _CDX_CD="${arg#-C}" ;;
        esac
    done
}

# True, with a message, when the cwd or the -C directory among the codex args is protected. A -C value
# that is not a directory is left for codex to reject.
_cdx_refuse_code_dirs() {
    local cwd dir target
    cwd=$(pwd -P)
    dir="$cwd"
    if ! _cdx_dir_is_code "$dir"; then
        _cdx_find_cd_arg "$@"
        [[ -n "$_CDX_CD" ]] || return 1
        target="$_CDX_CD"
        [[ "$target" == /* ]] || target="$cwd/$target"
        dir=$(builtin cd -P -- "$target" >/dev/null 2>&1 && pwd -P) || return 1
        _cdx_dir_is_code "$dir" || return 1
    fi
    echo "not launching codex in $dir: a session here could write code that runs outside the sandbox." >&2
    echo "Start from the clone root ($(_cdx_root)) or another directory." >&2
}

_cdx_new_session_name() {
    local explicit_name="$1" base_name="$2" ts branch
    ts=$(date +%H%M)
    if [[ -n "$explicit_name" ]]; then
        printf '%s\n' "${base_name}-$(printf '%s' "$explicit_name" | sed 's/[^a-zA-Z0-9_-]/-/g')-${ts}"
        return
    fi
    branch=$(git rev-parse --abbrev-ref HEAD 2>/dev/null | sed 's/[^a-zA-Z0-9_-]/-/g') || branch=""
    if [[ -n "$branch" && "$branch" != "HEAD" ]]; then
        printf '%s\n' "${base_name}-${branch}-${ts}"
    else
        printf '%s\n' "${base_name}-${ts}"
    fi
}

# Prints "age_str TAB summary TAB branch TAB session_id" per rollout whose cwd is $PWD, newest first.
# Reads sessions/YYYY/MM/DD/rollout-*.jsonl, whose first line is session_meta.
_cdx_list_sessions() {
    local py
    py=$(codex_python) || py=python3
    "$py" -I -c '
import glob, json, os, sys, time
cwd, root, max_age = sys.argv[1], sys.argv[2], float(sys.argv[3])
files = glob.glob(os.path.join(root, "sessions", "**", "rollout-*.jsonl"), recursive=True)
files.sort(key=os.path.getmtime, reverse=True)
def fmt_age(s):
    if s < 60: return "just now"
    if s < 3600: return "%dm ago" % (s // 60)
    if s < 86400: return "%dh ago" % (s // 3600)
    return "%dd ago" % (s // 86400)
now, shown = time.time(), 0
for path in files[:200]:
    age = int(now - os.path.getmtime(path))
    if age > max_age: continue
    try:
        with open(path) as f:
            first = json.loads(f.readline())
            p = first.get("payload", first)
            if p.get("cwd") != cwd: continue
            sid = p.get("id") or os.path.basename(path)[:-6][-36:]
            branch = (p.get("git") or {}).get("branch", "")
            summary = ""
            for line in f:
                try: obj = json.loads(line)
                except ValueError: continue
                q = obj.get("payload", {})
                if q.get("role") != "user": continue
                for c in q.get("content", []):
                    t = c.get("text", "") if isinstance(c, dict) else ""
                    if t and not t.startswith("<"):
                        summary = t[:70].replace("\n", " ")
                        break
                if summary: break
    except (OSError, ValueError, AttributeError): continue
    print("\t".join([fmt_age(age), summary or "(no summary)", branch, sid]))
    shown += 1
    if shown >= 30: break
' "$PWD" "$(_cdx_codex_home)" "${CDX_MAX_AGE_S:-604800}" 2>/dev/null
}

_cdx_has_tmux() { command -v tmux >/dev/null 2>&1; }

# Sets _CDX_RENAME_REQUEST to an unused path for one launch: a shared one let any session's watcher
# take another's name. The file is flat in the session dir, which the sandbox can write, so there is
# no directory to swap for a link, and it is not left there empty.
_cdx_new_rename_request() {
    local session_dir
    session_dir="$(_cdx_state)/session"
    mkdir -p "$session_dir"
    _CDX_RENAME_REQUEST=$(mktemp "$session_dir/.rename-request.XXXXXX") || return 1
    rm -f "$_CDX_RENAME_REQUEST"
}

# Renames the tmux session when its request file is written. The sandbox can write that file, so a
# link is never followed. Targets are "=name": a bare name prefix-matches, so an ended session's
# watcher would rename another whose name starts with it.
_cdx_start_rename_watcher() {
    local watch_name="$1" rename_file
    _CDX_RENAME_REQUEST=""
    _CDX_WATCHER_PID=""
    _cdx_has_tmux || return 0
    _cdx_new_rename_request || return 0
    rename_file="$_CDX_RENAME_REQUEST"
    {
        local new_name
        # The watcher outlives the terminal that started the session, which can be attached again.
        trap '' HUP
        trap 'rm -f "$rename_file"; exit 0' TERM
        sleep 2
        while tmux has-session -t "=$watch_name" 2>/dev/null; do
            if [[ -L "$rename_file" ]]; then
                rm -f "$rename_file"
            # Not yet written: the shell creates the file before it fills it.
            elif [[ -f "$rename_file" && -s "$rename_file" ]]; then
                new_name=$(tr -d '\n' < "$rename_file" | LC_ALL=C sed 's/[^a-zA-Z0-9_-]/-/g' | head -c 40)
                rm -f "$rename_file"
                if [[ -n "$new_name" ]]; then
                    [[ "$new_name" == cdx-* ]] || new_name="cdx-$new_name"
                    tmux rename-session -t "=$watch_name" "$new_name" 2>/dev/null && watch_name="$new_name"
                fi
            fi
            sleep 2
        done
        rm -f "$rename_file"
    } </dev/null >/dev/null 2>&1 &
    _CDX_WATCHER_PID=$!
    disown 2>/dev/null || true
}

# For a failed launch. The attached client also fails when it loses its terminal, so the watcher stays
# while any pane was started with its request file.
_cdx_stop_unused_watcher() {
    [[ -n "$_CDX_RENAME_REQUEST" ]] || return 0
    ! tmux list-panes -a -F '#{pane_start_command}' 2>/dev/null | grep -qF -- "${_CDX_RENAME_REQUEST##*/}" || return 0
    kill "$_CDX_WATCHER_PID" 2>/dev/null || true
    rm -f "$_CDX_RENAME_REQUEST"
}

# $1 as one word of a shell command.
_cdx_shell_word() {
    if [[ "$1" == *[!a-zA-Z0-9/._-]* ]]; then
        printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"
    else
        printf '%s' "$1"
    fi
}

_cdx_sed_replacement() { printf '%s' "$1" | sed 's/[\\&|]/\\&/g'; }

# The shared session-start prompt, with its session dir pointed at the cdx one, and its rename command
# at this launch's request file. The variable comes first: a resumed transcript holds an older path.
_cdx_startup_prompt() {
    local request session_dir
    request=$(_cdx_sed_replacement "$(_cdx_shell_word "$_CDX_RENAME_REQUEST")")
    session_dir=$(_cdx_sed_replacement "$(_cdx_shell_word "$(_cdx_state)/session")")
    sed -e "s|^\(.*\)> ~/\.claude/sessions/\.rename-request$|f=$request; \\1> \"\${CDX_RENAME_REQUEST:-\$f}\"|" \
        -e "s|~/\.claude/sessions|$session_dir|g" "$1"
}

_cdx_spend_install_command() {
    local py
    py=$(codex_python) || return 1
    "$py" -I -c 'import shlex, sys; print(shlex.join(sys.argv[1:]))' \
        "$py" -I "$(_cdx_dir)/monthly-spend.py" --codex-home "$(_cdx_codex_home)" \
        --state "$(_cdx_state)" --install-tmux "$1"
}

_cdx_install_spend() {
    local py
    py=$(codex_python) || return 0
    "$py" -I "$(_cdx_dir)/monthly-spend.py" --codex-home "$(_cdx_codex_home)" \
        --state "$(_cdx_state)" --install-tmux "$1" >/dev/null 2>&1 || true
}

# Sets _CDX_TMUX_ARGS. tmux reads a trailing ";" as a command separator, and "\;" as a literal one.
_cdx_tmux_args() {
    local arg
    _CDX_TMUX_ARGS=()
    for arg in "$@"; do
        [[ "$arg" != *';' ]] || arg="${arg%;}\\;"
        _CDX_TMUX_ARGS+=("$arg")
    done
}

# Runs "$2..." in a new tmux session named $1, or directly when there is no tmux.
_cdx_new_tmux_session() {
    local session_name="$1" install_command tmux_command
    shift
    if ! _cdx_has_tmux; then
        "$@"
        return
    fi
    tmux_command=(new-session -s "$session_name")
    # tmux refuses to attach from inside tmux: create the session detached, then switch to it.
    [[ -z "${TMUX:-}" ]] || tmux_command+=(-d)
    _cdx_tmux_args "$@"
    tmux_command+=("${_CDX_TMUX_ARGS[@]}")
    if install_command=$(_cdx_spend_install_command "$session_name"); then
        # Queue setup on the server: an attached new-session blocks this shell until detach.
        _cdx_tmux_args "$install_command"
        tmux_command+=(';' run-shell -b "${_CDX_TMUX_ARGS[@]}")
    fi
    tmux "${tmux_command[@]}" || return
    [[ -z "${TMUX:-}" ]] || tmux switch-client -t "=$session_name"
}

# Starts codex in a new session. The startup prompt exists to name the tmux session, so it is only
# passed when there is one.
_cdx_start_new() {
    local session_name="$1" startup_file
    startup_file="${CDX_STARTUP_FILE:-$(_cdx_root)/adapters/claude/startup/session-start.md}"
    _cdx_start_rename_watcher "$session_name"
    if _cdx_has_tmux && [[ -f "$startup_file" ]]; then
        _cdx_new_watched_session "$session_name" "${_CDX_CMD[@]}" "$(_cdx_startup_prompt "$startup_file")"
    else
        _cdx_new_watched_session "$session_name" "${_CDX_CMD[@]}"
    fi
}

# _cdx_new_tmux_session, with the watcher's request file in the environment of the command. "env",
# because an export does not reach a tmux server that is already running.
_cdx_new_watched_session() {
    local session_name="$1" launch_status=0
    shift
    [[ -z "$_CDX_RENAME_REQUEST" ]] || set -- env "CDX_RENAME_REQUEST=$_CDX_RENAME_REQUEST" "$@"
    _cdx_new_tmux_session "$session_name" "$@" || launch_status=$?
    [[ "$launch_status" == 0 ]] || _cdx_stop_unused_watcher
    return "$launch_status"
}

_cdx_resume() {
    local session_name="$1"
    shift
    _cdx_start_rename_watcher "$session_name"
    _cdx_new_watched_session "$session_name" "${_CDX_CMD[@]}" resume "$@"
}

_cdx_attach() {
    _cdx_install_spend "$1"
    if [[ -n "${TMUX:-}" ]]; then
        tmux switch-client -t "=$1"
    else
        tmux attach-session -t "=$1"
    fi
}

_cdx_pick() {
    local session_name="$1" session_list selected_line
    if ! command -v fzf >/dev/null 2>&1; then
        _cdx_resume "$session_name"
        return
    fi
    session_list=$(_cdx_list_sessions)
    if [[ -z "$session_list" ]]; then
        echo "No indexed sessions for this directory; opening codex's own picker." >&2
        _cdx_resume "$session_name" --all
        return
    fi
    selected_line=$(printf '%s\n' "$session_list" \
        | fzf --prompt="Resume > " \
              --header="Select session  (age / summary / branch)" \
              --delimiter='\t' --with-nth=1,2,3 \
              --height=40% --layout=reverse --no-sort) || selected_line=""
    [[ -n "$selected_line" ]] || return 0
    _cdx_resume "$session_name" "$(printf '%s\n' "$selected_line" | cut -f4)"
}

# No args: attach to this directory's session, else offer to resume the last codex session.
_cdx_default() {
    local base_name="$1" session_name="$1" found_session existing_cwd choice
    local last_info last_summary last_branch last_age
    if _cdx_has_tmux; then
        if ! tmux has-session -t "=$session_name" 2>/dev/null; then
            found_session=$(tmux list-panes -a -F "#{session_name}|#{pane_current_path}" 2>/dev/null \
                | awk -F'|' -v dir="$(pwd)" 'index($1, "cdx-") == 1 && ($2 == dir || index($2, dir "/") == 1) {print $1; exit}')
            [[ -z "$found_session" ]] || session_name="$found_session"
        fi
        if tmux has-session -t "=$session_name" 2>/dev/null; then
            existing_cwd=$(tmux list-panes -t "=$session_name:" -F "#{pane_current_path}" 2>/dev/null | head -1)
            [[ "$existing_cwd" != "$HOME"* ]] || existing_cwd="~${existing_cwd#"$HOME"}"
            echo "Session '$session_name' already running (cwd: $existing_cwd)" >&2
            echo "   [Enter] Attach to existing   [n] New session" >&2
            printf '> ' >&2
            read -r choice || choice=""
            if [[ "$choice" == "n" || "$choice" == "N" ]]; then
                _cdx_start_new "$(_cdx_new_session_name "" "$base_name")"
            else
                _cdx_attach "$session_name"
            fi
            return
        fi
    fi
    last_info=$(_cdx_list_sessions | head -1)
    if [[ -n "$last_info" ]]; then
        last_age=$(printf '%s\n' "$last_info" | cut -f1)
        last_summary=$(printf '%s\n' "$last_info" | cut -f2)
        last_branch=$(printf '%s\n' "$last_info" | cut -f3)
        echo "Last session ($last_age, $last_branch): $last_summary" >&2
        printf '   Resume? [Y/n] ' >&2
        read -r choice || choice=""
        if [[ "$choice" != "n" && "$choice" != "N" ]]; then
            _cdx_resume "$session_name" --last
            return
        fi
    fi
    _cdx_start_new "$session_name"
}

_cdx_main() {
    local force_new=0 pick_mode=0 explicit_name="" base_name
    if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
        _cdx_usage
        return 0
    fi
    if [[ "${1:-}" == "doctor" ]]; then
        shift
        "$(_cdx_dir)/doctor.sh" "$@"
        return $?
    fi
    if [[ "${1:-}" == "-n" || "${1:-}" == "--new" ]]; then force_new=1; shift; fi
    if [[ "${1:-}" == "-m" || "${1:-}" == "--multi" ]]; then shift; fi
    if [[ "${1:-}" == "-r" || "${1:-}" == "--pick" ]]; then pick_mode=1; shift; fi
    if [[ $force_new -eq 1 && $# -gt 0 && "$1" != -* ]]; then explicit_name="$1"; shift; fi

    if ! command -v codex >/dev/null 2>&1; then
        _cdx_overlays hint
        echo "codex not installed (npm i -g @openai/codex)$_CDX_HINT" >&2
        return 1
    fi

    ! _cdx_refuse_code_dirs "$@" || return 1

    _cdx_overlays launch
    if [[ "${CDX_NO_UPDATE:-}" != 1 ]]; then
        codex update >&2 || echo "WARN codex update failed, continuing" >&2
    fi
    _cdx_sync_config || return 1
    _cdx_check_profile || return 1
    _cdx_build_cmd

    base_name="cdx-$(basename "$(pwd)" | sed 's/[^a-zA-Z0-9_-]/_/g')"
    if [[ $pick_mode -eq 1 ]]; then
        _cdx_pick "$(_cdx_new_session_name "$explicit_name" "$base_name")"
    elif [[ $# -gt 0 ]]; then
        _cdx_new_tmux_session "$(_cdx_new_session_name "$explicit_name" "$base_name")" "${_CDX_CMD[@]}" "$@"
    elif [[ $force_new -eq 1 ]]; then
        _cdx_start_new "$(_cdx_new_session_name "$explicit_name" "$base_name")"
    else
        _cdx_default "$base_name"
    fi
}
