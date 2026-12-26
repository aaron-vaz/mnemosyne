# Sourced by bash and zsh scripts. codex_python prints a Python that has tomllib (3.11+), or returns 1.
# shellcheck shell=bash

codex_python_ok () {
  "$1" -I -c 'import tomllib' >/dev/null 2>&1
}

codex_python () {
  local candidate found version
  for candidate in "${CDX_PYTHON:-}" python3.14 python3.13 python3.12 python3.11 python3; do
    [[ -n "$candidate" ]] || continue
    found=$(command -v "$candidate" 2>/dev/null) || continue
    # A pyenv shim can be on PATH and still fail to run.
    codex_python_ok "$found" || continue
    printf '%s\n' "$found"
    return 0
  done
  [[ -d "$HOME/.pyenv/versions" ]] || return 1
  while IFS= read -r version; do
    found="$HOME/.pyenv/versions/$version/bin/python"
    codex_python_ok "$found" || continue
    printf '%s\n' "$found"
    return 0
  done < <(find "$HOME/.pyenv/versions/" -mindepth 1 -maxdepth 1 -name '3.1[1-9]*' 2>/dev/null |
    sed 's!.*/!!' | sort -t. -k1,1nr -k2,2nr -k3,3nr)
  return 1
}
