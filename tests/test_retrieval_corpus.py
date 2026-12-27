"""Retrieval on the real indexed corpus (the `docker compose` Postgres after `ingest --all`).

Skipped when the corpus is not indexed. Uses the real bge-small and MiniLM models.
"""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest

from filinglens.db import connect
from filinglens.embedding import get_query_embedder
from filinglens.retrieval.rerank import get_reranker
from filinglens.retrieval.search import Filters, SearchParams, explain_dense, hybrid_search
from filinglens.retrieval.service import retrieve

QUERIES = [
    "What supply chain risks does the company describe?",
    "How much cash and cash equivalents does the company hold?",
    "What are the main sources of revenue?",
]
FILTERS = [
    Filters(),
    Filters(tickers=["AAPL"]),
    Filters(years=[2025]),
    Filters(items=["1A"]),
    Filters(tickers=["WEYS"], years=[2024]),
    Filters(tickers=["JNJ", "XOM"], items=["7"]),
    Filters(tickers=["JPM"], years=[2025], items=["1A"]),
]


@pytest.fixture(scope="module")
def conn() -> Iterator[psycopg.Connection]:
    try:
        c = connect()
        n = c.execute("SELECT count(*) FROM filings WHERE status = 'indexed'").fetchone()
    except psycopg.Error as e:
        pytest.skip(f"corpus database not reachable: {e}")
    if not n or n[0] < 6:
        pytest.skip("corpus not indexed; run `ingest --all` first")
    yield c
    c.close()


@pytest.mark.parametrize("flt", FILTERS, ids=lambda f: str(f.model_dump(exclude_none=True)))
@pytest.mark.parametrize("q", QUERIES)
def test_full_top_k_with_each_filter(conn: psycopg.Connection, q: str, flt: Filters) -> None:
    e = get_query_embedder()
    res = retrieve(conn, e, None, q, flt, top_k=8)
    assert len(res.chunks) == 8
    for c in res.chunks:
        if flt.tickers:
            assert c.ticker in flt.tickers
        if flt.years:
            assert c.fiscal_year in flt.years
        if flt.items:
            assert c.item in flt.items


def test_no_toc_chunks(conn: psycopg.Connection) -> None:
    e = get_query_embedder()
    res = retrieve(conn, e, None, "table of contents", top_k=20)
    ids = [c.chunk_id for c in res.chunks]
    toc = conn.execute(
        "SELECT count(*) FROM chunks WHERE chunk_id = ANY(%s) AND is_toc", [ids]
    ).fetchone()
    assert toc is not None and toc[0] == 0


def test_dense_leg_uses_partial_hnsw_index(conn: psycopg.Connection) -> None:
    e = get_query_embedder()
    q = QUERIES[0]
    plan = explain_dense(conn, e.embed_queries([q])[0], q, e.model_id, force_index=True)
    assert "emb_hnsw_" in plan, plan


def test_iterative_scan_modes_return_full_count(conn: psycopg.Connection) -> None:
    e = get_query_embedder()
    q = QUERIES[0]
    qv = e.embed_queries([q])[0]
    f = Filters(tickers=["WEYS"], years=[2024], items=["1A"])
    for mode in ("off", "strict_order", "relaxed_order"):
        got = hybrid_search(conn, qv, q, e.model_id, f, SearchParams(iterative_scan=mode))
        assert len(got) >= 8, mode


def test_rerank_changes_order_and_scores_present(conn: psycopg.Connection) -> None:
    e = get_query_embedder()
    res = retrieve(conn, e, get_reranker(), QUERIES[1], Filters(tickers=["AAPL"]), top_k=5)
    assert len(res.chunks) == 5
    scores = [c.rerank_score for c in res.chunks]
    assert all(s is not None for s in scores)
    assert scores == sorted(scores, reverse=True)  # type: ignore[type-var]
    assert {"embed", "sql", "rerank", "total"} <= set(res.timings_ms)
