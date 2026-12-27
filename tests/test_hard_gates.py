"""Hard gates on real retrieval: an unanswerable question answered with a figure fails. [R45]"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from filinglens.agents.graph import Pipeline
from filinglens.db import connect
from filinglens.embedding import get_query_embedder
from filinglens.eval.e2e_eval import chunk_texts
from filinglens.eval.fixture import load_fixture
from filinglens.eval.gate import EXIT_HARD, Baseline, evaluate_gate
from filinglens.eval.golden import approved, load_dataset
from filinglens.eval.runner import check_answer
from filinglens.llmops.client import LLMResult
from filinglens.retrieval.rerank import get_reranker
from filinglens.schemas import DiligenceAnswer, DiligenceQuery
from filinglens.verify import numbers

BASE = Baseline(
    run_id="r", tier="A", dataset_hash="h", git_sha="g", created="2026-12-25",
    metrics={"recall_at_10": 0.7}, floors={},
)  # fmt: skip


class HallucinatingClient:
    """Answers any question with a real figure copied from a context block, quoted verbatim.
    Every citation check passes, so only the hard gate can catch it."""

    def chat_json(self, **kw: Any) -> LLMResult:
        user: str = kw["user"]
        heads = list(re.finditer(r"\[chunk_id=(\d+)\] (\w+) FY(\d{4}) \|[^\n]*\n", user))
        assert heads, "no context block in the prompt"
        for i, h in enumerate(heads):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(user)
            body_text = user[h.end() : end]
            m = re.search(r"[^\n]{0,40}\d{3}[^\n]{0,40}", body_text)
            figs = sorted(numbers(m[0], keep_years=False), key=len) if m else []
            if m and figs and len(m[0].strip()) >= 10:
                cid, ticker, year, quote, fig = int(h[1]), h[2], int(h[3]), m[0].strip(), figs[-1]
                break
        else:
            raise AssertionError("no block with a figure")
        body = {
            "status": "answered",
            "summary": f"The figure is {fig}.",
            "claims": [{
                "text": f"The figure is {fig}.",
                "citations": [{"chunk_id": cid, "ticker": ticker, "filing_year": year,
                               "quote": quote}],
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
    pipe = Pipeline(HallucinatingClient(), get_query_embedder(), get_reranker())  # type: ignore[arg-type]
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


def test_has_figures_words_and_labels() -> None:
    from filinglens.eval.e2e_eval import has_figures

    def a(text: str) -> DiligenceAnswer:
        return DiligenceAnswer(
            status="not_disclosed", summary=text, claims=[], retrieved_chunk_ids=[],
            retriever_version="r", prompt_version="p", trace_id="t", latency_ms={},
        )  # fmt: skip

    assert has_figures(a("Revenue was 12 million."))
    assert has_figures(a("Revenue was twelve million dollars."))
    assert has_figures(a("Margin rose by five percent."))
    assert not has_figures(a("Item 1A does not name the wholesaler for FY2025."))
    assert not has_figures(a("The 2025 filing does not disclose this."))
