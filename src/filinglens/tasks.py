"""Celery app and the five ingestion tasks (design section 3).

Celery only moves work. State lives in `filings.status`. Every task is safe to run twice.
"""

from __future__ import annotations

from typing import Any

import httpx
import psycopg
import redis
from celery import Celery, chain, signals

from filinglens.config import CHUNKER_VERSION, get_settings
from filinglens.corpus import CorpusFiling, by_accession
from filinglens.db import connect, set_status
from filinglens.embedding import get_embedder
from filinglens.ingest.edgar import EdgarClient, Throttle, TransientEdgarError
from filinglens.ingest.pipeline import (
    EARLY,
    ParseFailure,
    build_indexes_if_ready,
    embed_filing,
    ensure_filing,
    filing_row,
    is_done,
    parse_and_chunk,
)
from filinglens.logging import configure_logging, get_logger

settings = get_settings()
log = get_logger(__name__)

app = Celery("filinglens", broker=settings.redis_url)
app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_transport_options={"visibility_timeout": 7200},  # 2 h, longer than any task
    task_ignore_result=True,
    worker_hijack_root_logger=False,
    broker_connection_retry_on_startup=True,
)

TRANSIENT = (
    TransientEdgarError,
    httpx.TransportError,
    psycopg.OperationalError,
    redis.exceptions.ConnectionError,
)
RETRY: dict[str, Any] = {
    "autoretry_for": TRANSIENT,
    "retry_backoff": 2,
    "retry_backoff_max": 300,
    "retry_jitter": True,
    "max_retries": 5,
}


@signals.setup_logging.connect
def _setup_logging(**_: Any) -> None:
    configure_logging(settings.log_level)


@signals.worker_process_init.connect
def _load_model(**_: Any) -> None:
    """Load the embedding model once per worker process (R18)."""
    configure_logging(settings.log_level)
    get_embedder()


def _client() -> EdgarClient:
    r = redis.Redis.from_url(settings.redis_url)
    return EdgarClient(
        settings.sec_user_agent,
        settings.raw_dir,
        Throttle(settings.edgar_rps, r),
    )


def resolve_filing(accession: str) -> CorpusFiling:
    """The fixed corpus first, then a filing registered by the refresh API (filings row)."""
    try:
        return by_accession(accession)
    except KeyError:
        pass
    with connect(vector=False) as conn:
        row = conn.execute(
            "SELECT ticker, company, cik FROM filings WHERE accession = %s", [accession]
        ).fetchone()
    if row is None:
        raise KeyError(f"accession not in corpus or filings table: {accession}")
    return CorpusFiling(ticker=row[0], company=row[1], cik=row[2], accession=accession)


def _dead_letter(accession: str, task: str, exc: Exception) -> None:
    with connect(vector=False) as conn:
        row = conn.execute("SELECT filing_id FROM filings WHERE accession=%s", [accession])
        found = row.fetchone()
        fid = int(found[0]) if found else None
        conn.execute(
            "INSERT INTO dead_letters (filing_id, task, error_class, error) VALUES (%s,%s,%s,%s)",
            [fid, task, type(exc).__name__, str(exc)[:2000]],
        )
        if fid is not None:
            set_status(conn, fid, "failed", f"{task}: {type(exc).__name__}")
        conn.commit()


@app.task(name="ingest_filing", acks_late=True)
def ingest_filing(accession: str, force: bool = False) -> str:
    """Create the filings row if missing, then chain the remaining tasks."""
    cf = resolve_filing(accession)
    client = _client()
    meta = client.get_meta(cf.cik, accession)
    with connect() as conn:
        ensure_filing(conn, cf, meta.period_end, str(client.html_path(accession)))
        if not force and is_done(filing_row(conn, accession)):
            log.info("filing already done, skipping", extra={"accession": accession})
            return "skipped"
    chain(
        download_filing.si(accession),
        chunk_task.si(accession),
        embed_chunks.si(accession),
        build_indexes_if_ready_task.si(),
    ).apply_async()
    return "queued"


@app.task(name="download_filing", acks_late=True, **RETRY)
def download_filing(accession: str) -> None:
    cf = resolve_filing(accession)
    client = _client()
    client.get_html(client.get_meta(cf.cik, accession))
    with connect() as conn:
        fid = int(str(filing_row(conn, accession)["filing_id"]))
        set_status(conn, fid, "downloaded", None, ("pending", "failed"))


@app.task(
    name="parse_and_chunk",
    acks_late=True,
    **{**RETRY, "autoretry_for": (psycopg.OperationalError,)},
)
def chunk_task(accession: str) -> int:
    cf = resolve_filing(accession)
    client = _client()
    html = client.get_html(client.get_meta(cf.cik, accession))
    try:
        with connect() as conn:
            return parse_and_chunk(conn, accession, html, get_embedder().token_count)
    except psycopg.OperationalError:
        raise
    except Exception as e:  # parse error: no retry, dead letter (R15)
        _dead_letter(accession, "parse_and_chunk", e)
        raise ParseFailure(str(e)) from e


@app.task(name="embed_chunks", acks_late=True, **RETRY)
def embed_chunks(accession: str) -> int:
    with connect() as conn:
        return embed_filing(conn, accession, get_embedder())


@app.task(name="build_indexes_if_ready", acks_late=True, **{**RETRY, "max_retries": 2})
def build_indexes_if_ready_task() -> bool:
    with connect() as conn:
        return build_indexes_if_ready(conn, get_embedder().model_id)


__all__ = [
    "CHUNKER_VERSION",
    "EARLY",
    "app",
    "build_indexes_if_ready_task",
    "chunk_task",
    "download_filing",
    "embed_chunks",
    "ingest_filing",
]
