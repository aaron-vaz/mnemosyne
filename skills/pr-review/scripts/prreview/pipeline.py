"""pipeline.json, prescan.json and the lenses: loaded and checked before anything is paid for."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .harness import Refused

DEFAULT_KEEP_RUNS = 10
# pass and lens names become folder and file names
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_ROW_KEYS = frozenset(("lenses", "model", "budget_usd", "timeout_s"))


@dataclass(frozen=True)
class Pipeline:
    config: dict
    # pass name -> the texts of its lenses
    lenses: dict[str, list[str]]
    prescan_rules: list

    @property
    def keep_runs(self) -> int:
        return self.config.get("limits", {}).get("keep_runs", DEFAULT_KEEP_RUNS)


@dataclass(frozen=True)
class PassOptions:
    model: str
    budget_usd: float
    timeout_s: float


def options(config: dict, name: str, settings, model: str | None) -> PassOptions:
    """--model, then the pass row, then the user's settings, then the pipeline default."""
    row = config["passes"][name]
    return PassOptions(
        model or row.get("model") or settings.model or config["default_model"],
        row.get("budget_usd") or settings.budget_usd or config["budget_usd"],
        row.get("timeout_s") or settings.timeout_s or config["timeout_s"],
    )


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Refused(f"cannot read {path}: {error}") from error


def _positive(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def _is_name(value) -> bool:
    return isinstance(value, str) and bool(_NAME.fullmatch(value))


def _check_row(name: str, row) -> None:
    if not _is_name(name):
        raise Refused(f"pipeline: not a pass name: {name!r}")
    if not isinstance(row, dict) or set(row) - _ROW_KEYS:
        raise Refused(f"pipeline: pass {name}: a row has only {', '.join(sorted(_ROW_KEYS))}")
    lenses = row.get("lenses")
    if not isinstance(lenses, list) or not lenses or not all(map(_is_name, lenses)):
        raise Refused(f"pipeline: pass {name}: lenses must be a list of lens names")
    if "model" in row and (not isinstance(row["model"], str) or not row["model"]):
        raise Refused(f"pipeline: pass {name}: model must be a model name")
    for key in ("budget_usd", "timeout_s"):
        if key in row and not _positive(row[key]):
            raise Refused(f"pipeline: pass {name}: {key} must be a positive number")


def _check(config) -> None:
    if not isinstance(config, dict):
        raise Refused("pipeline: not a JSON object")
    passes = config.get("passes")
    if not isinstance(passes, dict) or "main" not in passes:
        raise Refused('pipeline: "passes" must have a "main" row')
    for name, row in passes.items():
        _check_row(name, row)
    if not isinstance(config.get("default_model"), str) or not config["default_model"]:
        raise Refused("pipeline: default_model must be a model name")
    for key in ("budget_usd", "timeout_s", "max_findings"):
        if not _positive(config.get(key)):
            raise Refused(f"pipeline: {key} must be a positive number")
    if type(config["max_findings"]) is not int:
        raise Refused("pipeline: max_findings must be a whole number")
    if type(config.get("min_confidence")) not in (int, float):
        raise Refused("pipeline: min_confidence must be a number")
    if type(config.get("max_parallel")) is not int or config["max_parallel"] < 1:
        raise Refused("pipeline: max_parallel must be a positive integer")
    limits = config.get("limits", {})
    if not isinstance(limits, dict) or not all(type(value) is int and value > 0 for value in limits.values()):
        raise Refused("pipeline: limits must be positive whole numbers")


def load(skill_dir: Path) -> Pipeline:
    skill_dir = Path(skill_dir)
    config = _read(skill_dir / "pipeline.json")
    _check(config)

    lenses = {}
    for name, row in config["passes"].items():
        texts = []
        for lens in row["lenses"]:
            try:
                texts.append((skill_dir / "lenses" / f"{lens}.md").read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                raise Refused(f"pipeline: pass {name}: unknown lens {lens}") from error
        lenses[name] = texts

    rules = _read(skill_dir / "prescan.json")
    try:
        for rule in rules:
            re.compile(rule["regex"])
            rule["rule"], rule["message"]
    except (re.error, KeyError, TypeError) as error:
        raise Refused(f"prescan.json: bad rule: {error}") from error

    return Pipeline(config, lenses, rules)
