"""Hybrid retrieval in one SQL statement: dense (pgvector) + lexical (tsvector) + RRF. [R19-R23]"""

from __future__ import annotations

import re
from typing import Any, Literal

import numpy as np
import psycopg
from psycopg import sql
from pydantic import BaseModel, ConfigDict, Field

RRF_K = 60


class Filters(BaseModel):
    """Optional filters. Applied in both retrieval legs. [R22]"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tickers: list[str] | None = None
    years: list[int] | None = None
    items: list[str] | None = None


class SearchParams(BaseModel):
    """Tunable knobs. Tune on the dev split only. [R23, R44]"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ef_search: int = Field(default=100, ge=1)
    candidates: int = Field(default=50, ge=1)  # per leg
    limit: int = Field(default=50, ge=1)  # fused list length
    w_dense: float = 1.0
    w_lex: float = 0.7
    iterative_scan: str = "relaxed_order"  # off | strict_order | relaxed_order
    # websearch: AND of all terms (Postgres websearch syntax). or: any term matches.
    lexical_mode: Literal["websearch", "or"] = "websearch"


class Candidate(BaseModel):
    model_config = ConfigDict(frozen=True)

    chunk_id: int
    rrf: float
    dense_rank: int | None
    lex_rank: int | None


_FILTER = """
    AND (%(tickers)s::text[] IS NULL OR f.ticker = ANY(%(tickers)s::text[]))
    AND (%(years)s::int[] IS NULL OR f.fiscal_year = ANY(%(years)s::int[]))
    AND (%(items)s::text[] IS NULL OR s.item = ANY(%(items)s::text[]))
"""

_HYBRID = """
WITH dense AS (
  SELECT e.chunk_id, row_number() OVER (ORDER BY e.vec <=> %(qvec)s::vector) AS r
  FROM embeddings e
  JOIN chunks c USING (chunk_id)
  JOIN filings f USING (filing_id)
  JOIN sections s ON s.section_id = c.section_id
  WHERE e.model_id = {model} AND NOT c.is_toc {flt}
  ORDER BY e.vec <=> %(qvec)s::vector
  LIMIT %(cand)s
), lex AS (
  SELECT c.chunk_id, row_number() OVER (ORDER BY ts_rank_cd(c.tsv, q, 32) DESC, c.chunk_id) AS r
  FROM chunks c
  JOIN filings f USING (filing_id)
  JOIN sections s ON s.section_id = c.section_id,
       {tsq} q
  WHERE c.tsv @@ q AND NOT c.is_toc {flt}
  ORDER BY ts_rank_cd(c.tsv, q, 32) DESC, c.chunk_id
  LIMIT %(cand)s
)
SELECT chunk_id,
       COALESCE(%(w_dense)s::float8 / (%(k)s + d.r), 0)
         + COALESCE(%(w_lex)s::float8 / (%(k)s + l.r), 0) AS rrf,
       d.r AS dense_rank, l.r AS lex_rank
FROM dense d FULL OUTER JOIN lex l USING (chunk_id)
ORDER BY rrf DESC, chunk_id
LIMIT %(limit)s
"""


def _query(model_id: str, mode: str = "websearch") -> sql.Composed:
    # The model id is inlined as a literal so the planner can match the partial HNSW index.
    tsq = (
        "to_tsquery('english', %(qtext)s)"
        if mode == "or"
        else "websearch_to_tsquery('english', %(qtext)s)"
    )
    return sql.SQL(_HYBRID).format(
        model=sql.Literal(model_id), flt=sql.SQL(_FILTER), tsq=sql.SQL(tsq)
    )


def or_query(text: str) -> str:
    """Words joined by OR for to_tsquery. Non-word characters are dropped (no injection)."""
    words = re.findall(r"[A-Za-z0-9]+", text)
    return " | ".join(words) if words else "x"


def _args(qvec: np.ndarray, qtext: str, filters: Filters, p: SearchParams) -> dict[str, Any]:
    return {
        "qvec": qvec,
        "qtext": or_query(qtext) if p.lexical_mode == "or" else qtext,
        "tickers": filters.tickers,
        "years": filters.years,
        "items": filters.items,
        "cand": p.candidates,
        "limit": p.limit,
        "w_dense": p.w_dense,
        "w_lex": p.w_lex,
        "k": RRF_K,
    }


def _set_scan(conn: psycopg.Connection, p: SearchParams) -> None:
    # SET LOCAL does not take bind parameters; both values are validated here.
    if p.iterative_scan not in {"off", "strict_order", "relaxed_order"}:
        raise ValueError(f"bad iterative_scan: {p.iterative_scan}")
    conn.execute(sql.SQL("SET LOCAL hnsw.ef_search = {}").format(sql.Literal(int(p.ef_search))))
    conn.execute(
        sql.SQL("SET LOCAL hnsw.iterative_scan = {}").format(sql.Literal(p.iterative_scan))
    )


def hybrid_search(
    conn: psycopg.Connection,
    qvec: np.ndarray,
    qtext: str,
    model_id: str,
    filters: Filters | None = None,
    params: SearchParams | None = None,
) -> list[Candidate]:
    filters = filters or Filters()
    params = params or SearchParams()
    with conn.transaction():
        _set_scan(conn, params)
        rows = conn.execute(
            _query(model_id, params.lexical_mode), _args(qvec, qtext, filters, params)
        ).fetchall()
    return [Candidate(chunk_id=r[0], rrf=float(r[1]), dense_rank=r[2], lex_rank=r[3]) for r in rows]


def explain_dense(
    conn: psycopg.Connection,
    qvec: np.ndarray,
    qtext: str,
    model_id: str,
    filters: Filters | None = None,
    params: SearchParams | None = None,
    force_index: bool = False,
) -> str:
    """EXPLAIN text of the whole hybrid statement. `force_index` turns seq scans off, which
    shows whether the partial HNSW index is usable (a tiny table may prefer a seq scan). [R19]"""
    filters = filters or Filters()
    params = params or SearchParams()
    with conn.transaction():
        _set_scan(conn, params)
        if force_index:
            conn.execute("SET LOCAL enable_seqscan = off")
        stmt = sql.SQL("EXPLAIN ") + _query(model_id, params.lexical_mode)
        rows = conn.execute(stmt, _args(qvec, qtext, filters, params)).fetchall()
    return "\n".join(r[0] for r in rows)
