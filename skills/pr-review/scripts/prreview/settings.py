"""Where the binary, the token and the run folders are: environment, then the config file, then defaults."""

from __future__ import annotations

import json
import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path

from .harness import Refused

CONFIG_DIR = ".config/pr-review"
_CONFIG = CONFIG_DIR + "/config.json"
_KEYS = ("claude_bin", "token_file", "state_dir", "runs_root", "model", "budget_usd", "timeout_s", "max_parallel")
_DEFAULT_BINARY = Path("/usr/lib/claude-code/claude")
_TOKEN_SETTING = 'PR_REVIEW_TOKEN_FILE (or "token_file" in ~/.config/pr-review/config.json)'
_MAX_TOKEN_BYTES = 4096


@dataclass(frozen=True)
class Settings:
    binary: Path | None
    token_file: Path
    state_dir: Path
    runs_root: Path
    model: str | None = None
    budget_usd: float | None = None
    timeout_s: float | None = None
    max_parallel: int | None = None


def _read_config(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise Refused(f"cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise Refused(f"{path} is not a JSON object")
    unknown = sorted(set(data) - set(_KEYS))
    if unknown:
        raise Refused(f"{path}: unknown setting: {', '.join(unknown)}")
    return data


def _path(value, key: str, home: Path) -> Path:
    if not isinstance(value, str) or not value:
        raise Refused(f'"{key}" must be a path')
    path = home / value[2:] if value.startswith("~/") else Path(value)
    if not path.is_absolute():
        raise Refused(f'"{key}" must be an absolute path: {value}')
    return path


def _positive(value, key: str):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        raise Refused(f'"{key}" must be a positive number')
    return value


def _positive_int(value, key: str):
    if value is None:
        return None
    if type(value) is not int or value < 1:
        raise Refused(f'"{key}" must be a positive integer')
    return value


def _default_binary() -> Path | None:
    if _DEFAULT_BINARY.exists():
        return _DEFAULT_BINARY
    found = shutil.which("claude")
    return Path(found).absolute() if found else None


def load(env, home: Path) -> Settings:
    home = Path(home)
    config = _read_config(home / _CONFIG)

    def chosen(variable: str | None, key: str, default: Path | None) -> Path | None:
        value = env.get(variable) if variable else None
        value = value or config.get(key)
        return default if value is None else _path(value, key, home)

    runs_root = chosen(None, "runs_root", home / ".cache" / "pr-review" / "runs")
    # the sandbox refuses a link in any part of a mount source, so only the real path is used
    runs_root = Path(os.path.realpath(runs_root))
    if runs_root.is_relative_to(os.path.realpath("/tmp")):
        # claude loads no CLAUDE.md under its own /tmp folders, which would fake the canary
        raise Refused(f'the runs root {runs_root} is under /tmp: set "runs_root" elsewhere')

    model = config.get("model")
    if model is not None and (not isinstance(model, str) or not model):
        raise Refused('"model" must be a model name')

    return Settings(
        binary=chosen("PR_REVIEW_CLAUDE_BIN", "claude_bin", _default_binary()),
        token_file=chosen("PR_REVIEW_TOKEN_FILE", "token_file", home / ".config" / "agent-evals" / "claude-token"),
        state_dir=chosen(None, "state_dir", home / ".local" / "state" / "pr-review"),
        runs_root=runs_root,
        model=model,
        budget_usd=_positive(config.get("budget_usd"), "budget_usd"),
        timeout_s=_positive(config.get("timeout_s"), "timeout_s"),
        max_parallel=_positive_int(config.get("max_parallel"), "max_parallel"),
    )


def load_token(settings: Settings) -> str:
    """No message quotes the content of the file."""
    path = settings.token_file
    try:
        # nonblocking: a FIFO would otherwise wait for a writer
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as source:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode):
                raise Refused(f"the token file {path} is not a regular file: set {_TOKEN_SETTING}")
            if info.st_mode & 0o077:
                raise Refused(f"the token file {path} is open to group or others: run chmod 600 on it")
            raw = source.read(_MAX_TOKEN_BYTES + 1)
    except OSError as error:
        raise Refused(f"cannot read the token file {path} ({error.strerror}): set {_TOKEN_SETTING}") from error

    token = raw.strip()
    if not token or len(raw) > _MAX_TOKEN_BYTES or any(not 0x21 <= byte <= 0x7E for byte in token):
        raise Refused(f"the token file {path} must hold one printable token: set {_TOKEN_SETTING}")
    return token.decode("ascii")
