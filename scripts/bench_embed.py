# ruff: noqa: T201
"""Ingest-embedding benchmark: embed every chunk's embed_text on one device, time it, and compare
with the vectors stored by the CPU ingest.

  EMBED_DEVICE=cpu|cuda|auto python scripts/bench_embed.py   (DATABASE_URL: an indexed corpus DB)
  docker compose exec -T worker python - < scripts/bench_embed.py   (inside the worker)

Prints one JSON line. The GPU run needs the CUDA venv (.venv-gpu, see docs/benchmarks.md).
"""

from __future__ import annotations

import json
import platform
import time

import numpy as np

from filinglens.config import get_settings
from filinglens.db import connect
from filinglens.embedding import get_embedder


def main() -> None:
    s = get_settings()
    conn = connect()
    rows = conn.execute(
        "SELECT c.chunk_id, c.embed_text, e.vec FROM chunks c JOIN embeddings e USING (chunk_id) "
        "ORDER BY c.chunk_id"
    ).fetchall()
    texts = [r[1] for r in rows]
    stored = np.vstack([np.asarray(r[2].to_numpy(), dtype=np.float32) for r in rows])
    import torch

    t0 = time.perf_counter()
    emb = get_embedder()
    load_s = time.perf_counter() - t0
    emb.embed_documents(texts[:16])  # warm-up, not timed
    dev = emb.device  # resolved: "auto" becomes cuda or cpu
    if dev == "cuda":
        torch.cuda.synchronize()
    t0 = time.perf_counter()
    vecs = emb.embed_documents(texts)
    if dev == "cuda":
        torch.cuda.synchronize()
    run_s = time.perf_counter() - t0
    cos = np.sum(vecs * stored, axis=1)  # both normalized
    out = {
        "device": dev,
        "gpu": torch.cuda.get_device_name(0) if dev == "cuda" else platform.processor(),
        "torch": torch.__version__,
        "batch": s.embed_batch,
        "chunks": len(texts),
        "model_load_s": round(load_s, 2),
        "embed_s": round(run_s, 2),
        "chunks_per_s": round(len(texts) / run_s, 1),
        "cosine_to_stored_min": round(float(cos.min()), 6),
        "cosine_to_stored_mean": round(float(cos.mean()), 6),
    }  # fmt: skip
    import mlflow

    mlflow.set_tracking_uri(s.mlflow_tracking_uri)
    mlflow.set_experiment("filinglens-benchmarks")
    with mlflow.start_run(run_name=f"ingest-embed-{dev}") as run:
        mlflow.log_params({k: out[k] for k in ("device", "gpu", "torch", "batch", "chunks")})
        mlflow.log_metrics({k: float(v) for k, v in out.items() if isinstance(v, float)})
        out["run_id"] = run.info.run_id
    print(json.dumps(out))


if __name__ == "__main__":
    main()
