"""End-to-end eval: question -> pipeline -> verifier -> judge. [R41, R42, R45, R46]

    python -m filinglens.eval.e2e_eval run --split dev

Cassettes are recorded under eval/cassettes (record mode: reuse when present, else call live).
Groundedness comes from the judge. It does not gate until judge calibration is approved (R43).
"""

from __future__ import annotations

import json
import re
import statistics
from pathlib import Path
from typing import Any

import psycopg
import typer
from pydantic import BaseModel, ConfigDict

from filinglens.agents.graph import Pipeline
from filinglens.config import get_settings
from filinglens.db import connect
from filinglens.eval import metrics as m
from filinglens.eval.golden import Question, approved, dataset_hash, load_dataset
from filinglens.eval.judge import JudgeResult, groundedness, judge_claim
from filinglens.eval.retrieval_eval import DATASET, _git_sha, pct, text_hashes
from filinglens.llmops.client import LLMClient
from filinglens.schemas import DiligenceAnswer, DiligenceQuery

app = typer.Typer(add_completion=False)
_FIGURE = re.compile(
    r"\d|\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|"
    r"thirty|forty|fifty|hundred|thousand|million|billion|trillion|percent|half|dozen)\b",
    re.IGNORECASE,
)
_LABEL = re.compile(
    r"\b(?:Item|Note|Part)\s+\d+[A-Z]?\b|\b(?:FY\s?)?(?:19|20)\d\d\b", re.IGNORECASE
)


class QResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    question_id: str
    type: str
    status: str
    reason: str | None
    n_claims: int
    cited_chunks: int
    cited_chunks_on_gold: int
    verdicts: list[str]
    quote_failed: int
    abstained_clean: bool | None  # unanswerable only
    latency_ms: dict[str, int]
    answer: dict[str, Any]


def chunk_texts(conn: psycopg.Connection, ids: list[int]) -> dict[int, tuple[str, str, int, int]]:
    rows = conn.execute(
        """SELECT c.chunk_id, c.text, f.accession, c.start_char, c.end_char
           FROM chunks c JOIN filings f USING (filing_id) WHERE c.chunk_id = ANY(%s)""",
        [ids],
    ).fetchall()
    return {r[0]: (r[1], r[2], r[3], r[4]) for r in rows}


def has_figures(a: DiligenceAnswer) -> bool:
    text = " ".join([a.summary or ""] + [c.text for c in a.claims])
    """Any figure in the answer text: digits or number words. Item labels and years are not
    figures (a not_disclosed answer may name the Item or year it searched)."""
    return bool(_FIGURE.search(_LABEL.sub(" ", text)))


def score_question(
    q: Question, a: DiligenceAnswer, conn: psycopg.Connection, client: LLMClient, run_id: str | None
) -> QResult:
    gold = [m.Span(accession=g.accession, start=g.start, end=g.end) for g in q.gold]
    ids = sorted({ct.chunk_id for c in a.claims for ct in c.citations})
    info = chunk_texts(conn, ids) if ids else {}
    on_gold = 0
    for cid in ids:
        _, acc, s, e = info[cid]
        on_gold += any(m.is_hit(m.Span(accession=acc, start=s, end=e), g) for g in gold)
    verdicts: list[str] = []
    qfail = 0
    for c in a.claims:
        ctx = "\n\n".join(info[ct.chunk_id][0] for ct in c.citations)
        r: JudgeResult = judge_claim(client, c.text, ctx, a.trace_id, run_id)
        verdicts.append(r.verdict)
        qfail += r.quote_failed
    clean = None
    if q.type == "unanswerable":
        clean = a.status == "not_disclosed" and not has_figures(a)
    return QResult(
        question_id=q.id,
        type=q.type,
        status=a.status,
        reason=a.reason,
        n_claims=len(a.claims),
        cited_chunks=len(ids),
        cited_chunks_on_gold=on_gold,
        verdicts=verdicts,
        quote_failed=qfail,
        abstained_clean=clean,
        latency_ms=a.latency_ms,
        answer=a.model_dump(mode="json"),
    )


def aggregate(rs: list[QResult]) -> dict[str, float]:
    ans = [r for r in rs if r.type != "unanswerable"]
    un = [r for r in rs if r.type == "unanswerable"]
    verdicts = [v for r in ans for v in r.verdicts]
    cited = sum(r.cited_chunks for r in ans)
    tot = [float(sum(r.latency_ms.values())) for r in rs]
    return {
        "n_answerable": float(len(ans)),
        "n_unanswerable": float(len(un)),
        "answered": float(sum(r.status == "answered" for r in ans)),
        "refused": float(sum(r.status == "refused" for r in ans)),
        "wrongly_not_disclosed": float(sum(r.status == "not_disclosed" for r in ans)),
        "claims": float(len(verdicts)),
        "claims_supported": float(sum(v == "supported" for v in verdicts)),
        "groundedness": groundedness(verdicts),  # type: ignore[arg-type]
        "citation_precision": (sum(r.cited_chunks_on_gold for r in ans) / cited) if cited else 0.0,
        "cited_chunks": float(cited),
        "abstention_clean": float(sum(bool(r.abstained_clean) for r in un)),
        "abstention_rate": (sum(bool(r.abstained_clean) for r in un) / len(un)) if un else 0.0,
        "judge_quote_failed": float(sum(r.quote_failed for r in rs)),
        "latency_total_p50_ms": statistics.median(tot) if tot else 0.0,
        "latency_total_p95_ms": pct(tot, 0.95),
    }


@app.command()
def run(
    split: str = typer.Option("dev"),
    mode: str = typer.Option("record"),
    name: str = typer.Option("e2e"),
) -> None:
    import mlflow

    from filinglens.embedding import get_query_embedder
    from filinglens.retrieval.rerank import get_reranker

    s = get_settings()
    conn = connect()
    qs = approved(load_dataset(DATASET), "dev" if split == "dev" else "test")
    client = LLMClient(mode=mode)  # type: ignore[arg-type]
    emb, rr = get_query_embedder(), get_reranker()
    pipe = Pipeline(client, emb, rr)
    mlflow.set_tracking_uri(s.mlflow_tracking_uri)
    mlflow.set_experiment("filinglens-e2e")
    with mlflow.start_run(run_name=name) as run_:
        rid = run_.info.run_id
        results: list[QResult] = []
        for q in qs:
            a = pipe.run(DiligenceQuery(question=q.question), run_id=rid)
            results.append(score_question(q, a, conn, client, rid))
            typer.echo(f"{q.id} {q.type}: {a.status} claims={len(a.claims)} {a.reason or ''}")
        agg = aggregate(results)
        dhash = dataset_hash(DATASET, text_hashes(conn))
        mlflow.log_params(
            {
                "split": split, "dataset_hash": dhash, "git_sha": _git_sha(), "seed": s.seed,
                "retriever_version": pipe.retriever_version, "prompt_version": pipe.prompt_version,
                "generator": s.generator_model, "judge": s.judge_model, "llm_mode": mode,
            }
        )  # fmt: skip
        mlflow.log_metrics(agg)
        mlflow.log_dict(
            {"results": [r.model_dump(mode="json") for r in results]}, "per_question.json"
        )
        llm_metrics, llm_rows = client.mlflow_summary(rid)  # every LLM call of this run [R36]
        mlflow.log_metrics(llm_metrics)
        mlflow.log_dict({"calls": llm_rows}, "llm_calls.json")
    conn.execute(
        """INSERT INTO eval_runs (run_id, tier, dataset_hash, retriever_version, git_sha, seed,
                                  metrics, passed)
           VALUES (%s,'B',%s,%s,%s,%s,%s,true) ON CONFLICT (run_id) DO NOTHING""",
        [rid, dhash, pipe.retriever_version, _git_sha(), s.seed,
         json.dumps({"split": split, "kind": "e2e", "gated": False, **agg})],
    )  # fmt: skip
    for r in results:
        conn.execute(
            """INSERT INTO eval_results (run_id, question_id, split, retrieved_chunk_ids, answer,
                                         verdicts)
               VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            [rid, r.question_id, split, r.answer["retrieved_chunk_ids"], json.dumps(r.answer),
             json.dumps(r.verdicts)],
        )  # fmt: skip
    conn.commit()
    Path("docs/reports").mkdir(parents=True, exist_ok=True)
    typer.echo(json.dumps({"run_id": rid, **agg}, indent=1))


if __name__ == "__main__":
    app()
