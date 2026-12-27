"""HNSW vs exact recall check for the dense leg (review finding H3).

Tier A runs on the frozen fixture, which has no HNSW index, so every Tier A query uses an exact
scan. This check builds the partial HNSW index if it is missing, then runs the dense leg of the
retrieval SQL twice per golden question: once forced onto the index, once forced onto an exact
sequential scan. It reports recall@k of the HNSW list against the exact list and fails when the
mean falls below a floor. No LLM call is made.

    python -m filinglens.eval hnsw-check --k 10 --floor 0.95
"""

from __future__ import annotations

import statistics
from pathlib import Path

import numpy as np
import psycopg
from psycopg import sql
from pydantic import BaseModel, ConfigDict

from filinglens.db import create_hnsw_index
from filinglens.eval.golden import load_dataset
from filinglens.retrieval.search import SearchParams

DATASET = Path("eval/golden/v1.jsonl")

_DENSE = """
SELECT e.chunk_id
FROM embeddings e JOIN chunks c USING (chunk_id)
WHERE e.model_id = {model} AND NOT c.is_toc
ORDER BY e.vec <=> %(qvec)s::vector
LIMIT %(k)s
"""


class QuestionCheck(BaseModel):
    model_config = ConfigDict(frozen=True)

    question_id: str
    recall: float
    used_index: bool


class HnswReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    k: int
    ef_search: int
    n_questions: int
    mean_recall: float
    min_recall: float
    index_used_in_all: bool
    index_created: bool
    floor: float
    passed: bool
    results: list[QuestionCheck]


def dense_ids(
    conn: psycopg.Connection, qvec: np.ndarray, model_id: str, k: int, ef_search: int, exact: bool
) -> tuple[list[int], bool]:
    """Top-k dense chunk IDs. `exact` disables index scans; otherwise seq scans are disabled so
    the planner must use the HNSW index. Returns the IDs and whether the plan used the index."""
    stmt = sql.SQL(_DENSE).format(model=sql.Literal(model_id))
    args = {"qvec": qvec, "k": k}
    with conn.transaction():
        conn.execute(sql.SQL("SET LOCAL hnsw.ef_search = {}").format(sql.Literal(int(ef_search))))
        conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        if exact:
            conn.execute("SET LOCAL enable_indexscan = off")
            conn.execute("SET LOCAL enable_bitmapscan = off")
        else:
            conn.execute("SET LOCAL enable_seqscan = off")
        plan = "\n".join(r[0] for r in conn.execute(sql.SQL("EXPLAIN ") + stmt, args))
        ids = [int(r[0]) for r in conn.execute(stmt, args).fetchall()]
    return ids, "emb_hnsw_" in plan


def recall(approx: list[int], exact: list[int]) -> float:
    return len(set(approx) & set(exact)) / len(exact) if exact else 1.0


def run_check(
    conn: psycopg.Connection,
    embedder: object,
    k: int = 10,
    floor: float = 0.95,
    ef_search: int | None = None,
    dataset: Path = DATASET,
) -> HnswReport:
    model_id = str(embedder.model_id)  # type: ignore[attr-defined]
    created = create_hnsw_index(conn, model_id)
    if created:
        conn.execute("ANALYZE embeddings")
        conn.commit()
    ef = ef_search or SearchParams().ef_search
    questions = load_dataset(dataset)
    vecs = embedder.embed_queries([q.question for q in questions])  # type: ignore[attr-defined]
    out: list[QuestionCheck] = []
    for q, v in zip(questions, vecs, strict=True):
        ex, _ = dense_ids(conn, v, model_id, k, ef, exact=True)
        ap, used = dense_ids(conn, v, model_id, k, ef, exact=False)
        out.append(
            QuestionCheck(question_id=q.id, recall=round(recall(ap, ex), 6), used_index=used)
        )
    rs = [r.recall for r in out]
    mean = round(statistics.fmean(rs), 6) if rs else 1.0
    used_all = all(r.used_index for r in out)
    return HnswReport(
        k=k, ef_search=ef, n_questions=len(out), mean_recall=mean,
        min_recall=min(rs) if rs else 1.0, index_used_in_all=used_all, index_created=created,
        floor=floor, passed=mean >= floor and used_all, results=out,
    )  # fmt: skip
