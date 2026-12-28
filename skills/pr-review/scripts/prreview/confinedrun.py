"""One review pass under bubblewrap, with the token kept in a proxy on the host."""

from __future__ import annotations

import dataclasses
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from . import evalkit
from .evalkit import linux_sandbox, procs, safefs
from .harness import Adapter, PassSpec, Pin, Refused

REQUESTS_PER_PASS = 100
# sun_path holds 108 bytes, the NUL included
MAX_SOCKET_PATH = 107
_PASS_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")


def preflight() -> None:
    if sys.platform != "linux":
        raise Refused("no sandbox, no run: only Linux is supported")
    reason = linux_sandbox.unusable_reason()
    if reason:
        raise Refused(f"no sandbox, no run: {reason}")


@dataclass(frozen=True)
class PassDirs:
    home: Path
    work: Path
    tmp: Path


def pass_dirs(run_dir: Path, name: str) -> PassDirs:
    if not _PASS_NAME.fullmatch(name):
        raise ValueError(f"not a pass name: {name!r}")
    base = Path(run_dir) / "passes" / name
    return PassDirs(base / "home", base / "work", base / "tmp")


def make_pass_dirs(run_dir: Path, name: str) -> PassDirs:
    """Refuses a name that was used already: no pass starts in another pass's files."""
    dirs = pass_dirs(run_dir, name)
    safefs.make_dirs(Path(run_dir), "passes")
    safefs.make_new_dir(Path(run_dir), f"passes/{name}")
    for leaf in ("home", "work", "tmp"):
        safefs.make_dirs(Path(run_dir), f"passes/{name}/{leaf}")
    return dirs


def _capturing_handler(model: str, on_body):
    class Capturing(evalkit.proxy._Handler):
        def _forward(self, target: str, body: bytes) -> None:
            on_body(model, body)
            super()._forward(target, body)

    return Capturing


class ProxyPool:
    """One proxy per distinct model on a unix socket in run_dir/s. `models` holds one entry for each pass.

    `on_body(model, body)` sees each body that is forwarded, from the server's threads.
    `upstream` is for tests: it never comes from the environment or a config file.
    """

    def __init__(self, token: str, run_dir: Path, models: list[str], *, upstream: str = evalkit.proxy.UPSTREAM,
                 requests_per_pass: int = REQUESTS_PER_PASS, on_body=None):
        self._token = token
        self._run_dir = Path(run_dir)
        self._models = list(models)
        self._upstream = upstream
        self._requests_per_pass = requests_per_pass
        self._on_body = on_body
        self._proxies: dict = {}

    def __enter__(self) -> ProxyPool:
        folder = self._run_dir / "s"
        folder.mkdir(mode=0o700, exist_ok=True)
        try:
            # all of them before any pass thread: binding the socket changes the process-wide umask
            for index, model in enumerate(dict.fromkeys(self._models)):
                self._proxies[model] = self._start(model, folder / f"{index}.sock")
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def _start(self, model: str, path: Path):
        if len(os.fsencode(path)) > MAX_SOCKET_PATH:
            raise Refused(f'the socket path is too long, set a shorter "runs_root": {path}')
        server = evalkit.proxy.Proxy(
            self._token, model=model, upstream=self._upstream,
            max_requests=self._models.count(model) * self._requests_per_pass,
            unix_path=str(path), advertise_port=linux_sandbox.SANDBOX_PROXY_PORT,
        ).start()
        if self._on_body:
            server._server.RequestHandlerClass = _capturing_handler(model, self._on_body)
        return server

    def close(self) -> None:
        for server in self._proxies.values():
            server.close()

    def for_model(self, model: str):
        return self._proxies[model]

    @property
    def refused(self) -> list[dict]:
        return [
            {"model": model, "status": status, "reason": reason}
            for model, server in self._proxies.items()
            for status, reason in server.refused
        ]


def _redact(text: str, hidden: tuple[str, ...]) -> str:
    for secret in hidden:
        text = text.replace(secret, "[redacted]")
    return text


def _failed(reason: str) -> dict:
    return {
        "status": "failed", "reason": reason, "text": "", "cost_usd": None, "duration_s": 0.0,
        "stderr_tail": "", "denials": [],
    }


def run_pass(adapter: Adapter, pin: Pin, spec: PassSpec, ro_dirs: list[Path], run_dir: Path, proxy) -> dict:
    """Safe to call from several threads: the confinement is a ContextVar, entered in the calling thread.

    The pass folders must exist (make_pass_dirs). Only they are writable, whatever spec.cwd is.
    """
    dirs = pass_dirs(run_dir, spec.name)
    if (spec.home, spec.tmp) != (dirs.home, dirs.tmp):
        raise ValueError(f"the home and tmp of pass {spec.name} are not its own folders")
    spec = dataclasses.replace(spec, credentials={"token": proxy.nonce, "base_url": proxy.url})
    # redaction happens before the adapter cuts any text, so that no part of a secret is left at a cut
    hidden = (proxy._token, proxy.nonce)

    mounts = [linux_sandbox.Mount(Path(path), False) for path in ro_dirs]
    mounts += [linux_sandbox.Mount(path, True) for path in (dirs.home, dirs.work, dirs.tmp)]
    started_at = time.monotonic()
    try:
        argv, env = adapter.build_command(pin, spec)
        socket = linux_sandbox.Mount(Path(proxy.socket_path), True, "socket")
        with linux_sandbox.confine(mounts, Path(run_dir), adapter.tool_paths(pin), socket, proxy.port) as confinement:
            with procs.confined(confinement):
                code, out, err, timed_out = procs.execute(
                    [*confinement.prefix, *argv], env, spec.cwd, spec.timeout_s,
                )
        result = adapter.parse_result(code, _redact(out, hidden), _redact(err, hidden), timed_out)
    # ValueError covers linux_sandbox.UnsafeMount and a NUL in an argument
    except (procs.NotStarted, OSError, ValueError) as error:
        result = _failed(_redact(f"{type(error).__name__}: {error}", hidden))
    result["duration_s"] = round(time.monotonic() - started_at, 3)
    return result
