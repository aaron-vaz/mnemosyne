"""A local stand-in for the Messages API. No model, no network."""

from __future__ import annotations

import hmac
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPLY = "FAKE-REPLY"


class FakeUpstream:
    """`barrier` holds each reply until that many requests are in flight. `echo_auth` puts the received
    Authorization header into the reply, which stands for any way the real token could come back. `hold_s` delays
    each reply, and `peak` is the most requests that were in flight at once."""

    def __init__(self, token: str):
        self.token = token
        self.records: list[dict] = []
        self.barrier: threading.Barrier | None = None
        self.echo_auth = False
        self.hold_s = 0.0
        self.in_flight = 0
        self.peak = 0
        self.counting = threading.Lock()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._server.daemon_threads = True
        self._server.upstream = self
        self.port = self._server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"

    def __enter__(self) -> FakeUpstream:
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args) -> None:
        pass

    def do_POST(self) -> None:
        upstream = self.server.upstream
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        authorization = self.headers.get("Authorization", "")
        upstream.records.append({
            "auth_ok": hmac.compare_digest(authorization.encode(), f"Bearer {upstream.token}".encode()),
            "model": request.get("model"),
            "path": self.path,
        })
        with upstream.counting:
            upstream.in_flight += 1
            upstream.peak = max(upstream.peak, upstream.in_flight)
        if upstream.barrier:
            upstream.barrier.wait(timeout=30)
        time.sleep(upstream.hold_s)
        with upstream.counting:
            upstream.in_flight -= 1
        text = authorization if upstream.echo_auth else REPLY
        body = json.dumps({"type": "message", "content": [{"type": "text", "text": text}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
