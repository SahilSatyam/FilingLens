# ruff: noqa: T201
"""T2.10: offline A/B of bge-reranker-base against MiniLM-L6 on the dev split."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from filinglens.db import connect
from filinglens.embedding import get_embedder
from filinglens.eval.golden import approved, load_dataset
from filinglens.eval.retrieval_eval import DEFAULT_CONFIG, RetrievalConfig, evaluate
from filinglens.retrieval.rerank import Reranker


def main() -> None:
    cfg = RetrievalConfig.model_validate_json(DEFAULT_CONFIG.read_text())
    conn, emb = connect(), get_embedder()
    qs = approved(load_dataset(Path("eval/golden/v1.jsonl")), "dev")
    out = {}
    for name in ("cross-encoder/ms-marco-MiniLM-L-6-v2", "BAAI/bge-reranker-base"):
        rr = Reranker(name)
        for _ in range(2):
            rr.score("warm up", ["warm up text"] * 4)
        rep = evaluate(conn, emb, rr, qs, cfg, "dev")
        out[name] = {
            "metrics": {k: round(v, 4) for k, v in rep.metrics.items()},
            "counts": rep.counts,
            "rerank_ms": rep.latency_ms["rerank"],
            "total_ms": rep.latency_ms["total"],
        }
        print(name, json.dumps(out[name]), file=sys.stderr)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
