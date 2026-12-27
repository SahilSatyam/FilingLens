"""Registry operations: register, tag-eval, promote, smoke, rollback, show. [R53-R56]

python -m filinglens.llmops.registry_cli register
python -m filinglens.llmops.registry_cli tag-eval --version 1 --metrics eval/out/metrics.json
python -m filinglens.llmops.registry_cli promote --version 1 --alias staging
python -m filinglens.llmops.registry_cli smoke --version 1
python -m filinglens.llmops.registry_cli promote --version 1 --alias production
python -m filinglens.llmops.registry_cli rollback
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import typer

from filinglens.llmops import registry as reg

app = typer.Typer(add_completion=False, no_args_is_help=True)
SMOKE_MIN_HIT_RATE = 0.60
SMOKE_QUERIES = [
    "What are the main risk factors the company describes?",
    "How much did net sales change compared with the prior year?",
    "What does the company say about liquidity and capital resources?",
]


def _dataset_hash() -> str:
    from filinglens.db import connect
    from filinglens.eval.golden import dataset_hash
    from filinglens.eval.retrieval_eval import DATASET, text_hashes

    return dataset_hash(DATASET, text_hashes(connect()))


@app.command("register")
def register_cmd(config: Path = typer.Option(Path("eval/retrieval_config.json"))) -> None:
    from filinglens.embedding import get_query_embedder
    from filinglens.eval.retrieval_eval import RetrievalConfig
    from filinglens.llmops.prompts import ANSWER, JUDGE, load_prompt
    from filinglens.retrieval.rerank import get_reranker

    cfg = RetrievalConfig.model_validate_json(config.read_text("utf-8"))
    prompts = {n: load_prompt(n)[1] for n in (ANSWER, JUDGE)}
    art = reg.build_artifact(cfg, get_query_embedder().model_id, get_reranker().model_id, prompts)
    typer.echo(f"registered version {reg.register(art)}")


@app.command("tag-eval")
def tag_eval_cmd(
    version: int = typer.Option(...),
    metrics: Path = typer.Option(Path("eval/out/metrics.json")),
    baseline: Path = typer.Option(Path("metrics.baseline.json")),
) -> None:
    """Tag the version from the Tier A run that evaluated it (gate result decides)."""
    from filinglens.eval.gate import gate_files

    cur = json.loads(metrics.read_text("utf-8"))
    if cur["tier"] != "A":
        raise typer.BadParameter("tag from a Tier A run")
    art = reg._artifact_of(reg.client(), version)
    if art is None or reg.retriever_version_of(art) != cur.get("retriever_version"):
        typer.echo(
            f"REFUSED: run {cur['run_id']} evaluated {cur.get('retriever_version')}, "
            f"not version {version}'s config"
        )
        sys.exit(1)
    res = gate_files(metrics, baseline)
    reg.tag_eval(version, res.exit_code == 0, cur["run_id"], cur["dataset_hash"])
    typer.echo(f"version {version}: eval_status={'passed' if res.exit_code == 0 else 'failed'} "
               f"(gate exit {res.exit_code}, run {cur['run_id']})")  # fmt: skip


@app.command("promote")
def promote_cmd(version: int = typer.Option(...), alias: str = typer.Option(...)) -> None:
    try:
        reg.promote(version, alias, _dataset_hash())
    except reg.RegistryError as e:
        typer.echo(f"REFUSED: {e}")
        sys.exit(1)
    typer.echo(f"alias {alias} -> version {version}")


@app.command("smoke")
def smoke_cmd(version: int = typer.Option(...)) -> None:
    """Smoke test with that version's config: full top-k for 3 queries, and dev hit@10 >= 0.60."""
    from filinglens.db import connect
    from filinglens.embedding import get_query_embedder
    from filinglens.retrieval.rerank import get_reranker
    from filinglens.retrieval.search import Filters
    from filinglens.retrieval.service import retrieve

    c = reg.client()
    import mlflow

    mv = c.get_model_version(reg.MODEL, str(version))
    local = mlflow.artifacts.download_artifacts(artifact_uri=f"{mv.source}/config.json")
    art = reg.RetrieverArtifact.model_validate_json(Path(local).read_text("utf-8"))
    cfg, conn, emb, rr = art.retrieval, connect(), get_query_embedder(), get_reranker()
    ok = True
    for q in SMOKE_QUERIES:
        res = retrieve(conn, emb, rr if cfg.rerank else None, q, Filters(), top_k=8,
                       rerank_n=cfg.rerank_n, params=cfg.search_params())  # fmt: skip
        got = len(res.chunks)
        typer.echo(f"smoke: {got} chunks, {res.timings_ms.get('total')} ms: {q[:50]}")
        ok &= got == 8
    # Quality: dev questions only, hit@10 share must reach the owner's 0.60 recall floor.
    from filinglens.eval.golden import approved, load_dataset
    from filinglens.eval.retrieval_eval import DATASET, evaluate

    rep = evaluate(conn, emb, rr, approved(load_dataset(DATASET), "dev"), cfg, "dev")
    hits, n = rep.counts["hit_at_10"], rep.n_questions
    typer.echo(f"smoke quality: dev hit@10 {hits}/{n} (needs >= 0.60)")
    ok &= n > 0 and hits / n >= SMOKE_MIN_HIT_RATE
    c.set_model_version_tag(reg.MODEL, str(version), "smoke_status", "passed" if ok else "failed")
    typer.echo(f"version {version}: smoke_status={'passed' if ok else 'failed'}")
    sys.exit(0 if ok else 1)


@app.command("rollback")
def rollback_cmd() -> None:
    try:
        v = reg.rollback()
    except reg.RegistryError as e:
        typer.echo(f"REFUSED: {e}")
        sys.exit(1)
    typer.echo(f"production -> version {v}")


@app.command("show")
def show_cmd() -> None:
    c = reg.client()
    typer.echo(f"aliases: {dict(c.get_registered_model(reg.MODEL).aliases)}")
    for v in c.search_model_versions(f"name='{reg.MODEL}'"):
        typer.echo(f"v{v.version} tags={dict(v.tags)}")


if __name__ == "__main__":
    app()
