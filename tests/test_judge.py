"""Judge logic with a stub client: quote verification, downgrade, scoring, agreement."""

from __future__ import annotations

from typing import Any

import pytest

from filinglens.eval.judge import agreement, groundedness, judge_claim
from filinglens.llmops.client import LLMResult

SUPPORTED = (
    '{"verdict":"supported","evidence_quote":"Net sales were $391.0 billion in fiscal 2025."}'
)
CTX = "Net sales were $391.0 billion in fiscal 2025. Margin was 46.2%."


class Stub:
    def __init__(self, *replies: str) -> None:
        self.replies, self.n = list(replies), 0

    def chat_json(self, **kw: Any) -> LLMResult:
        r = self.replies[min(self.n, len(self.replies) - 1)]
        self.n += 1
        return LLMResult(content=r, model="m", tokens_in=1, tokens_out=1, latency_ms=1,
                         status="ok", cassette_key="k")  # fmt: skip


def j(stub: Stub) -> Any:
    return judge_claim(stub, "Net sales were $391.0 billion.", CTX, "t")  # type: ignore[arg-type]


def test_supported_with_verified_quote() -> None:
    r = j(Stub(SUPPORTED))
    assert r.verdict == "supported" and not r.quote_failed


def test_unverifiable_quote_is_downgraded() -> None:
    r = j(Stub('{"verdict":"supported","evidence_quote":"Net sales were $500 billion."}'))
    assert r.verdict == "not_in_context" and r.quote_failed


def test_not_in_context_and_contradicted() -> None:
    assert j(Stub('{"verdict":"not_in_context","evidence_quote":null}')).verdict == "not_in_context"
    r = j(Stub('{"verdict":"contradicted","evidence_quote":"Margin was 46.2%."}'))
    assert r.verdict == "contradicted"


def test_bad_json_twice_is_parse_failed() -> None:
    r = j(Stub("nope", "still nope"))
    assert r.parse_failed and r.verdict == "not_in_context"


def test_bad_enum_value_is_rejected() -> None:
    assert j(Stub('{"verdict":"maybe","evidence_quote":null}')).parse_failed


def test_groundedness_and_agreement_by_hand() -> None:
    assert groundedness(["supported", "supported", "contradicted", "not_in_context"]) == 0.5
    assert groundedness([]) == 0.0
    pred = ["supported", "supported", "not_in_context", "contradicted"]
    gold = ["supported", "not_in_context", "not_in_context", "contradicted"]
    a = agreement(pred, gold)
    # accuracy 3/4; chance pe = 0.125 + 0.125 + 0.0625 = 0.3125; kappa = 0.4375 / 0.6875
    assert a["accuracy"] == 0.75 and a["kappa"] == pytest.approx(0.636364, abs=1e-5)
    with pytest.raises(ValueError):
        agreement([], [])
