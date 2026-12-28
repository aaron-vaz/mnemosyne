"""One lock for each repository, one start and one end event for each run, and the run folders."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import sys
import threading
import time
from pathlib import Path

from .harness import Refused

SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
RUN_ID = re.compile(r"r-\d{8}T\d{6}-[0-9a-f]{8}")
_RUN_LOCK = ".lock"
_SLOT_POLL_S = 0.2
OUTPUTS = ("findings.json", "report.md")


def has_report(folder: Path) -> bool:
    return any((folder / name).exists() for name in OUTPUTS)


def repo_key(top: Path) -> str:
    return hashlib.sha256(os.fsencode(os.path.realpath(top))).hexdigest()[:16]


def new_run_id() -> str:
    return time.strftime("r-%Y%m%dT%H%M%S-", time.gmtime()) + secrets.token_hex(4)


def _private_dir(path: Path) -> Path:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def _open_lock(path: Path) -> int:
    return os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)


def lock_repo(state_dir: Path, key: str) -> int:
    """The descriptor holds the lock, so it dies with the process."""
    try:
        descriptor = _open_lock(_private_dir(_private_dir(state_dir) / "locks") / f"{key}.lock")
    except OSError as error:
        raise Refused(f"cannot use the state folder {state_dir}: {error.strerror}") from error
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(descriptor)
        raise Refused("another pr-review run of this repository is active: wait for it to end") from None
    return descriptor


def _try_lock(descriptor: int) -> bool:
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


class Slots:
    """At most `limit` passes run at once over all runs that share the state folder.

    The kernel frees a slot when its process dies. `on_wait` is called once, at the first wait.
    """

    def __init__(self, state_dir: Path, limit: int, on_wait):
        self._state_dir = state_dir
        self._limit = limit
        self._on_wait = on_wait
        self._reporting = threading.Lock()
        self._reported = False

    @contextlib.contextmanager
    def hold(self):
        descriptor = self._acquire()
        try:
            yield
        finally:
            os.close(descriptor)

    def _waiting(self) -> None:
        with self._reporting:
            if not self._reported:
                self._reported = True
                self._on_wait()

    def _acquire(self) -> int:
        folder = _private_dir(_private_dir(self._state_dir) / "locks")
        # only the holder of the queue lock polls, so a newcomer does not overtake those that wait
        queue = _open_lock(folder / "slots.queue")
        try:
            if not _try_lock(queue):
                self._waiting()
                fcntl.flock(queue, fcntl.LOCK_EX)
            while True:
                for number in range(self._limit):
                    descriptor = _open_lock(folder / f"slot-{number}.lock")
                    if _try_lock(descriptor):
                        return descriptor
                    os.close(descriptor)
                self._waiting()
                time.sleep(_SLOT_POLL_S)
        finally:
            os.close(queue)


def _append(path: Path, event: dict) -> None:
    data = (json.dumps(event) + "\n").encode()
    descriptor = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        size = os.fstat(descriptor).st_size
        # a killed writer can leave half a line, which must not swallow this one
        if size and os.pread(descriptor, 1, size - 1) != b"\n":
            data = b"\n" + data
        os.write(descriptor, data)
    finally:
        os.close(descriptor)


def read_events(path: Path) -> list[dict]:
    try:
        lines = path.read_bytes().split(b"\n")
    except FileNotFoundError:
        return []
    events = []
    for line in lines:
        with contextlib.suppress(ValueError):
            event = json.loads(line)
            if isinstance(event, dict):
                events.append(event)
    return events


def _event(kind: str, run_id: str, repo: str, **extra) -> dict:
    return {"event": kind, "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "run_id": run_id,
            "repo": repo, **extra}


def close_lost(state_dir: Path, key: str) -> None:
    """Only under the repo lock: a start without an end is then a run that was killed."""
    path = state_dir / "events.jsonl"
    open_runs: dict[str, bool] = {}
    for event in read_events(path):
        if event.get("repo") == key and isinstance(event.get("run_id"), str):
            open_runs[event["run_id"]] = event.get("event") == "start"
    for run_id, unfinished in open_runs.items():
        if unfinished:
            _append(path, _event("end", run_id, key, state="lost", reason="lost", cost_usd=None, duration_s=None))


class Record:
    def __init__(self, state_dir: Path, key: str, run_id: str):
        self.path = state_dir / "events.jsonl"
        self.key = key
        self.run_id = run_id
        # "canary" and the pass names; None until the cost is known
        self.costs: dict[str, float | None] = {}
        self._started_at = None
        self._ended = False

    def start(self) -> None:
        blocked = signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
        try:
            _append(self.path, _event("start", self.run_id, self.key))
            self._started_at = time.monotonic()
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, blocked)

    def end(self, state: str, reason: str) -> None:
        """Writes one end event, and nothing when there is no start or the end is written."""
        if self._started_at is None or self._ended:
            return
        # ignored, not locked: a handler that interrupts this either writes the event itself or cannot run
        with contextlib.suppress(ValueError):
            for number in SIGNALS:
                signal.signal(number, signal.SIG_IGN)
        if self._ended:
            return
        # one copy: the pass threads can still write
        costs = list(self.costs.values())
        known = [cost for cost in costs if cost is not None]
        event = _event(
            "end", self.run_id, self.key, state=state, reason=reason, cost_usd=round(sum(known), 4),
            cost_complete=len(known) == len(costs),
            duration_s=round(time.monotonic() - self._started_at, 3),
        )
        # the result of a paid run must reach the user without its event; the next run closes the open start
        try:
            _append(self.path, event)
        except OSError as error:
            print(f"pr-review: the end event was not written: {error.strerror}", file=sys.stderr, flush=True)
        self._ended = True


@contextlib.contextmanager
def on_signals(handle):
    """handle(number) must not return to the interrupted code. An ignored signal stays ignored (nohup)."""
    previous = {number: signal.getsignal(number) for number in SIGNALS}
    try:
        for number, handler in previous.items():
            if handler != signal.SIG_IGN:
                signal.signal(number, lambda received, _frame: handle(received))
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler if handler is not None else signal.SIG_DFL)


@contextlib.contextmanager
def _locked(path: Path):
    descriptor = _open_lock(path)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


@contextlib.contextmanager
def _unused(folder: Path):
    """True when no run holds the folder. The lock stays taken until the block ends."""
    try:
        descriptor = os.open(folder / _RUN_LOCK, os.O_RDWR | os.O_NOFOLLOW)
    # killed before the lock file: make_run_dir creates both under the runs lock, so no run is here
    except FileNotFoundError:
        yield True
        return
    except OSError:
        yield False
        return
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
        else:
            yield True
    finally:
        os.close(descriptor)


def make_run_dir(runs_root: Path, run_id: str, keep: int) -> tuple[Path, int]:
    """Creates and locks the run folder. Of the folders no run holds, removes those without a report and those
    with a report beyond the newest `keep`."""
    try:
        _private_dir(runs_root)
        # one lock for both: no pruner sees a folder that is not locked yet
        with _locked(runs_root / _RUN_LOCK):
            run_dir = runs_root / run_id
            run_dir.mkdir(mode=0o700)
            descriptor = _open_lock(run_dir / _RUN_LOCK)
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            older = sorted(
                (entry for entry in runs_root.iterdir()
                 if entry != run_dir and RUN_ID.fullmatch(entry.name) and not entry.is_symlink() and entry.is_dir()),
                key=lambda entry: entry.name, reverse=True,
            )
            reported = [folder for folder in older if has_report(folder)]
            for folder in older:
                if folder in reported[:keep]:
                    continue
                with _unused(folder) as unused:
                    # a run can write its report and unlock after the snapshot
                    if unused and (folder in reported or not has_report(folder)):
                        shutil.rmtree(folder, ignore_errors=True)
    except OSError as error:
        raise Refused(f"cannot use the runs folder {runs_root}: {error.strerror}") from error
    return run_dir, descriptor
