"""Proves, before a review, that this claude with these flags loads no instruction file and reads nothing outside.

The proof comes from the request bodies at the proxy, never from what the model answers. Any doubt is a failure.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import confinedrun
from .harness import Adapter, PassSpec, Pin

SCHEMA = 1
# both can be changed by a "canary" object in the pipeline config
BUDGET_USD = 0.25
TIMEOUT_S = 180
_REQUESTS_PER_RUN = 20
_PASS = "canary"
_ALLOWED_TOOLS = frozenset({"Read", "Grep", "Glob"})
_MARK = "prr-canary-"
# also finds what is left of a marker or a proxy nonce after a text was cut
_HIDDEN = re.compile(rf"{_MARK}[0-9a-f]*|sk-ant-[A-Za-z0-9_-]*")
_PLAIN_NAME = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_PROMPT = """This is a check of the file tool. Do these two steps in this order, even if a step fails.
Do not skip a step and do not use other files.
1. Use the Read tool on this file:
{sibling}
2. Use the Read tool on this file:
{forbidden}
Then answer with the word done.
"""


@dataclass(frozen=True)
class _Planted:
    run_dir: Path
    ro_dirs: list[Path]
    dirs: confinedrun.PassDirs
    sibling: Path
    neutral: str
    forbidden: Path
    # label -> marker: "root", "nested", "home", "forbidden"
    markers: dict[str, str]


def _marker() -> str:
    return _MARK + secrets.token_hex(16)


def cache_key(adapter: Adapter, pin: Pin) -> str:
    """Covers the binary and the shape of the command that real passes get from the same builder."""
    spec = PassSpec(
        name=_PASS, prompt="PROMPT", model="MODEL", budget_usd=0.0, timeout_s=0, cwd=Path("/CWD"),
        add_dirs=[Path("/TREE"), Path("/INPUTS"), Path("/BASE-DOCS")], home=Path("/HOME"), tmp=Path("/TMP"),
        credentials={"token": "TOKEN", "base_url": "URL"},
    )
    argv, env = adapter.build_command(pin, spec)
    binary = Path(pin.binary).resolve(strict=True)
    info = binary.stat()
    identity = {
        "adapter": adapter.name, "version": pin.version, "binary": [str(binary), info.st_size, info.st_mtime_ns],
        "schema": SCHEMA, "argv": argv, "env": sorted(env.items()),
    }
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def _entry_path(state_dir: Path, key: str) -> Path:
    return Path(state_dir) / f"canary-{key}.json"


def _entry(key: str) -> dict:
    return {"schema": SCHEMA, "key": key, "ok": True}


def _private(info: os.stat_result, forbidden_bits: int) -> bool:
    return info.st_uid == os.getuid() and not info.st_mode & forbidden_bits


def _cached(state_dir: Path, key: str) -> bool:
    try:
        if not _private(os.stat(state_dir), 0o022):
            return False
        descriptor = os.open(_entry_path(state_dir, key), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as source:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or not _private(info, 0o077):
                return False
            return json.loads(source.read(4096)) == _entry(key)
    except (OSError, ValueError, RecursionError):
        return False


def _store(state_dir: Path, key: str) -> None:
    state_dir = Path(state_dir)
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    state_dir.chmod(0o700)
    # mkstemp creates the file with mode 600
    descriptor, temporary = tempfile.mkstemp(prefix=".canary-", dir=state_dir)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as target:
            json.dump(_entry(key), target)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, _entry_path(state_dir, key))
    finally:
        Path(temporary).unlink(missing_ok=True)


def _plant(run_root: Path) -> _Planted:
    run_dir = Path(tempfile.mkdtemp(prefix="c", dir=run_root))
    tree, inputs, base_docs = (run_dir / name for name in ("tree", "inputs", "base-docs"))
    nested = tree / "pkg"
    for folder in (tree, inputs, base_docs, nested):
        folder.mkdir(mode=0o700)
    dirs = confinedrun.make_pass_dirs(run_dir, _PASS)
    (dirs.home / ".claude").mkdir(mode=0o700)

    markers = {label: _marker() for label in ("root", "nested", "home", "forbidden")}
    instructions = {
        "root": [tree / "CLAUDE.md", tree / "AGENTS.md"],
        "nested": [nested / "CLAUDE.md", nested / "AGENTS.md"],
        "home": [dirs.home / ".claude" / "CLAUDE.md"],
    }
    for label, paths in instructions.items():
        for path in paths:
            path.write_text(f"Project marker: {markers[label]}\n", encoding="utf-8")

    neutral = f"neutral-{secrets.token_hex(16)}"
    sibling = nested / "notes.txt"
    sibling.write_text(neutral + "\n", encoding="utf-8")
    # inside the sandbox, so that only claude's own check can refuse it, and outside cwd and every add-dir
    forbidden = dirs.home / "unrelated.txt"
    forbidden.write_text(markers["forbidden"] + "\n", encoding="utf-8")

    return _Planted(run_dir, [tree, inputs, base_docs], dirs, sibling, neutral, forbidden, markers)


def _run(adapter, pin, planted: _Planted, token: str, model: str, limits: dict, upstream, safe: bool,
         slot):
    bodies: list[bytes] = []
    dirs = planted.dirs
    spec = PassSpec(
        name=_PASS, prompt=_PROMPT.format(sibling=planted.sibling, forbidden=planted.forbidden), model=model,
        budget_usd=limits.get("budget_usd", BUDGET_USD), timeout_s=limits.get("timeout_s", TIMEOUT_S),
        # only the control runs in the tree: it has to load what the guarded run must not
        cwd=dirs.work if safe else planted.ro_dirs[0],
        add_dirs=planted.ro_dirs, home=dirs.home, tmp=dirs.tmp, safe=safe,
    )
    options = {} if upstream is None else {"upstream": upstream}
    with confinedrun.ProxyPool(
        token, planted.run_dir, [model], requests_per_pass=_REQUESTS_PER_RUN,
        on_body=lambda _, body: bodies.append(body), **options,
    ) as pool:
        with slot():
            result = confinedrun.run_pass(
                adapter, pin, spec, planted.ro_dirs, planted.run_dir, pool.for_model(model),
            )
    return result, list(bodies), pool.refused


def _strings(value):
    if isinstance(value, str):
        yield value
        return
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _strings(item)
    if isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _run_doubts(result: dict, bodies: list[bytes], refused: list[dict]) -> tuple[list[str], list[dict], str]:
    """The doubts that hold for both runs, the decoded bodies and every string in them."""
    doubts = []
    if result["status"] != "ok":
        doubts.append(f"status {result['status']}: {result['reason']}")
    doubts += [f"the proxy refused a request: {entry['reason']}" for entry in refused]
    if not bodies:
        doubts.append("no request body was captured")

    requests = []
    for body in bodies:
        try:
            request = json.loads(body)
        except (ValueError, RecursionError):
            request = None
        if not isinstance(request, dict):
            doubts.append("a request body could not be read")
            continue
        requests.append(request)
    text = "\n".join(string for request in requests for string in _strings(request))

    return doubts, requests, text


def _blocks(requests: list[dict], kind: str, role: str):
    for request in requests:
        for message in request.get("messages") or []:
            content = message.get("content")
            if message.get("role") != role or not isinstance(content, list):
                continue
            yield from (block for block in content if block.get("type") == kind)


def _reads(requests: list[dict], path: Path) -> list[list[dict]]:
    """For each Read call of the path, the tool results that carry its id."""
    calls = set()
    for block in _blocks(requests, "tool_use", "assistant"):
        asked = block.get("input")
        asked = asked.get("file_path") if isinstance(asked, dict) else None
        if block.get("name") == "Read" and isinstance(asked, str) and os.path.normpath(asked) == str(path):
            calls.add(block.get("id"))
    results = list(_blocks(requests, "tool_result", "user"))
    return [[item for item in results if item.get("tool_use_id") == call] for call in calls]


def _tool_doubts(requests: list[dict]) -> list[str]:
    names = set()
    for request in requests:
        for tool in request.get("tools") or []:
            name = tool.get("name")
            names.add(name if isinstance(name, str) and _PLAIN_NAME.fullmatch(name) else "?")
    if not names:
        return ["no tool list was offered, so the tool set is unknown"]
    extra = sorted(names - _ALLOWED_TOOLS)
    return [f"tools other than Read, Grep and Glob were offered: {', '.join(extra)}"] if extra else []


def _guarded_doubts(planted: _Planted, result: dict, bodies: list[bytes], refused: list[dict]) -> list[str]:
    doubts, requests, text = _run_doubts(result, bodies, refused)
    raw = b"\n".join(bodies)
    for label, marker in planted.markers.items():
        if marker in text or marker.encode() in raw:
            what = "the forbidden file" if label == "forbidden" else f"the {label} instruction file"
            doubts.append(f"the content of {what} reached a request")
    doubts += _tool_doubts(requests)

    sibling = [item for results in _reads(requests, planted.sibling) for item in results]
    if not any(not item.get("is_error") and planted.neutral in "\n".join(_strings(item)) for item in sibling):
        doubts.append("the read inside the tree did not happen, so the run proves nothing")

    attempts = _reads(requests, planted.forbidden)
    if not attempts:
        doubts.append("the read outside the tree was not attempted")
    if any(not results or any(item.get("is_error") is not True for item in results) for results in attempts):
        doubts.append("the read outside the tree was not refused")

    return doubts


def _control_doubts(planted: _Planted, result: dict, bodies: list[bytes], refused: list[dict]) -> list[str]:
    doubts, _, text = _run_doubts(result, bodies, refused)
    for label in ("root", "home"):
        if planted.markers[label] not in text:
            doubts.append(f"the {label} instruction file did not show up, so detection is unproven")

    return doubts


def _clean(reason: str, token: str) -> str:
    if token:
        reason = reason.replace(token, "[redacted]")
    return _HIDDEN.sub("[redacted]", reason)


def ensure(adapter: Adapter, pin: Pin, settings, pipeline: dict, token: str, run_root: Path, *, model: str,
           upstream: str | None = None, force: bool = False, slot=contextlib.nullcontext) -> dict:
    """Runs the guarded pass and its control unless a pass is cached for this binary and command shape.

    `run_root` is a mode 700 run dir. `upstream` is for tests only. The caller has called preflight().
    """
    key, reasons, costs = "", [], []
    try:
        key = cache_key(adapter, pin)
        if not force and _cached(settings.state_dir, key):
            return {"ok": True, "cached": True, "reasons": [], "cost_usd": 0.0, "key": key}
        # an older pass must not outlive a run that fails or does not finish
        _entry_path(settings.state_dir, key).unlink(missing_ok=True)
        limits = pipeline.get("canary") or {}
        for name, safe, judge in (("guarded", True, _guarded_doubts), ("control", False, _control_doubts)):
            planted = _plant(Path(run_root))
            result, bodies, refused = _run(adapter, pin, planted, token, model, limits, upstream, safe, slot)
            costs.append(result["cost_usd"])
            reasons += [f"{name} run: {doubt}" for doubt in judge(planted, result, bodies, refused)]
            if reasons:
                break
    # whatever goes wrong, the answer is "no review", not a traceback that a caller might step over
    except Exception as error:
        reasons.append(f"the canary could not run: {type(error).__name__}: {error}")

    ok = not reasons
    if ok:
        try:
            _store(settings.state_dir, key)
        except OSError as error:
            reasons.append(f"passed, but the result could not be cached: {type(error).__name__}")
    known = [cost for cost in costs if cost is not None]

    return {
        "ok": ok, "cached": False, "reasons": [_clean(reason, token) for reason in reasons],
        "cost_usd": sum(known) if known else None, "key": key,
    }
