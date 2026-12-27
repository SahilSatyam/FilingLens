"""Retrieval-only evaluation (no LLM). Logs to MLflow and `eval_runs`. [R40, R41, R44, R51]

    python -m filinglens.eval.retrieval_eval run  --split dev  --config eval/retrieval_config.json
    python -m filinglens.eval.retrieval_eval tune                      # dev only, grid in code
    python -m filinglens.eval.retrieval_eval run  --split test --config ... --frozen   # once

Unanswerable questions have no gold span and are not scored here (abstention is M3).
"""

from __future__ import annotations

import json
import statistics
import subprocess
from pathlib import Path
from typing import Any, Literal

import psycopg
import typer
from pydantic import BaseModel, ConfigDict

from filinglens.config import get_settings
from filinglens.db import connect
from filinglens.eval import metrics as m
from filinglens.eval.golden import Question, approved, dataset_hash, load_dataset
from filinglens.logging import get_logger
from filinglens.retrieval.search import Filters, SearchParams
from filinglens.retrieval.service import QueryEmbedder, TextScorer, retrieve

log = get_logger(__name__)
app = typer.Typer(add_completion=False)
DATASET = Path("eval/golden/v1.jsonl")
DEFAULT_CONFIG = Path("eval/retrieval_config.json")


class RetrievalConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ef_search: int = 100
    candidates: int = 50
    w_dense: float = 1.0
    w_lex: float = 0.7
    lexical_mode: Literal["websearch", "or"] = "websearch"
    rerank: bool = True
    rerank_n: int = 40
    reranker: str = "minilm-l6"
    top_k: int = 10

    def search_params(self) -> SearchParams:
        return SearchParams(
            ef_search=self.ef_search,
            candidates=self.candidates,
            w_dense=self.w_dense,
            w_lex=self.w_lex,
            lexical_mode=self.lexical_mode,
        )


class QuestionResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    question_id: str
    split: str
    chunk_ids: list[int]
    hit_at_5: bool
    hit_at_10: bool
    recall_at_5: float
    recall_at_10: float
    precision_at_5: float
    precision_at_10: float
    ndcg_at_10: float
    reciprocal_rank: float
    timings_ms: dict[str, float]


class Report(BaseModel):
    model_config = ConfigDict(frozen=True)

    split: str
    n_questions: int
    metrics: dict[str, float]
    counts: dict[str, int]
    latency_ms: dict[str, dict[str, float]]
    results: list[QuestionResult]


def pct(xs: list[float], q: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    i = min(len(s) - 1, max(0, round(q * (len(s) - 1))))
    return s[i]


def evaluate(
    conn: psycopg.Connection,
    embedder: QueryEmbedder,
    scorer: TextScorer | None,
    questions: list[Question],
    cfg: RetrievalConfig,
    split: str,
) -> Report:
    scored = [q for q in questions if q.gold]
    results: list[QuestionResult] = []
    for q in scored:
        res = retrieve(
            conn,
            embedder,
            scorer if cfg.rerank else None,
            q.question,
            Filters(),
            top_k=cfg.top_k,
            rerank_n=cfg.rerank_n,
            params=cfg.search_params(),
        )
        ret = [
            m.Span(accession=c.accession, start=c.start_char, end=c.end_char) for c in res.chunks
        ]
        gold = [m.Span(accession=g.accession, start=g.start, end=g.end) for g in q.gold]
        results.append(
            QuestionResult(
                question_id=q.id,
                split=q.split,
                chunk_ids=[c.chunk_id for c in res.chunks],
                hit_at_5=m.hit_at_k(ret, gold, 5),
                hit_at_10=m.hit_at_k(ret, gold, 10),
                recall_at_5=m.recall_at_k(ret, gold, 5),
                recall_at_10=m.recall_at_k(ret, gold, 10),
                precision_at_5=m.precision_at_k(ret, gold, 5),
                precision_at_10=m.precision_at_k(ret, gold, 10),
                ndcg_at_10=m.ndcg_at_k(ret, gold, 10),
                reciprocal_rank=m.reciprocal_rank(ret, gold),
                timings_ms=res.timings_ms,
            )
        )
    stages = ["embed", "sql", "rerank", "total"]
    lat = {
        s: {
            "p50": round(statistics.median([r.timings_ms[s] for r in results]), 2),
            "p95": round(pct([r.timings_ms[s] for r in results], 0.95), 2),
        }
        for s in stages
        if results
    }
    return Report(
        split=split,
        n_questions=len(results),
        metrics={
            "recall_at_5": m.mean([r.recall_at_5 for r in results]),
            "recall_at_10": m.mean([r.recall_at_10 for r in results]),
            "mrr": m.mean([r.reciprocal_rank for r in results]),
            "precision_at_5": m.mean([r.precision_at_5 for r in results]),
            "precision_at_10": m.mean([r.precision_at_10 for r in results]),
            "ndcg_at_10": m.mean([r.ndcg_at_10 for r in results]),
        },
        counts={
            "n_questions": len(results),
            "hit_at_5": sum(r.hit_at_5 for r in results),
            "hit_at_10": sum(r.hit_at_10 for r in results),
        },
        latency_ms=lat,
        results=results,
    )


def _git_sha() -> str:
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--", "src", "eval"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        return sha + ("-dirty" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def text_hashes(conn: psycopg.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT accession, text_sha256 FROM filings").fetchall()
    return {r[0]: r[1] for r in rows}


def log_run(
    conn: psycopg.Connection,
    report: Report,
    cfg: RetrievalConfig,
    models: dict[str, str],
    run_name: str,
    tags: dict[str, str] | None = None,
) -> str:
    """Log to MLflow, then mirror into eval_runs and eval_results. Returns the run id."""
    import mlflow

    s = get_settings()
    mlflow.set_tracking_uri(s.mlflow_tracking_uri)
    mlflow.set_experiment("filinglens-retrieval")
    dhash = dataset_hash(DATASET, text_hashes(conn))
    sha = _git_sha()
    version = "r-" + _short_hash({**cfg.model_dump(), **models})
    with mlflow.start_run(run_name=run_name) as run:
        mlflow.log_params({f"cfg.{k}": v for k, v in cfg.model_dump().items()})
        mlflow.log_params(
            {
                "split": report.split,
                "dataset_hash": dhash,
                "git_sha": sha,
                "seed": s.seed,
                "retriever_version": version,
                **{f"model.{k}": v for k, v in models.items()},
            }
        )
        mlflow.log_metrics(report.metrics)
        mlflow.log_metrics({f"count.{k}": float(v) for k, v in report.counts.items()})
        for stage, d in report.latency_ms.items():
            mlflow.log_metrics(
                {f"latency_{stage}_p50_ms": d["p50"], f"latency_{stage}_p95_ms": d["p95"]}
            )
        if tags:
            mlflow.set_tags(tags)
        mlflow.log_dict(report.model_dump(mode="json"), "per_question.json")
        run_id: str = run.info.run_id
    payload = {**report.metrics, **{k: float(v) for k, v in report.counts.items()}}
    conn.execute(
        """INSERT INTO eval_runs (run_id, tier, dataset_hash, retriever_version, git_sha, seed,
                                  metrics, passed)
           VALUES (%s, 'B', %s, %s, %s, %s, %s, true) ON CONFLICT (run_id) DO NOTHING""",
        [
            run_id,
            dhash,
            version,
            sha,
            s.seed,
            json.dumps({"split": report.split, "gated": False, **payload}),
        ],
    )
    for r in report.results:
        conn.execute(
            """INSERT INTO eval_results (run_id, question_id, split, retrieved_chunk_ids,
                                         hit_at_5, hit_at_10, reciprocal_rank)
               VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            [
                run_id,
                r.question_id,
                r.split,
                r.chunk_ids,
                r.hit_at_5,
                r.hit_at_10,
                r.reciprocal_rank,
            ],
        )
    conn.commit()
    return run_id


def _short_hash(obj: dict[str, Any]) -> str:
    import hashlib

    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:10]


def _models(embedder: Any, scorer: Any | None) -> dict[str, str]:
    out = {"embedder": embedder.model_id}
    if scorer is not None:
        out["reranker"] = scorer.model_id
    return out


def _setup(rerank: bool, reranker_name: str = "minilm-l6") -> tuple[Any, Any | None]:
    from filinglens.embedding import get_query_embedder
    from filinglens.retrieval.rerank import get_reranker

    emb = get_query_embedder()
    return emb, (get_reranker() if rerank else None)


def _warm(conn: psycopg.Connection, emb: Any, scorer: Any | None, cfg: RetrievalConfig) -> None:
    for _ in range(2):  # the first calls pay model and cache warm-up; not measured
        retrieve(
            conn,
            emb,
            scorer if cfg.rerank else None,
            "warm up query about revenue",
            Filters(),
            top_k=cfg.top_k,
            rerank_n=cfg.rerank_n,
            params=cfg.search_params(),
        )


@app.command()
def run(
    split: str = typer.Option("dev"),
    config: Path = typer.Option(DEFAULT_CONFIG),
    frozen: bool = typer.Option(False, help="required for the test split"),
    name: str = typer.Option(""),
    force: bool = typer.Option(False, help="allow a second test-split run"),
) -> None:
    if split == "test" and not frozen:
        raise typer.BadParameter("the test split needs --frozen (config chosen on dev)")
    cfg = RetrievalConfig.model_validate_json(config.read_text())
    conn = connect()
    if split == "test" and not force:
        n = conn.execute(
            "SELECT count(*) FROM eval_runs WHERE metrics->>'split' = 'test' AND dataset_hash = %s",
            [dataset_hash(DATASET, text_hashes(conn))],
        ).fetchone()
        if n and n[0] > 0:
            raise typer.BadParameter("a test run already exists for this dataset; use --force")
    qs = approved(load_dataset(DATASET), "dev" if split == "dev" else "test")
    emb, scorer = _setup(cfg.rerank)
    _warm(conn, emb, scorer, cfg)
    rep = evaluate(conn, emb, scorer, qs, cfg, split)
    rid = log_run(conn, rep, cfg, _models(emb, scorer), name or f"{split}-final")
    typer.echo(json.dumps({"run_id": rid, **rep.model_dump(exclude={"results"})}, indent=1))


GRID: list[tuple[str, dict[str, Any]]] = [
    ("base", {}),
    ("no-rerank", {"rerank": False}),
    ("rerank_n=30", {"rerank_n": 30}),
    ("rerank_n=50", {"rerank_n": 50}),
    ("w_lex=0", {"w_lex": 0.0}),
    ("w_lex=0.35", {"w_lex": 0.35}),
    ("w_lex=1.0", {"w_lex": 1.0}),
    ("cand=30", {"candidates": 30}),
    ("cand=100", {"candidates": 100}),
    ("ef=40", {"ef_search": 40}),
    ("ef=200", {"ef_search": 200}),
    ("lex=or", {"lexical_mode": "or"}),
    ("lex=or,w_lex=0.35", {"lexical_mode": "or", "w_lex": 0.35}),
    ("lex=or,no-rerank", {"lexical_mode": "or", "rerank": False}),
]


@app.command()
def tune(out: Path = typer.Option(Path("docs/reports/m2_tuning.md"))) -> None:
    """Dev split only. Selection rule fixed in advance: highest MRR, then Recall@10, then the
    earlier row in GRID (simpler change)."""
    conn = connect()
    qs = approved(load_dataset(DATASET), "dev")
    emb, scorer = _setup(True)
    rows: list[tuple[str, RetrievalConfig, Report, str]] = []
    for label, delta in GRID:
        cfg = RetrievalConfig(**delta)
        _warm(conn, emb, scorer, cfg)
        rep = evaluate(conn, emb, scorer, qs, cfg, "dev")
        rid = log_run(
            conn,
            rep,
            cfg,
            _models(emb, scorer if cfg.rerank else None),
            f"tune {label}",
            {"phase": "tune"},
        )
        rows.append((label, cfg, rep, rid))
        typer.echo(f"{label}: MRR={rep.metrics['mrr']:.3f} R@10={rep.metrics['recall_at_10']:.3f}")
    best = max(
        range(len(rows)),
        key=lambda i: (
            round(rows[i][2].metrics["mrr"], 6),
            round(rows[i][2].metrics["recall_at_10"], 6),
            -i,
        ),
    )
    lines = [
        "# M2 tuning on the dev split",
        "",
        f"Dev answerable questions: {rows[0][2].n_questions}. One question is "
        f"{100 / rows[0][2].n_questions:.1f} points of recall, so small gaps are noise.",
        "Selection rule (set before the run): highest MRR, then Recall@10, then the earlier row.",
        "",
        "| Config | R@5 | R@10 | MRR | nDCG@10 | hit@5 | hit@10 | p50 ms | p95 ms | MLflow run |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, (label, _, rep, rid) in enumerate(rows):
        mk = rep.metrics
        tot = rep.latency_ms["total"]
        star = " **(selected)**" if i == best else ""
        lines.append(
            f"| {label}{star} | {mk['recall_at_5']:.3f} | {mk['recall_at_10']:.3f} | "
            f"{mk['mrr']:.3f} | {mk['ndcg_at_10']:.3f} | {rep.counts['hit_at_5']} | "
            f"{rep.counts['hit_at_10']} | {tot['p50']} | {tot['p95']} | `{rid}` |"
        )
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    DEFAULT_CONFIG.write_text(rows[best][1].model_dump_json(indent=1) + "\n", encoding="utf-8")
    typer.echo(f"selected: {rows[best][0]} -> {DEFAULT_CONFIG}")


if __name__ == "__main__":
    app()
