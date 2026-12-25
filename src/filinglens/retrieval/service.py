"""Retriever service: embed query, hybrid SQL, fetch rows, rerank. Timings per stage. [R24]"""

from __future__ import annotations

import time
from typing import Protocol

import numpy as np
import psycopg
from pydantic import BaseModel, ConfigDict, Field

from filinglens.retrieval.search import Candidate, Filters, SearchParams, hybrid_search


class QueryEmbedder(Protocol):
    model_id: str

    def embed_queries(self, queries: list[str]) -> np.ndarray: ...


class TextScorer(Protocol):
    def score(self, query: str, texts: list[str]) -> list[float]: ...


class RetrievedChunk(BaseModel):
    model_config = ConfigDict(frozen=True)

    chunk_id: int
    ticker: str
    fiscal_year: int
    accession: str
    item: str
    heading_path: list[str]
    text: str
    start_char: int
    end_char: int
    rrf: float
    rerank_score: float | None


class RetrievalResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    chunks: list[RetrievedChunk]
    timings_ms: dict[str, float] = Field(default_factory=dict)


_FETCH = """
SELECT c.chunk_id, f.ticker, f.fiscal_year, f.accession, s.item, c.heading_path, c.text,
       c.start_char, c.end_char
FROM chunks c JOIN filings f USING (filing_id) JOIN sections s ON s.section_id = c.section_id
WHERE c.chunk_id = ANY(%s)
"""


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 2)


def retrieve(
    conn: psycopg.Connection,
    embedder: QueryEmbedder,
    reranker: TextScorer | None,
    query: str,
    filters: Filters | None = None,
    top_k: int = 8,
    rerank_n: int = 40,
    params: SearchParams | None = None,
) -> RetrievalResult:
    """Return `top_k` chunks. `reranker=None` skips rerank (fused order is kept)."""
    timings: dict[str, float] = {}
    t0 = time.perf_counter()
    qvec = embedder.embed_queries([query])[0]
    timings["embed"] = _ms(t0)

    t0 = time.perf_counter()
    cands: list[Candidate] = hybrid_search(conn, qvec, query, embedder.model_id, filters, params)
    timings["sql"] = _ms(t0)
    pool = cands[: max(rerank_n, top_k)] if reranker else cands[:top_k]
    if not pool:
        timings["rerank"] = 0.0
        return RetrievalResult(chunks=[], timings_ms=timings)

    rows = {r[0]: r for r in conn.execute(_FETCH, [[c.chunk_id for c in pool]]).fetchall()}
    pool = [c for c in pool if c.chunk_id in rows]

    t0 = time.perf_counter()
    if reranker:
        scores: list[float | None] = list(
            reranker.score(query, [rows[c.chunk_id][6] for c in pool])
        )
        order = sorted(range(len(pool)), key=lambda i: (-(scores[i] or 0.0), pool[i].chunk_id))
    else:
        scores = [None] * len(pool)
        order = list(range(len(pool)))
    timings["rerank"] = _ms(t0)

    out = []
    for i in order[:top_k]:
        r = rows[pool[i].chunk_id]
        out.append(
            RetrievedChunk(
                chunk_id=r[0],
                ticker=r[1],
                fiscal_year=r[2],
                accession=r[3],
                item=r[4],
                heading_path=list(r[5]),
                text=r[6],
                start_char=r[7],
                end_char=r[8],
                rrf=pool[i].rrf,
                rerank_score=scores[i],
            )
        )
    timings["total"] = round(sum(timings.values()), 2)
    return RetrievalResult(chunks=out, timings_ms=timings)
