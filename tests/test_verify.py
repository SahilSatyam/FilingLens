"""Verifier and schema unit tests. [R30-R33, R59]"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from filinglens.retrieval.service import RetrievedChunk
from filinglens.schemas import (
    Citation,
    Claim,
    DiligenceAnswer,
    DiligenceQuery,
    ModelCitation,
    ModelClaim,
    ModelOutput,
)
from filinglens.verify import normalize, verify

TEXT = "Net sales were $391.0 billion in fiscal 2025.\nThe Company\u2019s margin was 46.2%."


def chunk(cid: int = 1, ticker: str = "AAPL", year: int = 2025, text: str = TEXT) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=cid, ticker=ticker, fiscal_year=year, accession="A", item="7",
        heading_path=["Item 7", "Results"], text=text, start_char=0, end_char=len(text),
        rrf=0.1, rerank_score=1.0,
    )  # fmt: skip


def out(*claims: ModelClaim, status: str = "answered") -> ModelOutput:
    return ModelOutput(status=status, summary="s", claims=list(claims))  # type: ignore[arg-type]


def mc(quote: str, cid: int = 1, ticker: str = "AAPL", year: int = 2025) -> ModelClaim:
    return ModelClaim(
        text="Net sales were $391.0 billion.",
        citations=[ModelCitation(chunk_id=cid, ticker=ticker, filing_year=year, quote=quote)],
    )


CH = {1: chunk()}


def test_valid_claim_is_kept_with_section() -> None:
    v = verify(out(mc("Net sales were $391.0 billion in fiscal 2025.")), CH)
    assert v.status == "answered" and len(v.claims) == 1
    assert v.claims[0].citations[0].section == "Item 7 > Results"


def test_quote_matches_across_whitespace_and_curly_quotes() -> None:
    q = "The Company's margin   was 46.2%."  # straight apostrophe, extra spaces
    assert verify(out(mc(q)), CH).status == "answered"
    assert normalize("a\u00a0b\n c") == "a b c"


def test_missing_chunk_id_drops_claim() -> None:
    v = verify(out(mc("Net sales were $391.0 billion in fiscal 2025.", cid=99)), CH)
    assert v.status == "refused" and v.reason == "no_verified_claims"
    assert "not in retrieved set" in v.dropped[0]


def test_non_verbatim_quote_drops_claim() -> None:
    v = verify(out(mc("Net sales were $400.0 billion in fiscal 2025.")), CH)
    assert v.status == "refused" and "not verbatim" in v.dropped[0]


def test_wrong_year_or_ticker_drops_claim() -> None:
    q = "Net sales were $391.0 billion in fiscal 2025."
    assert "mismatch" in verify(out(mc(q, year=2024)), CH).dropped[0]
    assert "mismatch" in verify(out(mc(q, ticker="MSFT")), CH).dropped[0]


def test_one_bad_claim_is_dropped_good_one_kept() -> None:
    good = mc("Net sales were $391.0 billion in fiscal 2025.")
    bad = mc("this quote was never in the chunk text")
    v = verify(out(bad, good), CH)
    assert v.status == "answered" and len(v.claims) == 1 and len(v.dropped) == 1


def test_all_claims_dropped_is_refused() -> None:
    v = verify(out(mc("nothing like this appears anywhere")), CH)
    assert v.status == "refused" and v.claims == []


def test_empty_retrieval_is_not_disclosed() -> None:
    v = verify(out(mc("Net sales were $391.0 billion in fiscal 2025.")), {})
    assert v.status == "not_disclosed" and v.summary is None and v.claims == []
    assert v.reason == "empty_retrieval"


def test_model_not_disclosed_has_no_summary_or_claims() -> None:
    v = verify(ModelOutput(status="not_disclosed", summary="about $5 billion"), CH)
    assert v.status == "not_disclosed" and v.summary is None and v.claims == []


def test_summary_with_unsupported_number_is_replaced() -> None:
    o = ModelOutput(
        status="answered",
        summary="Net sales were $999 billion.",
        claims=[mc("Net sales were $391.0 billion in fiscal 2025.")],
    )
    v = verify(o, CH)
    assert v.summary is not None and "999" not in v.summary


def test_extra_field_rejected() -> None:
    with pytest.raises(ValidationError):
        DiligenceQuery.model_validate({"question": "what were the sales?", "bogus": 1})
    with pytest.raises(ValidationError):
        ModelOutput.model_validate({"status": "answered", "extra": 1})


def test_empty_citations_rejected() -> None:
    with pytest.raises(ValidationError):
        Claim(text="x", citations=[])
    cit = Citation(ticker="A", filing_year=2025, section="s", chunk_id=1, quote="0123456789")
    assert Claim(text="x", citations=[cit]).citations[0].chunk_id == 1


def test_query_bounds() -> None:
    with pytest.raises(ValidationError):
        DiligenceQuery(question="short")
    with pytest.raises(ValidationError):
        DiligenceQuery(question="a long enough question", top_k=21)


def test_answer_schema_roundtrip() -> None:
    a = DiligenceAnswer(
        status="not_disclosed", summary=None, claims=[], retrieved_chunk_ids=[],
        retriever_version="r", prompt_version="p", trace_id="t", latency_ms={},
    )  # fmt: skip
    assert DiligenceAnswer.model_validate_json(a.model_dump_json()) == a
