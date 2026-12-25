"""Postgres access. Every write is an upsert or a status set, so tasks can run twice."""

from __future__ import annotations

import psycopg
from pgvector.psycopg import register_vector
from psycopg import sql

from filinglens.config import get_settings

STATUS_ORDER = ["pending", "downloaded", "chunked", "embedded", "indexed"]


def connect(url: str | None = None, vector: bool = True) -> psycopg.Connection:
    conn = psycopg.connect(url or get_settings().database_url)
    if vector:
        register_vector(conn)
    return conn


def set_status(
    conn: psycopg.Connection,
    filing_id: int,
    status: str,
    reason: str | None = None,
    only_from: tuple[str, ...] | None = None,
) -> None:
    """Set status. Touches the row only when something changes (keeps re-runs row-stable)."""
    q = """UPDATE filings SET status = %s, status_reason = %s, updated_at = now()
           WHERE filing_id = %s AND (status IS DISTINCT FROM %s
                                     OR status_reason IS DISTINCT FROM %s)"""
    params: list[object] = [status, reason, filing_id, status, reason]
    if only_from is not None:
        q += " AND status = ANY(%s)"
        params.append(list(only_from))
    conn.execute(q, params)
    conn.commit()


def create_hnsw_index(conn: psycopg.Connection, model_id: str) -> bool:
    """Partial HNSW index for one model_id. Returns True if it was created."""
    name = "emb_hnsw_" + "".join(c if c.isalnum() else "_" for c in model_id.lower())[:50]
    exists = conn.execute("SELECT 1 FROM pg_indexes WHERE indexname = %s", [name]).fetchone()
    if exists:
        return False
    stmt = sql.SQL(
        "CREATE INDEX IF NOT EXISTS {} ON embeddings USING hnsw (vec vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64) WHERE model_id = {}"
    ).format(sql.Identifier(name), sql.Literal(model_id))
    conn.execute(stmt)
    conn.commit()
    return True
