"""Eval runner for Tier A (offline replay) and Tier B (live, repeated). [R44-R48, R51, R64]

Tier A: fixed seed, real retriever on the fixture DB, generation and judge replayed from
cassettes, any non-loopback network call blocked. A cassette miss is a hard failure.
Tier B: live DeepSeek, N repeats, mean and spread logged to MLflow.
"""

from __future__ import annotations

import json
import os
import random
import statistics
from pathlib import Path
from typing import Any, Literal

import numpy as np
import psycopg
from pydantic import ValidationError

from filinglens.agents.graph import Pipeline
from filinglens.config import get_settings
from filinglens.eval.e2e_eval import QResult, aggregate, chunk_texts, has_figures, score_question
from filinglens.eval.golden import Question, approved, dataset_hash, load_dataset
from filinglens.eval.offline import NetworkBlocked, block_network
from filinglens.eval.retrieval_eval import (
    DATASET,
    RetrievalConfig,
    _git_sha,
    evaluate,
    text_hashes,
)
from filinglens.llmops.client import CassetteMiss, LLMClient
from filinglens.schemas import DiligenceAnswer, DiligenceQuery
from filinglens.verify import normalize

# MLflow phones home to config.mlflow-telemetry.io; Tier A must make no external call
os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
os.environ.setdefault("DO_NOT_TRACK", "true")

Tier = Literal["A", "B"]
GATE_METRICS = ("recall_at_10", "mrr", "groundedness", "citation_precision", "abstention_rate")


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)  # noqa: NPY002 - explicit global seed for reproducibility


def _quotes_verbatim(a: DiligenceAnswer, texts: dict[int, tuple[str, str, int, int]]) -> int:
    """Independent re-check against the database text. Returns the number of bad quotes."""
    bad = 0
    for c in a.claims:
        for ct in c.citations:
            row = texts.get(ct.chunk_id)
            if row is None or normalize(ct.quote) not in normalize(row[0]):
                bad += 1
    return bad


def check_answer(
    q: Question, a: DiligenceAnswer, texts: dict[int, tuple[str, str, int, int]]
) -> dict[str, int]:
    """Hard-gate violations of one answer (R45), checked independently of the verifier."""
    ids = {ct.chunk_id for c in a.claims for ct in c.citations}
    return {
        "cited_id_not_retrieved": sum(i not in set(a.retrieved_chunk_ids) for i in ids),
        "quote_not_verbatim": _quotes_verbatim(a, texts),
        "figure_in_unanswerable": int(q.type == "unanswerable" and has_figures(a)),
    }


def run_once(
    conn: psycopg.Connection,
    pipe: Pipeline,
    client: LLMClient,
    qs: list[Question],
    cfg: RetrievalConfig,
    embedder: Any,
    reranker: Any,
    run_id: str | None,
) -> dict[str, Any]:
    hard = {
        "schema_invalid": 0, "cited_id_not_retrieved": 0, "quote_not_verbatim": 0,
        "network_calls": 0, "figure_in_unanswerable": 0, "cassette_miss": 0,
    }  # fmt: skip
    results: list[QResult] = []
    for q in qs:
        try:
            a = pipe.run(DiligenceQuery(question=q.question), run_id=run_id)
            ids = sorted({ct.chunk_id for c in a.claims for ct in c.citations})
            for k, n in check_answer(q, a, chunk_texts(conn, ids) if ids else {}).items():
                hard[k] += n
            results.append(score_question(q, a, conn, client, run_id))
        except CassetteMiss:
            hard["cassette_miss"] += 1
        except NetworkBlocked:
            hard["network_calls"] += 1
        except ValidationError:
            hard["schema_invalid"] += 1
    agg = aggregate(results)
    ret = {
        split: evaluate(conn, embedder, reranker, [q for q in qs if q.split == split], cfg, split)
        for split in ("dev", "test")
    }
    pooled = evaluate(conn, embedder, reranker, qs, cfg, "all")
    metrics = {
        "recall_at_5": pooled.metrics["recall_at_5"],
        "recall_at_10": pooled.metrics["recall_at_10"],
        "mrr": pooled.metrics["mrr"],
        "ndcg_at_10": pooled.metrics["ndcg_at_10"],
        "groundedness": agg["groundedness"],
        "citation_precision": agg["citation_precision"],
        "abstention_rate": agg["abstention_rate"],
    }
    for split, rep in ret.items():
        for k in ("recall_at_5", "recall_at_10", "mrr"):
            metrics[f"{split}_{k}"] = rep.metrics[k]
    counts = {
        "questions": len(qs),
        "answerable_scored": pooled.n_questions,
        "hit_at_10": pooled.counts["hit_at_10"],
        "claims": int(agg["claims"]),
        "claims_supported": int(agg["claims_supported"]),
        "answered": int(agg["answered"]),
        "refused": int(agg["refused"]),
        "wrongly_not_disclosed": int(agg["wrongly_not_disclosed"]),
        "cited_chunks": int(agg["cited_chunks"]),
        "unanswerable": int(agg["n_unanswerable"]),
        "abstention_clean": int(agg["abstention_clean"]),
    }
    return {
        "metrics": metrics,
        "counts": counts,
        "hard": hard,
        "latency": {
            "e2e_p50_ms": agg["latency_total_p50_ms"],
            "e2e_p95_ms": agg["latency_total_p95_ms"],
        },
        "results": results,
    }


def spread(runs: list[dict[str, float]]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for k in runs[0]:
        xs = [r[k] for r in runs]
        out[k] = {
            "mean": statistics.fmean(xs),
            "std": statistics.pstdev(xs) if len(xs) > 1 else 0.0,
            "min": min(xs),
            "max": max(xs),
        }
    return out


def run_tier(
    tier: Tier,
    cfg: RetrievalConfig,
    out_path: Path,
    repeats: int = 1,
    name: str = "",
    mlflow_uri: str | None = None,
    record: bool = False,
) -> dict[str, Any]:
    """Run, log, and write the metrics file. `record=True` (Tier A only) records missing
    cassettes live instead of failing: used once to build or refresh them."""
    import mlflow

    from filinglens.db import connect
    from filinglens.embedding import get_embedder
    from filinglens.retrieval.rerank import get_reranker

    s = get_settings()
    seed_everything(s.seed)
    conn = connect()
    qs = approved(load_dataset(DATASET))
    emb, rr = get_embedder(), get_reranker()
    dhash = dataset_hash(DATASET, text_hashes(conn))
    mode = "record" if record else ("replay" if tier == "A" else "live")
    mlflow.set_tracking_uri(mlflow_uri or s.mlflow_tracking_uri)
    mlflow.set_experiment(f"filinglens-tier-{tier.lower()}")
    runs: list[dict[str, Any]] = []
    guard_attempts: list[str] = []

    def one(i: int) -> dict[str, Any]:
        client = LLMClient(mode=mode)  # type: ignore[arg-type]
        pipe = Pipeline(client, emb, rr, cfg)
        with mlflow.start_run(run_name=f"{name or 'tier-' + tier}-{i + 1}") as r:
            rid = r.info.run_id
            res = run_once(conn, pipe, client, qs, cfg, emb, rr, rid)
            mlflow.log_params(
                {
                    "tier": tier, "dataset_hash": dhash, "git_sha": _git_sha(), "seed": s.seed,
                    "retriever_version": pipe.retriever_version,
                    "prompt_version": pipe.prompt_version, "llm_mode": mode, "repeat": i + 1,
                    **{f"cfg.{k}": v for k, v in cfg.model_dump().items()},
                }
            )  # fmt: skip
            mlflow.log_metrics(res["metrics"])
            mlflow.log_metrics({f"count.{k}": float(v) for k, v in res["counts"].items()})
            mlflow.log_metrics({f"hard.{k}": float(v) for k, v in res["hard"].items()})
            mlflow.log_dict(
                {"results": [x.model_dump(mode="json") for x in res["results"]]},
                "per_question.json",
            )
            res["run_id"], res["retriever_version"] = rid, pipe.retriever_version
        return res

    if tier == "A" and not record:
        with block_network() as attempts:
            runs.append(one(0))
            guard_attempts = list(attempts)
        runs[0]["hard"]["network_calls"] += len(guard_attempts)
    else:
        for i in range(repeats):
            runs.append(one(i))
    last = runs[-1]
    out: dict[str, Any] = {
        "run_id": last["run_id"], "tier": tier, "dataset_hash": dhash, "git_sha": _git_sha(),
        "retriever_version": last["retriever_version"], "metrics": last["metrics"],
        "blocked_hosts": guard_attempts,
        "counts": last["counts"], "hard": last["hard"], "latency": last["latency"],
        "repeat_run_ids": [r["run_id"] for r in runs],
    }  # fmt: skip
    if len(runs) > 1:
        out["spread"] = spread([r["metrics"] for r in runs])
        out["metrics"] = {k: v["mean"] for k, v in out["spread"].items()}
        with mlflow.start_run(run_name=f"{name or 'tier-' + tier}-summary") as parent:
            for k, d in out["spread"].items():
                mlflow.log_metrics({f"{k}.{stat}": v for stat, v in d.items()})
            mlflow.log_params({"repeats": len(runs), "dataset_hash": dhash, "tier": tier})
            mlflow.set_tag("repeat_run_ids", ",".join(out["repeat_run_ids"]))
            out["summary_run_id"] = parent.info.run_id
    split_of = {q.id: q.split for q in qs}
    for r in runs:
        conn.execute(
            """INSERT INTO eval_runs (run_id, tier, dataset_hash, retriever_version, git_sha,
                                      seed, metrics, passed)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (run_id) DO NOTHING""",
            [r["run_id"], tier, dhash, r["retriever_version"], _git_sha(), s.seed,
             json.dumps({"kind": "full", "gated": True, **r["metrics"], **r["counts"]}),
             not any(v > 0 for v in r["hard"].values())],
        )  # fmt: skip
        for q in r["results"]:
            conn.execute(
                """INSERT INTO eval_results (run_id, question_id, split, retrieved_chunk_ids,
                                             answer, verdicts)
                   VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                [r["run_id"], q.question_id, split_of[q.question_id],
                 q.answer["retrieved_chunk_ids"], json.dumps(q.answer), json.dumps(q.verdicts)],
            )  # fmt: skip
    conn.commit()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out
