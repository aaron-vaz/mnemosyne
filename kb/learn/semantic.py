"""Client for the local semantic backend (kb/kb_semantic.py similar), used to detect related entries.

The backend runs in its own venv python as a subprocess, so fastembed and numpy never load into this process. The
queries go in on stdin, never on the command line. Everything it prints is untrusted until validated here. Any
failure (not installed, exit 3, timeout, too much output, bad JSON) gives None and the caller falls back to word
overlap.
"""
from __future__ import annotations

import json
import math
import os
import signal
import subprocess
import threading

import review

MAX_OUTPUT_BYTES = 1024 * 1024
DEFAULT_TIMEOUT = 120
MAX_QUERIES = 50
MAX_QUERY_CHARS = 120
MAX_ENTRIES = 5000
MAX_NEIGHBOURS = 50
STORES = ("public", "private")
METHOD = "embedding"


def semantic_python(environ):
    explicit = environ.get("KB_SEMANTIC_PYTHON")
    if explicit:
        return explicit
    home = environ.get("KB_SEMANTIC_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share", "agent-kb")
    return os.path.join(home, "venv", "bin", "python")


def _reject_constant(name):
    raise ValueError("non-finite number " + name)


def _run(argv, stdin_bytes, env, timeout):
    """Stdout bytes of a clean exit, else None. Output past MAX_OUTPUT_BYTES kills the child."""
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                env=env, start_new_session=True)
    except OSError:
        return None
    chunks, size, overflow = [], [0], threading.Event()

    def kill():
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()

    def write():
        try:
            proc.stdin.write(stdin_bytes)
            proc.stdin.close()
        except OSError:
            pass

    def read():
        while True:
            chunk = proc.stdout.read(65536)
            if not chunk:
                return
            size[0] += len(chunk)
            if size[0] > MAX_OUTPUT_BYTES:
                overflow.set()
                kill()
                return
            chunks.append(chunk)

    threads = [threading.Thread(target=write, daemon=True), threading.Thread(target=read, daemon=True)]
    for thread in threads:
        thread.start()
    try:
        code = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill()
        proc.wait()
        code = None
    for thread in threads:
        thread.join(5)
    proc.stdout.close()
    if code != 0 or overflow.is_set():
        return None
    return b"".join(chunks)


def _cosine(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or not -1.0 <= value <= 1.0:
        return None
    return float(value)


def _match(item):
    if not isinstance(item, dict) or set(item) != {"slug", "store", "cosine"}:
        return None
    slug, store, cosine = item["slug"], item["store"], _cosine(item["cosine"])
    if not isinstance(slug, str) or not review.SLUG_RE.fullmatch(slug) or store not in STORES or cosine is None:
        return None
    return (slug, store, cosine)


def _matches(items):
    if not isinstance(items, list) or len(items) > MAX_NEIGHBOURS:
        return None
    found = [_match(item) for item in items]
    return None if None in found else found


def parse(text, queries):
    """The validated result dict for the backend's JSON, or None."""
    try:
        data = json.loads(text, parse_constant=_reject_constant)
    except ValueError:
        return None
    if not isinstance(data, dict) or set(data) != {"method", "model", "entries", "queries"}:
        return None
    if data["method"] != METHOD or not isinstance(data["model"], str):
        return None
    entries, answers = data["entries"], data["queries"]
    if not isinstance(entries, list) or len(entries) > MAX_ENTRIES or not isinstance(answers, list):
        return None
    if len(answers) > len(queries):
        return None
    pairs, neighbours = {}, {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"slug", "store", "neighbours"}:
            return None
        slug, store = entry["slug"], entry["store"]
        if not isinstance(slug, str) or not review.SLUG_RE.fullmatch(slug) or store not in STORES:
            return None
        found = _matches(entry["neighbours"])
        if found is None or (slug, store) in neighbours:
            return None
        neighbours[(slug, store)] = found
        for other_slug, other_store, cosine in found:
            first, second = sorted([(slug, store), (other_slug, other_store)])
            key = first + second
            pairs[key] = max(cosine, pairs.get(key, -1.0))
    matched = {}
    for answer in answers:
        if not isinstance(answer, dict) or set(answer) != {"query", "matches"}:
            return None
        query = answer["query"]
        found = _matches(answer["matches"])
        if query not in queries or found is None or query in matched:
            return None
        matched[query] = found
    return {"method": METHOD, "pairs": pairs, "neighbours": neighbours, "queries": matched}


def similarity(kb_root, private_dir, queries=(), environ=None, timeout=DEFAULT_TIMEOUT):
    """{"method", "pairs", "neighbours", "queries"} from the local embedding index, or None on any failure."""
    environ = os.environ if environ is None else environ
    queries = list(queries)
    if (len(queries) > MAX_QUERIES
            or not all(isinstance(q, str) and q.strip() and len(q) <= MAX_QUERY_CHARS for q in queries)):
        return None
    python = semantic_python(environ)
    script = os.path.join(kb_root, "kb_semantic.py")
    if not (os.path.isfile(python) and os.access(python, os.X_OK) and os.path.isfile(script)):
        return None
    argv = [python, script, "similar", "--kb-root", kb_root, "--private-dir", private_dir, "--json"]
    payload = json.dumps({"queries": queries}).encode("utf-8")
    raw = _run(argv, payload, dict(environ), timeout)
    if raw is None:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return parse(text, set(queries))
