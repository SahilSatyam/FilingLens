"""Filing refresh API: find a company's latest 10-Ks on EDGAR and queue them for ingest.

POST /v1/filings/refresh looks up the newest 10-K filings for the chosen ticker, registers
each one in `filings` (status `pending`) and sends `ingest_filing` to the Celery worker,
which downloads, splits Items, chunks, embeds and indexes it. A filing that is already
indexed with the current chunker is skipped unless `force` is set. Poll
GET /v1/filings/{accession} for progress.

New filings are searchable by the query route as soon as they are embedded. They are not in
the golden set or the Tier A fixture, so they do not change eval or CI results.
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from typing import Annotated, Literal

import redis
from celery import Celery
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from filinglens.companies import COMPANIES, Company, Ticker
from filinglens.config import get_settings
from filinglens.corpus import CorpusFiling
from filinglens.db import connect
from filinglens.ingest.edgar import EdgarClient, FilingMeta, PermanentEdgarError, Throttle
from filinglens.ingest.pipeline import ensure_filing, filing_row, is_done
from filinglens.logging import get_logger

log = get_logger(__name__)
router = APIRouter(prefix="/v1", tags=["filings"])


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: Ticker
    count: Annotated[int, Field(ge=1, le=5, description="How many of the newest 10-Ks.")] = 1
    force: bool = Field(False, description="Re-ingest even if already indexed.")


class RefreshedFiling(BaseModel):
    accession: str
    fiscal_year: int
    period_end: date
    action: Literal["queued", "already_indexed"]


class RefreshResponse(BaseModel):
    ticker: str
    company: str
    filings: list[RefreshedFiling]


class FilingStatus(BaseModel):
    accession: str
    ticker: str
    company: str
    fiscal_year: int
    period_end: date
    status: str
    status_reason: str | None
    chunks: int
    embedded: int


# ---- seams (tests replace these) -------------------------------------------------------
def edgar_client() -> EdgarClient:
    s = get_settings()
    return EdgarClient(
        s.sec_user_agent, s.raw_dir, Throttle(s.edgar_rps, redis.Redis.from_url(s.redis_url))
    )


def find_latest(cik: str, count: int) -> list[FilingMeta]:
    return edgar_client().latest_filings(cik, "10-K", count)


@lru_cache(maxsize=1)
def _celery() -> Celery:
    return Celery("filinglens", broker=get_settings().redis_url)


def enqueue_ingest(accession: str, force: bool) -> None:
    _celery().send_task("ingest_filing", args=[accession, force])


# ---- routes ------------------------------------------------------------------------------
@router.get("/companies", response_model=list[Company])
def companies() -> list[Company]:
    return list(COMPANIES.values())


@router.post("/filings/refresh", response_model=RefreshResponse, status_code=202)
def refresh(body: RefreshRequest) -> RefreshResponse:
    co = COMPANIES[body.ticker.value]
    try:
        metas = find_latest(co.cik, body.count)
    except PermanentEdgarError as e:
        raise HTTPException(502, f"EDGAR lookup failed: {e}") from e
    if not metas:
        raise HTTPException(404, f"no 10-K found on EDGAR for {co.ticker}")
    raw_dir = get_settings().raw_dir
    out: list[RefreshedFiling] = []
    with connect(vector=False) as conn:
        for m in metas:
            cf = CorpusFiling(ticker=co.ticker, company=co.company, cik=co.cik,
                              accession=m.accession)  # fmt: skip
            ensure_filing(conn, cf, m.period_end, str(raw_dir / f"{m.accession}.html.gz"))
            done = is_done(filing_row(conn, m.accession))
            action: Literal["queued", "already_indexed"] = (
                "already_indexed" if done and not body.force else "queued"
            )
            if action == "queued":
                enqueue_ingest(m.accession, body.force)
            out.append(RefreshedFiling(accession=m.accession, fiscal_year=m.period_end.year,
                                       period_end=m.period_end, action=action))  # fmt: skip
    queued = [f.accession for f in out if f.action == "queued"]
    log.info("filings refresh", extra={"ticker": co.ticker, "queued": queued})
    return RefreshResponse(ticker=co.ticker, company=co.company, filings=out)


_STATUS_SQL = """
SELECT f.accession, f.ticker, f.company, f.fiscal_year, f.period_end, f.status, f.status_reason,
       (SELECT count(*) FROM chunks c WHERE c.filing_id = f.filing_id),
       (SELECT count(*) FROM chunks c JOIN embeddings e USING (chunk_id)
         WHERE c.filing_id = f.filing_id)
FROM filings f
"""
_KEYS = ("accession", "ticker", "company", "fiscal_year", "period_end", "status",
         "status_reason", "chunks", "embedded")  # fmt: skip


@router.get("/filings", response_model=list[FilingStatus])
def list_filings(ticker: Annotated[Ticker | None, Query()] = None) -> list[FilingStatus]:
    with connect(vector=False) as conn:
        if ticker is None:
            rows = conn.execute(_STATUS_SQL + " ORDER BY f.ticker, f.fiscal_year DESC").fetchall()
        else:
            rows = conn.execute(
                _STATUS_SQL + " WHERE f.ticker = %s ORDER BY f.fiscal_year DESC", [ticker.value]
            ).fetchall()
    return [FilingStatus(**dict(zip(_KEYS, r, strict=True))) for r in rows]


@router.get("/filings/{accession}", response_model=FilingStatus)
def filing_status(accession: str) -> FilingStatus:
    with connect(vector=False) as conn:
        r = conn.execute(_STATUS_SQL + " WHERE f.accession = %s", [accession]).fetchone()
    if r is None:
        raise HTTPException(404, "unknown accession")
    return FilingStatus(**dict(zip(_KEYS, r, strict=True)))
