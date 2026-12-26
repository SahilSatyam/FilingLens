"""Filing refresh API and EDGAR latest-10-K lookup, with no SEC, Postgres or Redis traffic."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import filinglens.filings_api as fa
from filinglens.companies import COMPANIES, Ticker
from filinglens.ingest.edgar import EdgarClient, FilingMeta, PermanentEdgarError, Throttle

RECENT = {
    "accessionNumber": ["A-26-3", "A-26-2", "A-25-1", "A-24-1", "A-26-9"],
    "primaryDocument": ["k26.htm", "q.htm", "k25.htm", "k24a.htm", "8k.htm"],
    "reportDate": ["2026-09-27", "2026-06-28", "2025-09-28", "2024-09-28", ""],
    "form": ["10-K", "10-Q", "10-K", "10-K/A", "8-K"],
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        body = json.dumps({"filings": {"recent": RECENT, "files": []}}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture()
def server() -> Iterator[str]:
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_latest_filings_newest_first_only_exact_form(server: str, tmp_path: Path) -> None:
    c = EdgarClient("Test test@example.com", tmp_path, Throttle(100), server, server)
    got = c.latest_filings("0000000001", "10-K", 5)
    assert [m.accession for m in got] == ["A-26-3", "A-25-1"]  # no 10-Q, 10-K/A or 8-K
    assert got[0].period_end == date(2026, 9, 27) and got[0].primary_document == "k26.htm"
    assert [m.accession for m in c.latest_filings("0000000001", "10-K", 1)] == ["A-26-3"]


def test_ticker_dropdown_matches_companies() -> None:
    assert {t.value for t in Ticker} == set(COMPANIES)
    assert all(len(c.cik) == 10 and c.cik.isdigit() for c in COMPANIES.values())


# ---- API with fake DB and queue ---------------------------------------------------------
class FakeConn:
    def __enter__(self) -> FakeConn:
        return self

    def __exit__(self, *a: object) -> None:
        pass


@pytest.fixture()
def api(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    box: dict[str, Any] = {"rows": {}, "queued": [], "done": set(), "metas": []}

    def ensure(conn: Any, cf: Any, period_end: date, raw_path: str) -> int:
        box["rows"].setdefault(cf.accession, {"ticker": cf.ticker, "cik": cf.cik,
                                              "raw_path": raw_path})  # fmt: skip
        return 1

    monkeypatch.setattr(fa, "connect", lambda **kw: FakeConn())
    monkeypatch.setattr(fa, "ensure_filing", ensure)
    monkeypatch.setattr(fa, "filing_row", lambda conn, acc: {"acc": acc})
    monkeypatch.setattr(fa, "is_done", lambda row: row["acc"] in box["done"])
    monkeypatch.setattr(fa, "find_latest", lambda cik, n: box["metas"][:n])
    monkeypatch.setattr(fa, "enqueue_ingest", lambda acc, force: box["queued"].append((acc, force)))
    monkeypatch.setenv("FILINGLENS_LOAD_MODELS", "0")
    from filinglens.api import app

    box["client"] = TestClient(app)
    return box


def meta(acc: str, year: int) -> FilingMeta:
    return FilingMeta(accession=acc, cik="0000789019", primary_document="x.htm",
                      period_end=date(year, 6, 30), form="10-K")  # fmt: skip


def test_refresh_queues_new_and_skips_indexed(api: dict[str, Any]) -> None:
    api["metas"] = [meta("M-26", 2026), meta("M-25", 2025)]
    api["done"] = {"M-25"}
    r = api["client"].post("/v1/filings/refresh", json={"ticker": "MSFT", "count": 2})
    assert r.status_code == 202
    body = r.json()
    assert body["company"] == "Microsoft Corporation"
    assert [(f["accession"], f["action"]) for f in body["filings"]] == [
        ("M-26", "queued"), ("M-25", "already_indexed")]  # fmt: skip
    assert api["queued"] == [("M-26", False)]
    assert api["rows"]["M-26"]["ticker"] == "MSFT" and api["rows"]["M-26"]["cik"] == "0000789019"


def test_refresh_force_requeues_indexed(api: dict[str, Any]) -> None:
    api["metas"], api["done"] = [meta("M-25", 2025)], {"M-25"}
    r = api["client"].post("/v1/filings/refresh", json={"ticker": "MSFT", "force": True})
    assert r.json()["filings"][0]["action"] == "queued" and api["queued"] == [("M-25", True)]


def test_refresh_validation_and_errors(
    api: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    c = api["client"]
    assert c.post("/v1/filings/refresh", json={"ticker": "ZZZZ"}).status_code == 422
    assert c.post("/v1/filings/refresh", json={"ticker": "MSFT", "count": 9}).status_code == 422
    assert c.post("/v1/filings/refresh", json={"ticker": "MSFT"}).status_code == 404  # none found

    def boom(cik: str, n: int) -> list[FilingMeta]:
        raise PermanentEdgarError("HTTP 404")

    monkeypatch.setattr(fa, "find_latest", boom)
    assert c.post("/v1/filings/refresh", json={"ticker": "MSFT"}).status_code == 502
    assert api["queued"] == []


def test_companies_route(api: dict[str, Any]) -> None:
    got = api["client"].get("/v1/companies").json()
    assert {c["ticker"] for c in got} == set(COMPANIES)


def test_tasks_resolve_registered_filing(monkeypatch: pytest.MonkeyPatch) -> None:
    import filinglens.tasks as tasks

    class Cur:
        def fetchone(self) -> tuple[str, str, str] | None:
            return ("MSFT", "Microsoft Corporation", "0000789019")

    class C(FakeConn):
        def execute(self, *a: object) -> Cur:
            return Cur()

    monkeypatch.setattr(tasks, "connect", lambda **kw: C())
    cf = tasks.resolve_filing("M-26")
    assert (cf.ticker, cf.cik, cf.accession) == ("MSFT", "0000789019", "M-26")
    assert tasks.resolve_filing("0000320193-26-000026").ticker == "AAPL"  # corpus wins
