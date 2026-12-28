# Shared by scripts/gradle-verify.sh and hooks/gradle-push-gate.sh.
# A key is the tree id of some content without *.md and graphify-out/, which
# change after a build and do not affect it.

gv_state_dir() {
  printf '%s/mnemosyne/gradle-verify' "${XDG_STATE_HOME:-$HOME/.local/state}"
}

# gv_key <root> [<commit>]: key of <commit>, or of the working tree with untracked
# files. On any error prints no key, passes git's message to stderr and fails.
# The real index is never written.
gv_key() {
  local root="$1" commit="${2:-}" dir index key="" status=1
  dir="$(mktemp -d)" || return 1
  if [[ -n "$commit" ]]; then
    GIT_INDEX_FILE="$dir/index" git -C "$root" read-tree "$commit" 2>"$dir/err" && status=0
  else
    index="$(git -C "$root" rev-parse --git-path index)"
    [[ "$index" == /* ]] || index="$root/$index"
    # -p keeps the mtime that git's racy-file check compares against.
    { [[ ! -f "$index" ]] || cp -p "$index" "$dir/index"; } \
      && GIT_INDEX_FILE="$dir/index" git -C "$root" add -A >/dev/null 2>"$dir/err" && status=0
  fi
  if [[ "$status" == 0 ]]; then
    GIT_INDEX_FILE="$dir/index" git -C "$root" rm -r -f --cached -q --ignore-unmatch -- \
      '*.md' ':(glob)**/graphify-out/**' >/dev/null 2>"$dir/err" \
      && key="$(GIT_INDEX_FILE="$dir/index" git -C "$root" write-tree 2>"$dir/err")"
  fi
  [[ -n "$key" ]] || cat "$dir/err" >&2 2>/dev/null
  rm -rf "$dir"
  [[ -n "$key" ]] || return 1
  printf '%s' "$key"
}
