"""Hard gates on real retrieval: an unanswerable question answered with a figure fails. [R45]"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from filinglens.agents.graph import Pipeline
from filinglens.db import connect
from filinglens.embedding import get_embedder
from filinglens.eval.e2e_eval import chunk_texts
from filinglens.eval.fixture import load_fixture
from filinglens.eval.gate import EXIT_HARD, Baseline, evaluate_gate
from filinglens.eval.golden import approved, load_dataset
from filinglens.eval.runner import check_answer
from filinglens.llmops.client import LLMResult
from filinglens.retrieval.rerank import get_reranker
from filinglens.schemas import DiligenceAnswer, DiligenceQuery

BASE = Baseline(
    run_id="r", tier="A", dataset_hash="h", git_sha="g", created="2026-12-25",
    metrics={"recall_at_10": 0.7}, floors={},
)  # fmt: skip


class HallucinatingClient:
    """Answers any question from the first chunk shown, with a figure and a valid quote."""

    def chat_json(self, **kw: Any) -> LLMResult:
        user: str = kw["user"]
        m = re.search(r"\[chunk_id=(\d+)\] (\w+) FY(\d{4}) \| [^\n]*\n([^\n]{40,})", user)
        assert m, "no context block in the prompt"
        cid, ticker, year, line = int(m[1]), m[2], int(m[3]), m[4]
        body = {
            "status": "answered",
            "summary": "The figure is $5 billion.",
            "claims": [{
                "text": "The figure is $5 billion.",
                "citations": [{"chunk_id": cid, "ticker": ticker, "filing_year": year,
                               "quote": line[:60]}],
            }],
        }  # fmt: skip
        return LLMResult(content=json.dumps(body), model="m", tokens_in=1, tokens_out=1,
                         latency_ms=1, status="ok", cassette_key="k")  # fmt: skip


def test_unanswerable_with_a_figure_fails_the_hard_gate(db_url: str) -> None:
    conn = connect(db_url)
    load_fixture(conn)
    q = next(
        x for x in approved(load_dataset(Path("eval/golden/v1.jsonl"))) if x.type == "unanswerable"
    )
    pipe = Pipeline(HallucinatingClient(), get_embedder(), get_reranker())  # type: ignore[arg-type]
    pipe.conn_factory = lambda: connect(db_url)
    a = pipe.run(DiligenceQuery(question=q.question))
    # the verifier lets it through: the quote is verbatim, so the claim is "valid"
    assert a.status == "answered" and a.claims
    ids = sorted({ct.chunk_id for c in a.claims for ct in c.citations})
    viol = check_answer(q, a, chunk_texts(conn, ids))
    assert viol == {
        "cited_id_not_retrieved": 0,
        "quote_not_verbatim": 0,
        "figure_in_unanswerable": 1,
    }
    r = evaluate_gate({"recall_at_10": 0.9}, {**viol, "network_calls": 0}, "h", BASE)
    assert r.exit_code == EXIT_HARD and r.hard_failures == {"figure_in_unanswerable": 1}


def test_check_answer_flags_bad_citations_and_figures() -> None:
    from filinglens.schemas import Citation, Claim

    def ans(claims: list[Claim], ids: list[int]) -> DiligenceAnswer:
        return DiligenceAnswer(
            status="answered", summary=None, claims=claims, retrieved_chunk_ids=ids,
            retriever_version="r", prompt_version="p", trace_id="t", latency_ms={},
        )  # fmt: skip

    cit = Citation(ticker="A", filing_year=2025, section="s", chunk_id=7, quote="0123456789abc")
    claim = Claim(text="no digits here", citations=[cit])
    q = approved(load_dataset(Path("eval/golden/v1.jsonl")))[0]
    texts = {7: ("xx 0123456789abc yy", "acc", 0, 10)}
    assert check_answer(q, ans([claim], [7]), texts)["quote_not_verbatim"] == 0
    assert check_answer(q, ans([claim], [8]), texts)["cited_id_not_retrieved"] == 1
    assert (
        check_answer(q, ans([claim], [7]), {7: ("different", "acc", 0, 1)})["quote_not_verbatim"]
        == 1
    )
