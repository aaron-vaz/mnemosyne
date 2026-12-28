#!/usr/bin/env bash
# PreToolUse(Bash) gate: in a Gradle repo (gradlew at the root), deny a `git push`
# of build-relevant changes unless scripts/gradle-verify.sh recorded a passing
# build of exactly that content. Repos without gradlew are never denied.
set +e

PAYLOAD="$(cat 2>/dev/null)"
CMD="$(printf '%s' "$PAYLOAD" | jq -r '.tool_input.command // empty' 2>/dev/null)"
[[ "$CMD" == *push* ]] || exit 0
CWD="$(printf '%s' "$PAYLOAD" | jq -r '.cwd // empty' 2>/dev/null)"
CWD="${CWD:-$PWD}"
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE

HERE="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/gradle-verify-key.sh
source "$HERE/lib/gradle-verify-key.sh"
VERIFY="${HERE%/hooks}/scripts/gradle-verify.sh"

# Repos whose refs an earlier part of the command may move, one git dir per line.
MOVED=$'\n'

deny() {
  jq -n --arg reason "Push blocked (Gradle repo): $1" \
    '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny", permissionDecisionReason: $reason}}'
  exit 0
}

verify_command() { printf 'cd %q && %q' "$1" "$VERIFY"; }

gradle_root() {
  local root
  root="$(git -C "$1" rev-parse --show-toplevel 2>/dev/null)" || return 1
  [[ -f "$root/gradlew" ]] && printf '%s' "$root"
}

git_dir() {
  local dir
  dir="$(git -C "$1" rev-parse --git-common-dir 2>/dev/null)" || return 1
  (cd "$1" && cd "$dir" && pwd -P)
}

# Literal NAME=value assignments the command makes, one per line, newest first.
VARS=$'\n'
VAR_RE='\$(\{[A-Za-z_][A-Za-z0-9_]*\}|[A-Za-z_][A-Za-z0-9_]*)'

# A variable with no known value stays as written.
expand() {
  local path="$1" match name value
  while [[ "$path" =~ $VAR_RE ]]; do
    match="${BASH_REMATCH[0]}"
    name="${BASH_REMATCH[1]#\{}"
    name="${name%\}}"
    if [[ "$VARS" == *$'\n'"$name="* ]]; then
      value="${VARS#*$'\n'"$name="}"
      value="${value%%$'\n'*}"
    elif [[ "$name" == HOME ]]; then
      value="$HOME"
    else
      break
    fi
    # The length limit stops a value that doubles itself from filling memory.
    [[ "$value" != *'$'* && ${#value} -le 4096 && ${#path} -le 4096 ]] || break
    # Not ${path/x/y}: bash 5.2 expands an & in y to the match, which loops.
    path="${path%%"$match"*}$value${path#*"$match"}"
  done
  printf '%s' "$path"
}

# Empty output: the path cannot be known before the command runs.
resolve_path() {
  local base="$1" path
  path="$(expand "$2")"
  [[ "$path" == "~" || "$path" == "~/"* ]] && path="$HOME${path#\~}"
  [[ "$path" == *'$'* || "$path" == *'*'* ]] && return
  if [[ "$path" != /* ]]; then
    [[ -n "$base" ]] || return
    path="$base/$path"
  fi
  [[ -d "$path" ]] && printf '%s' "$path"
}

unresolved() {
  local root
  root="$(gradle_root "$1")" || return 0
  deny "$2, so the pushed content cannot be checked. Run the push again as a command of its own, with literal paths and refs (no commit, checkout, variable or \$(...) in it): for docs-only or already verified content that is enough. Only if that push is denied too, run: $(verify_command "$root")"
}

default_ref() {
  local root="$1" remote="$2" ref
  ref="$(git -C "$root" symbolic-ref -q "refs/remotes/$remote/HEAD")"
  for ref in $ref "refs/remotes/$remote/main" "refs/remotes/$remote/master"; do
    git -C "$root" rev-parse -q --verify "$ref" >/dev/null 2>&1 && { printf '%s' "$ref"; return; }
  done
}

check_ref() { # root, source, remote
  local root="$1" src="$2" commit key base merge_base
  [[ "$src" != *'$'* && "$src" != *'*'* ]] || unresolved "$root" "the refspec '$src' is not literal"
  commit="$(git -C "$root" rev-parse -q --verify "$src^{commit}" 2>/dev/null)" \
    || unresolved "$root" "'$src' does not resolve to a commit"
  key="$(gv_key "$root" "$commit" 2>&1)" || unresolved "$root" "'$src' cannot be hashed (${key:0:500})"
  [[ -f "$(gv_state_dir)/keys/$key" ]] && return
  base="$(default_ref "$root" "$3")"
  if [[ -n "$base" ]]; then
    merge_base="$(git -C "$root" merge-base "$commit" "$base" 2>/dev/null)"
    [[ -n "$merge_base" && "$(gv_key "$root" "$merge_base")" == "$key" ]] && return
  fi
  deny "no passing build is recorded for '$src' (${commit:0:12}). Run this on its own, in a checkout of that commit, then push again: $(verify_command "$root")  It records the working tree, so uncommitted and untracked (not ignored) files must be committed, ignored or moved away first."
}

check_push() { # dir, push arguments
  local dir="$1" root remote="" arg opaque="" branch src i
  local refs=()
  shift
  root="$(gradle_root "$dir")" || return 0
  while [[ $# -gt 0 ]]; do
    arg="$1"; shift
    case "$arg" in
      --delete|--dry-run) return 0 ;;
      --all|--branches|--mirror|--tags) opaque="$arg" ;;
      --repo=*) remote="${arg#--repo=}" ;;
      --repo) remote="$(expand "$1")"; shift ;;
      -o|--push-option|--receive-pack|--exec) shift ;;
      --*) ;;
      -o?*) ;;
      -*o) shift ;;
      -*[dn]*) return 0 ;;
      -*) ;;
      *) refs+=("$(expand "$arg")") ;;
    esac
  done
  [[ -z "$opaque" ]] || unresolved "$root" "'$opaque' pushes refs that are not listed"
  # Deleting refs pushes no content, whatever else the command does.
  if [[ ${#refs[@]} -gt 1 ]]; then
    for ((i = 1; i < ${#refs[@]}; i++)); do
      [[ "${refs[$i]}" == :* || "${refs[$i]}" == +:* ]] || break
    done
    [[ $i -lt ${#refs[@]} ]] || return 0
  fi
  case "$MOVED" in
    *$'\n'"$(git_dir "$root")"$'\n'*|*$'\nunknown\n'*)
      unresolved "$root" "an earlier part of this command can move the pushed ref" ;;
  esac

  branch="$(git -C "$root" symbolic-ref -q --short HEAD)"
  [[ ${#refs[@]} -eq 0 ]] || remote="${refs[0]}"
  [[ -n "$remote" ]] || remote="$(git -C "$root" config "branch.$branch.pushRemote" \
    || git -C "$root" config remote.pushDefault || git -C "$root" config "branch.$branch.remote")"

  if [[ ${#refs[@]} -le 1 ]]; then
    if [[ "$(git -C "$root" config push.default)" == matching ]] \
      || git -C "$root" config "remote.${remote:-origin}.push" >/dev/null 2>&1; then
      unresolved "$root" "the git config pushes refs that are not listed"
    fi
  fi
  git -C "$root" remote 2>/dev/null | grep -qxF -- "${remote:-origin}" || remote=origin
  remote="${remote:-origin}"

  if [[ ${#refs[@]} -le 1 ]]; then
    check_ref "$root" HEAD "$remote"
    return
  fi
  for ((i = 1; i < ${#refs[@]}; i++)); do
    src="${refs[$i]#+}"
    if [[ "$src" == tag && $((i + 1)) -lt ${#refs[@]} ]]; then
      i=$((i + 1))
      src="${refs[$i]}"
    fi
    [[ "$src" != :* ]] || continue
    check_ref "$root" "${src%%:*}" "$remote"
  done
}

git_command() { # current dir, git arguments
  local dir="$1" sub opaque="" target arg
  shift
  target="$dir"
  while [[ $# -gt 0 ]]; do
    case "$1" in
      # Not `shift 2`, which shifts nothing when one argument is left.
      -C) target="$(resolve_path "$target" "$2")"; shift; shift ;;
      -c|--namespace|--config-env) shift; shift ;;
      --git-dir|--work-tree) opaque="$1"; shift; shift ;;
      --git-dir=*|--work-tree=*) opaque="${1%%=*}"; shift ;;
      -*) shift ;;
      *) break ;;
    esac
  done
  sub="$1"
  shift
  case "$sub" in
    push)
      if [[ -z "$target" ]]; then
        unresolved "$CWD" "the directory of the push is not known yet"
      elif [[ -n "$opaque" ]]; then
        unresolved "$target" "'$opaque' redirects the push"
      else
        check_push "$target" "$@"
      fi
      ;;
    commit|merge|rebase|cherry-pick|revert|reset|pull|am|checkout|switch|update-ref) moves "$target" ;;
    branch|tag)
      for arg in "$@"; do
        case "$arg" in
          --show-current|--list|-l|-v|-vv|-a|-r) ;;
          *) moves "$target"; break ;;
        esac
      done ;;
  esac
}

moves() {
  MOVED+="$( { [[ -n "$1" ]] && git_dir "$1"; } || echo unknown)"$'\n'
}

# Reads DIR and the directory stack of the caller: a cd carries to later commands.
simple_command() {
  local name before word wrapper
  if [[ "$1" == export ]]; then shift; fi
  for word in "$@"; do
    [[ "$word" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]] || break
  done
  if [[ "$word" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]]; then
    for word in "$@"; do VARS=$'\n'"${word%%=*}=$(expand "${word#*=}")$VARS"; done
    return 0
  fi
  case "$1" in
    for|read|select) # the value is only known when the command runs
      for word in "${@:2}"; do
        [[ "$word" != in ]] || break
        VARS=$'\n'"$word=\$_$VARS"
      done
      [[ "$1" != for ]] || VARS=$'\n'"$2=\$_$VARS" ;;
  esac
  while [[ $# -gt 0 ]]; do
    case "$1" in
      [A-Za-z_]*=*|then|do|else|elif|if|while|until|'!'|'{'|command|exec|nohup|time) shift ;;
      env|sudo|nice|timeout)
        wrapper="$1"
        shift
        while [[ "$1" == -* || "$1" =~ ^[0-9.]+[smhd]?$ ]]; do
          # Options whose value is the next word.
          case "$wrapper:$1" in
            env:-C|env:--chdir)
              before="$DIR"
              DIR="$(resolve_path "$DIR" "$2")"
              shift; shift
              simple_command env "$@"
              DIR="$before"
              return ;;
            env:-u|env:--unset|nice:-n|nice:--adjustment) shift ;;
            sudo:-[ugCDhprtU]|sudo:--user|sudo:--group) shift ;;
            timeout:-[sk]|timeout:--signal|timeout:--kill-after) shift ;;
          esac
          shift
        done ;;
      *) break ;;
    esac
  done
  [[ $# -gt 0 ]] || return 0
  name="${1##*/}"
  shift
  case "$name" in
    cd|pushd)
      while [[ "$1" == -? ]]; do shift; done
      if [[ "$1" == - ]]; then DIR=""; else DIR="$(resolve_path "$DIR" "${1:-$HOME}")"; fi ;;
    git) git_command "$DIR" "$@" ;;
    eval) run_command "$*" ;;
    bash|sh|zsh)
      while [[ "$1" == -* ]]; do
        if [[ "$1" == -*c* && "$1" != --* ]]; then
          before="$DIR"
          run_command "$2"
          DIR="$before"
          return
        fi
        shift
      done ;;
  esac
}

run_command() {
  local words=() stack=() depth=0 line
  while IFS= read -r line <&3; do
    case "$line" in
      '(') stack[$depth]="$DIR"; depth=$((depth + 1)) ;;
      ')') depth=$((depth - 1)); DIR="${stack[$depth]}" ;;
      *) IFS=$'\037' read -r -a words <<< "$line"; simple_command "${words[@]}" ;;
    esac
  done 3< <(printf '%s' "$1" | LC_ALL=C awk -f "$HERE/lib/shell-words.awk")
}

DIR="$CWD"
run_command "$CMD"
exit 0
