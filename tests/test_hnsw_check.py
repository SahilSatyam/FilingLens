"""HNSW vs exact recall check on the real fixture (finding H3). Uses the fixture vectors as
queries, so no embedding model is loaded."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from filinglens.db import connect
from filinglens.eval.fixture import load_fixture
from filinglens.eval.hnsw_check import dense_ids, recall, run_check


def test_recall_math() -> None:
    assert recall([1, 2, 3], [1, 2, 4]) == 2 / 3
    assert recall([], []) == 1.0


class FixtureVecs:
    """Stands in for the query embedder: each question gets a stored chunk vector."""

    def __init__(self, model_id: str, vecs: np.ndarray) -> None:
        self.model_id, self.vecs = model_id, vecs

    def embed_queries(self, queries: list[str]) -> np.ndarray:
        return self.vecs[: len(queries)]


def test_hnsw_matches_exact_on_fixture(db_url: str, tmp_path: Path) -> None:
    conn = connect()
    load_fixture(conn)
    model_id, *_ = conn.execute("SELECT model_id FROM embeddings LIMIT 1").fetchone() or ("",)
    rows = conn.execute("SELECT vec FROM embeddings ORDER BY chunk_id LIMIT 40").fetchall()
    vecs = np.vstack([np.asarray(r[0].to_numpy(), dtype=np.float32) for r in rows])
    ds = tmp_path / "q.jsonl"
    ds.write_text(
        "\n".join(
            f'{{"id": "h{i}", "question": "question number {i}", "type": "unanswerable", '
            f'"split": "dev", "status": "approved", "gold": []}}'
            for i in range(len(rows))
        ),
        encoding="utf-8",
    )
    rep = run_check(conn, FixtureVecs(model_id, vecs), k=10, floor=0.9, dataset=ds)
    assert rep.index_created and rep.index_used_in_all
    assert rep.n_questions == 40 and rep.passed and rep.mean_recall >= 0.9
    # the exact path really avoids the index
    _, used = dense_ids(conn, vecs[0], model_id, 10, 100, exact=True)
    assert not used
