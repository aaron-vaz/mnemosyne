"""Shared helpers for the Codex generators."""
import importlib.util
import json
import math
import os
import re
import sys
import tempfile
import tomllib
from datetime import date, datetime, time
from pathlib import Path


class CodexError(Exception):
    pass


def overlays(home):
    """Overlay paths in name order, not resolved."""
    base = Path(home) / ".config" / "mnemosyne" / "overlays"
    if not base.is_dir():
        return []
    found = []
    for path in sorted(base.iterdir()):
        if path.name.startswith("."):
            continue
        # A missing target is an overlay that is unavailable, not one that was removed.
        if path.is_symlink() and not path.exists():
            raise CodexError(f"overlay {path} points at {os.readlink(path)}, which is missing")
        if path.is_dir():
            found.append(path)
    return found


def _lines(path):
    """(line number, text) of every line that is not blank or a comment."""
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").split("\n"), 1):
        line = line.strip()
        if line and not line.startswith("#"):
            yield number, line


def excludes(home, harnesses=("claude", "codex")):
    entries = set()
    for overlay in overlays(home):
        for harness in harnesses:
            path = overlay / "adapters" / harness / "exclude"
            if path.is_file():
                entries.update(line.split("#", 1)[0].strip() for _, line in _lines(path))
    return entries


def is_excluded(home, entry):
    return entry in excludes(home)


def _gen_config(root):
    path = Path(root) / "adapters" / "claude" / "gen-config.py"
    spec = importlib.util.spec_from_file_location("gen_config", path)
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def _read_json_object(path):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise CodexError(f"{path}: not readable JSON ({error})") from None
    if not isinstance(value, dict):
        raise CodexError(f"{path}: not a JSON object")
    return value


def merged_settings(root, home):
    merge = _gen_config(root).merge
    merged = _read_json_object(Path(root) / "adapters" / "claude" / "settings.json")
    for overlay in overlays(home):
        path = overlay / "adapters" / "claude" / "settings.json"
        if path.is_file():
            merged = merge(merged, _read_json_object(path))
    return merged


def read_rows(path, ncols):
    rows = []
    for number, line in _lines(path):
        row = [cell.strip() for cell in line.split("|")]
        if len(row) != ncols:
            raise CodexError(f"{path}:{number}: expected {ncols} columns, got {len(row)}")
        rows.append(row)
    return rows


def models(root, home):
    repo = Path(root) / "adapters" / "codex" / "models.map"
    if not repo.is_file():
        raise CodexError(f"{repo}: missing")
    paths = [repo] + [o / "adapters" / "codex" / "models.map" for o in overlays(home)]
    result = {}
    for path in paths:
        if not path.is_file():
            continue
        for number, line in _lines(path):
            match = re.fullmatch(r"([A-Za-z0-9_.-]+)=([^\s:=]+):([a-z]+)", line)
            if not match:
                raise CodexError(f"{path}:{number}: expected key=model:effort")
            result[match[1]] = (match[2], match[3])
    return result


def _unquote(value):
    value = value.strip()
    if len(value) < 2 or value[0] != value[-1] or value[0] not in "\"'":
        return value
    inner = value[1:-1]
    if value[0] == '"':
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    return inner.replace("''", "'")


def _value(rest, block):
    """One frontmatter value from the text after the colon and the indented lines below it."""
    if re.fullmatch(r"[>|][+-]?\d*", rest):
        separator = " " if rest.startswith(">") else "\n"
        return separator.join(b for b in block if b or separator == "\n").strip()
    filled = [b for b in block if b]
    if not rest and filled and filled[0].startswith("-"):
        return [_unquote(b[1:]) for b in filled if b.startswith("-")]
    if rest.startswith("[") and rest.endswith("]"):
        return [_unquote(item) for item in rest[1:-1].split(",") if item.strip()]
    if rest.startswith(("\"", "'")):
        return _unquote(rest)
    return " ".join([rest, *filled]).strip()


def split_frontmatter(text):
    """(metadata, body), or (None, text) when there is no terminated frontmatter."""
    lines = text.split("\n")
    if lines[0].strip() != "---":
        return None, text
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return None, text
    meta, i = {}, 1
    while i < end:
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)$", lines[i])
        i += 1
        if not match:
            continue
        block = []
        while i < end and (not lines[i].strip() or lines[i].startswith((" ", "\t", "- "))):
            block.append(lines[i].strip())
            i += 1
        meta[match[1]] = _value(match[2].strip(), block)
    return meta, "\n".join(lines[end + 1:])


def write_text(path, text, mode=0o644):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(prefix=".tmp.", dir=path.parent)
    with os.fdopen(handle, "w", encoding="utf-8", newline="") as out:
        out.write(text)
    os.chmod(temp, mode)
    os.replace(temp, path)


def _literal(value):
    if isinstance(value, str):
        # TOML forbids a raw DEL, which JSON leaves unescaped.
        return json.dumps(value, ensure_ascii=False).replace(chr(127), chr(92) + "u007f")
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, list):
        return "[" + ", ".join(_literal(item) for item in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{_literal(k)} = {_literal(v)}" for k, v in value.items()) + " }"
    raise CodexError(f"unsupported TOML value type: {type(value).__name__}")


def _equivalent(left, right):
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_equivalent(v, right[k]) for k, v in left.items())
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(map(_equivalent, left, right))
    if isinstance(left, float) and isinstance(right, float) and math.isnan(left) and math.isnan(right):
        return True
    return type(left) is type(right) and left == right


def toml_dumps(config):
    lines = []

    def table(values, path):
        if path:
            lines.extend(["", "[" + ".".join(_literal(k) for k in path) + "]"])
        for key, value in values.items():
            if not isinstance(value, dict):
                lines.append(f"{_literal(key)} = {_literal(value)}")
        for key, value in values.items():
            if isinstance(value, dict):
                table(value, [*path, key])

    table(config, [])
    result = "\n".join(lines).lstrip("\n") + "\n"
    if not _equivalent(config, tomllib.loads(result)):
        raise CodexError("TOML round-trip validation failed")
    return result
