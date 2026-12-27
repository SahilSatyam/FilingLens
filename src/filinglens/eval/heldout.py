"""Held-out evaluation (review finding H1): retrieval and end-to-end on a question set that was
never used to choose or tune anything.

    python -m filinglens.eval.heldout run --dataset eval/golden/heldout_v1.jsonl

The held-out questions are about filings added later with the refresh API (MSFT and NVDA
10-Ks), so neither the retriever config nor the prompts were chosen with them in view. The
current frozen retrieval config and prompts are used as they are. A dataset runs once: a
second run with the same dataset hash is refused without --force, so results cannot be
re-rolled. Draft rows count only with --include-draft, and the run is then tagged
`labels=draft` (the owner has not approved them). The LLM runs live: no cassette is written.
"""

from __future__ import annotations

import json
from pathlib import Path

import typer

from filinglens.agents.graph import Pipeline
from filinglens.config import get_settings
from filinglens.db import connect
from filinglens.eval.e2e_eval import aggregate, score_question
from filinglens.eval.golden import Question, approved, dataset_hash, load_dataset
from filinglens.eval.retrieval_eval import (
    DEFAULT_CONFIG,
    RetrievalConfig,
    _git_sha,
    _setup,
    _warm,
    evaluate,
    text_hashes,
)
from filinglens.llmops.client import LLMClient
from filinglens.schemas import DiligenceQuery

app = typer.Typer(add_completion=False)
DATASET = Path("eval/golden/heldout_v1.jsonl")
EXPERIMENT = "filinglens-heldout"


@app.callback()
def _main() -> None:
    """Held-out evaluation. Use the `run` command."""


def select(qs: list[Question], include_draft: bool) -> list[Question]:
    return list(qs) if include_draft else approved(qs)


@app.command()
def run(
    dataset: Path = typer.Option(DATASET),
    config: Path = typer.Option(DEFAULT_CONFIG),
    include_draft: bool = typer.Option(False, help="score draft rows (tags the run)"),
    force: bool = typer.Option(False, help="allow a second run on the same dataset hash"),
    name: str = typer.Option("heldout"),
) -> None:
    import mlflow

    s = get_settings()
    conn = connect()
    dhash = dataset_hash(dataset, text_hashes(conn))
    mlflow.set_tracking_uri(s.mlflow_tracking_uri)
    exp = mlflow.set_experiment(EXPERIMENT)
    prior = mlflow.search_runs(
        [exp.experiment_id], f"params.dataset_hash = '{dhash}'", output_format="list"
    )
    if prior and not force:
        raise typer.BadParameter(
            f"held-out dataset already evaluated (run {prior[0].info.run_id}); use --force"
        )
    qs = select(load_dataset(dataset), include_draft)
    if not qs:
        raise typer.BadParameter("no questions selected (drafts need --include-draft)")
    cfg = RetrievalConfig.model_validate_json(config.read_text())
    emb, rr = _setup(cfg.rerank)
    _warm(conn, emb, rr, cfg)
    rep = evaluate(conn, emb, rr, qs, cfg, "heldout")
    client = LLMClient(mode="live")
    pipe = Pipeline(client, emb, rr, cfg)
    with mlflow.start_run(run_name=name) as run_:
        rid = run_.info.run_id
        results = []
        for q in qs:
            a = pipe.run(DiligenceQuery(question=q.question), run_id=rid)
            results.append(score_question(q, a, conn, client, rid))
            typer.echo(f"{q.id} {q.type}: {a.status} claims={len(a.claims)} {a.reason or ''}")
        e2e = aggregate(results)
        labels = "draft" if any(q.status == "draft" for q in qs) else "approved"
        mlflow.log_params(
            {
                "dataset": str(dataset), "dataset_hash": dhash, "labels": labels,
                "n_questions": len(qs), "git_sha": _git_sha(), "seed": s.seed,
                "retriever_version": pipe.retriever_version,
                "prompt_version": pipe.prompt_version, "generator": s.generator_model,
                "judge": s.judge_model, "relevance_floor": str(s.relevance_floor),
            }
        )  # fmt: skip
        mlflow.log_metrics({f"retrieval.{k}": v for k, v in rep.metrics.items()})
        mlflow.log_metrics(e2e)
        llm_metrics, llm_rows = client.mlflow_summary(rid)
        mlflow.log_metrics(llm_metrics)
        mlflow.log_dict({"retrieval": rep.model_dump(mode="json"),
                         "e2e": [r.model_dump(mode="json") for r in results]},
                        "per_question.json")  # fmt: skip
        mlflow.log_dict({"calls": llm_rows}, "llm_calls.json")
    out = {"run_id": rid, "labels": labels, "dataset_hash": dhash,
           "retrieval": rep.metrics, "e2e": e2e, "llm": llm_metrics}  # fmt: skip
    typer.echo(json.dumps(out, indent=1))


if __name__ == "__main__":
    app()
