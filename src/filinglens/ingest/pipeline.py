"""Pipeline stages as plain functions over a connection. Celery tasks only call these."""

from __future__ import annotations

from datetime import date

import psycopg

from filinglens.config import CHUNKER_VERSION
from filinglens.corpus import CorpusFiling
from filinglens.db import create_hnsw_index, set_status
from filinglens.embedding import Embedder
from filinglens.ingest.chunker import Chunker, TokenCounter
from filinglens.ingest.parser import parse_filing
from filinglens.logging import get_logger

log = get_logger(__name__)

DONE_STATUSES = ("indexed", "needs_review")
EARLY = ("pending", "downloaded", "failed")


class ParseFailure(Exception):
    """The filing cannot be split into Items. Not retried; goes to dead_letters."""


def ensure_filing(
    conn: psycopg.Connection, cf: CorpusFiling, period_end: date, raw_path: str
) -> int:
    conn.execute(
        """INSERT INTO filings (accession, cik, ticker, company, fiscal_year, period_end, raw_path)
           VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (accession) DO NOTHING""",
        [cf.accession, cf.cik, cf.ticker, cf.company, period_end.year, period_end, raw_path],
    )
    conn.commit()
    row = conn.execute("SELECT filing_id FROM filings WHERE accession = %s", [cf.accession])
    found = row.fetchone()
    assert found is not None
    return int(found[0])


def filing_row(conn: psycopg.Connection, accession: str) -> dict[str, object]:
    cur = conn.execute(
        """SELECT filing_id, ticker, fiscal_year, status, chunker_version,
                  (SELECT count(*) FROM chunks c WHERE c.filing_id = f.filing_id),
                  (SELECT count(*) FROM chunks c JOIN embeddings e USING (chunk_id)
                    WHERE c.filing_id = f.filing_id)
           FROM filings f WHERE accession = %s""",
        [accession],
    )
    r = cur.fetchone()
    if r is None:
        raise KeyError(accession)
    keys = ["filing_id", "ticker", "fiscal_year", "status", "chunker_version", "chunks", "vecs"]
    return dict(zip(keys, r, strict=True))


def is_done(row: dict[str, object]) -> bool:
    return (
        row["status"] in DONE_STATUSES
        and row["chunker_version"] == CHUNKER_VERSION
        and row["chunks"] == row["vecs"]
    )


def parse_and_chunk(
    conn: psycopg.Connection,
    accession: str,
    html: str,
    count_tokens: TokenCounter,
) -> int:
    row = filing_row(conn, accession)
    filing_id = int(str(row["filing_id"]))
    ticker, fy = str(row["ticker"]), int(str(row["fiscal_year"]))
    parsed = parse_filing(html, ticker, fy)
    if not parsed.items:
        raise ParseFailure(f"no Items found in {accession}: {parsed.warnings}")
    chunker = Chunker(count_tokens)
    seen: set[str] = set()
    n_chunks = 0
    with conn.transaction():
        for it in parsed.items:
            conn.execute(
                """INSERT INTO sections (filing_id, item, title, start_char, end_char)
                   VALUES (%s,%s,%s,%s,%s)
                   ON CONFLICT (filing_id, item) DO UPDATE
                     SET title = EXCLUDED.title, start_char = EXCLUDED.start_char,
                         end_char = EXCLUDED.end_char
                     WHERE (sections.title, sections.start_char, sections.end_char)
                           IS DISTINCT FROM (EXCLUDED.title, EXCLUDED.start_char,
                                             EXCLUDED.end_char)""",
                [filing_id, it.item, it.title, it.start_char, it.end_char],
            )
            section_id = conn.execute(
                "SELECT section_id FROM sections WHERE filing_id=%s AND item=%s",
                [filing_id, it.item],
            ).fetchone()
            assert section_id is not None
            chunks = []
            for c in chunker.chunk_item(it, ticker, fy, accession):
                if c.chunk_hash not in seen:  # identical text twice in one Item: keep the first
                    seen.add(c.chunk_hash)
                    chunks.append(c)
            for c in chunks:
                conn.execute(
                    """INSERT INTO chunks (chunk_hash, filing_id, section_id, ordinal, kind,
                         heading_path, text, embed_text, start_char, end_char, units, is_toc,
                         chunker_version)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (chunk_hash) DO NOTHING""",
                    [
                        c.chunk_hash,
                        filing_id,
                        section_id[0],
                        c.ordinal,
                        c.kind,
                        c.heading_path,
                        c.text,
                        c.embed_text,
                        c.start_char,
                        c.end_char,
                        c.units,
                        c.is_toc,
                        chunker.version,
                    ],
                )
            n_chunks += len(chunks)
            log.info(
                "item parsed",
                extra={
                    "event": "item_length",
                    "accession": accession,
                    "ticker": ticker,
                    "fiscal_year": fy,
                    "item": it.item,
                    "chars": len(it.text),
                    "chunks": len(chunks),
                },
            )
        review = "; ".join(parsed.warnings) if parsed.needs_review else None
        conn.execute(
            """UPDATE filings SET text_sha256 = %s, chunker_version = %s, review_reason = %s
               WHERE filing_id = %s AND (text_sha256, chunker_version, review_reason)
                     IS DISTINCT FROM (%s, %s, %s)""",
            [
                parsed.text_sha256,
                chunker.version,
                review,
                filing_id,
                parsed.text_sha256,
                chunker.version,
                review,
            ],
        )
    if parsed.needs_review:
        log.warning(
            "filing needs review",
            extra={
                "event": "needs_review",
                "accession": accession,
                "ticker": ticker,
                "fiscal_year": fy,
                "reason": review,
            },
        )
    set_status(conn, filing_id, "chunked", None, EARLY)  # never moves a later status back
    return n_chunks


def embed_filing(conn: psycopg.Connection, accession: str, embedder: Embedder) -> int:
    """Embed chunks that have no vector for this model_id. Commits per batch."""
    row = filing_row(conn, accession)
    filing_id = int(str(row["filing_id"]))
    todo = conn.execute(
        """SELECT c.chunk_id, c.embed_text FROM chunks c
           WHERE c.filing_id = %s AND NOT EXISTS
             (SELECT 1 FROM embeddings e WHERE e.chunk_id = c.chunk_id AND e.model_id = %s)
           ORDER BY c.chunk_id""",
        [filing_id, embedder.model_id],
    ).fetchall()
    step = embedder.batch_size
    for i in range(0, len(todo), step):
        batch = todo[i : i + step]
        vecs = embedder.embed_documents([t for _, t in batch])
        with conn.transaction():
            for (chunk_id, _), vec in zip(batch, vecs, strict=True):
                conn.execute(
                    """INSERT INTO embeddings (chunk_id, model_id, vec) VALUES (%s,%s,%s)
                       ON CONFLICT (chunk_id, model_id) DO NOTHING""",
                    [chunk_id, embedder.model_id, vec],
                )
    review = conn.execute(
        "SELECT review_reason FROM filings WHERE filing_id=%s", [filing_id]
    ).fetchone()
    if review and review[0]:
        set_status(conn, filing_id, "needs_review", str(review[0]))
    else:
        set_status(conn, filing_id, "embedded", None, EARLY + ("chunked",))
    return len(todo)


def build_indexes_if_ready(conn: psycopg.Connection, model_id: str) -> bool:
    """When every filing is embedded: HNSW index (if absent), ANALYZE, status indexed."""
    conn.execute("SELECT pg_advisory_lock(7001)")
    try:
        rows = conn.execute("SELECT status FROM filings").fetchall()
        if not rows or any(r[0] not in ("embedded", "indexed", "needs_review") for r in rows):
            return False
        create_hnsw_index(conn, model_id)
        conn.commit()
        conn.autocommit = True
        conn.execute("ANALYZE chunks")
        conn.execute("ANALYZE embeddings")
        conn.autocommit = False
        conn.execute(
            "UPDATE filings SET status='indexed', updated_at=now() WHERE status='embedded'"
        )
        conn.commit()
        return True
    finally:
        conn.execute("SELECT pg_advisory_unlock(7001)")
        conn.commit()
