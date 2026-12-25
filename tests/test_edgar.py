"""EDGAR client against a local HTTP stub (no SEC traffic)."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from filinglens.ingest.edgar import (
    EdgarClient,
    PermanentEdgarError,
    Throttle,
    TransientEdgarError,
)

ACC = "0000000001-25-000001"
SUBMISSIONS = {
    "filings": {
        "recent": {
            "accessionNumber": [ACC],
            "primaryDocument": ["acme-20251231.htm"],
            "reportDate": ["2025-12-31"],
            "form": ["10-K"],
        },
        "files": [],
    }
}


class Handler(BaseHTTPRequestHandler):
    seen: list[dict[str, str]] = []
    fail_next = 0

    def do_GET(self) -> None:  # noqa: N802
        type(self).seen.append(dict(self.headers) | {"path": self.path})
        if type(self).fail_next > 0:
            type(self).fail_next -= 1
            self.send_response(503)
            self.end_headers()
            return
        if self.path.startswith("/submissions/"):
            body = json.dumps(SUBMISSIONS).encode()
        elif self.path.endswith("acme-20251231.htm"):
            body = b"<html><body>hello</body></html>"
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture()
def server() -> Iterator[str]:
    Handler.seen, Handler.fail_next = [], 0
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def make(server: str, tmp_path: Path, rps: float = 100) -> EdgarClient:
    return EdgarClient("Test test@example.com", tmp_path, Throttle(rps), server, server)


def test_headers_cache_and_no_second_download(server: str, tmp_path: Path) -> None:
    c = make(server, tmp_path)
    meta = c.get_meta("0000000001", ACC)
    assert meta.primary_document == "acme-20251231.htm" and meta.period_end.year == 2025
    assert "hello" in c.get_html(meta)
    n = len(Handler.seen)
    assert all(h["User-Agent"] == "Test test@example.com" for h in Handler.seen)
    assert all("gzip" in h["Accept-Encoding"] for h in Handler.seen)
    # second call: served from disk, SEC (the stub) not called again
    assert "hello" in make(server, tmp_path).get_html(make(server, tmp_path).get_meta("1", ACC))
    assert len(Handler.seen) == n


def test_transient_then_ok_and_permanent(server: str, tmp_path: Path) -> None:
    c = make(server, tmp_path)
    Handler.fail_next = 1
    with pytest.raises(TransientEdgarError):
        c._get(f"{server}/submissions/CIK0000000001.json")
    assert c.get_with_backoff(f"{server}/submissions/CIK0000000001.json")
    with pytest.raises(PermanentEdgarError):
        c._get(f"{server}/nope")


def test_user_agent_required(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        EdgarClient("  ", tmp_path, Throttle(5))


def test_throttle_limits_requests_per_second() -> None:
    t = Throttle(5)
    start = time.time()
    for _ in range(11):
        t.wait()
    # 11 calls at 5/s need to span at least 2 wall-clock second boundaries
    assert time.time() - start >= 1.0
