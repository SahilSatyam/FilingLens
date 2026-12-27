"""Graph, API and tool tests with a stub LLM (no network). [R29, R32, R33, R58-R60]"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

import filinglens.agents.graph as graph
from filinglens.agents.graph import Pipeline
from filinglens.agents.tool import make_tool
from filinglens.llmops.client import GatewayDown, LLMResult, LLMUnavailable
from filinglens.retrieval.service import RetrievalResult, RetrievedChunk
from filinglens.schemas import DiligenceAnswer, DiligenceQuery

TEXT = "Net sales were $391.0 billion in fiscal 2025. Margin was 46.2%."
QUOTE = "Net sales were $391.0 billion in fiscal 2025."


class FakeEmb:
    model_id = "fake@1"


class StubClient:
    def __init__(self, replies: list[str] | Exception) -> None:
        self.replies, self.calls = replies, 0

    def chat_json(self, **kw: Any) -> LLMResult:
        self.calls += 1
        if isinstance(self.replies, Exception):
            raise self.replies
        body = self.replies[min(self.calls - 1, len(self.replies) - 1)]
        return LLMResult(content=body, model="m", tokens_in=1, tokens_out=1, latency_ms=1,
                         status="ok", cassette_key="k")  # fmt: skip


def chunks(n: int = 1) -> list[RetrievedChunk]:
    return [
        RetrievedChunk(chunk_id=i + 1, ticker="AAPL", fiscal_year=2025, accession="A", item="7",
                       heading_path=["Item 7"], text=TEXT, start_char=0, end_char=9, rrf=0.1,
                       rerank_score=1.0)
        for i in range(n)
    ]  # fmt: skip


@pytest.fixture()
def patched(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[RetrievedChunk]]:
    box = {"chunks": chunks()}
    monkeypatch.setattr(
        graph,
        "retrieve",
        lambda *a, **k: RetrievalResult(
            chunks=box["chunks"], timings_ms={"embed": 1, "sql": 2, "rerank": 3, "total": 6}
        ),
    )

    class FakeConn:
        def __enter__(self) -> FakeConn:
            return self

        def __exit__(self, *a: object) -> None:
            return None

    monkeypatch.setattr(graph, "connect", lambda: FakeConn())
    return box


def pipe(client: Any, monkeypatch: pytest.MonkeyPatch) -> Pipeline:
    return Pipeline(
        client, FakeEmb(), None, conn_factory=lambda: __import__("contextlib").nullcontext()
    )  # type: ignore[arg-type]


GOOD = json.dumps({
    "status": "answered", "summary": "Net sales were $391.0 billion.",
    "claims": [{"text": "Net sales were $391.0 billion.", "citations": [
        {"chunk_id": 1, "ticker": "AAPL", "filing_year": 2025, "quote": QUOTE}]}],
})  # fmt: skip
Q = DiligenceQuery(question="What were Apple net sales in fiscal 2025?")


def test_answered_path(patched: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    a = pipe(StubClient([GOOD]), monkeypatch).run(Q)
    assert a.status == "answered" and a.claims[0].citations[0].quote == QUOTE
    assert a.retrieved_chunk_ids == [1] and set(a.latency_ms) >= {
        "embed",
        "sql",
        "rerank",
        "llm",
        "verify",
    }


def test_empty_retrieval_never_calls_llm(patched: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    patched["chunks"] = []
    c = StubClient([GOOD])
    a = pipe(c, monkeypatch).run(Q)
    assert a.status == "not_disclosed" and c.calls == 0 and a.summary is None


def test_below_relevance_floor_never_calls_llm(
    patched: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R33: best rerank score under the floor -> not_disclosed, no LLM call."""
    patched["chunks"] = [c.model_copy(update={"rerank_score": -2.0}) for c in chunks(3)]
    c = StubClient([GOOD])
    a = pipe(c, monkeypatch).run(Q)
    assert a.status == "not_disclosed" and a.reason == "below_relevance_floor" and c.calls == 0
    assert a.retrieved_chunk_ids == [1, 2, 3] and a.claims == []
    # at or above the floor, or with the floor off, the model is asked
    patched["chunks"] = [c.model_copy(update={"rerank_score": 0.0}) for c in chunks(1)]
    assert pipe(StubClient([GOOD]), monkeypatch).run(Q).status == "answered"
    patched["chunks"] = [c.model_copy(update={"rerank_score": -2.0}) for c in chunks(1)]
    p = pipe(StubClient([GOOD]), monkeypatch)
    p.s = p.s.model_copy(update={"relevance_floor": None})
    assert p.run(Q).status == "answered"


def test_model_not_disclosed(patched: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    a = pipe(
        StubClient(['{"status":"not_disclosed","summary":null,"claims":[]}']), monkeypatch
    ).run(Q)
    assert a.status == "not_disclosed" and a.claims == []


def test_invalid_json_retries_once_then_refuses(
    patched: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = StubClient(["not json", "still not json"])
    a = pipe(c, monkeypatch).run(Q)
    assert a.status == "refused" and a.reason == "invalid_json" and c.calls == 2


def test_invalid_json_then_valid_recovers(patched: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    c = StubClient(["oops", GOOD])
    assert pipe(c, monkeypatch).run(Q).status == "answered" and c.calls == 2


def test_provider_failure_is_refused_not_error(
    patched: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = pipe(StubClient(LLMUnavailable("http 500")), monkeypatch).run(Q)
    assert a.status == "refused" and a.reason is not None and a.reason.startswith("llm_unavailable")


def test_bad_quote_is_refused(patched: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    bad = GOOD.replace(QUOTE, "Net sales were $500.0 billion in fiscal 2025.")
    a = pipe(StubClient([bad]), monkeypatch).run(Q)
    assert a.status == "refused" and a.claims == []


def test_gateway_down_propagates(patched: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(GatewayDown):
        pipe(StubClient(GatewayDown("down")), monkeypatch).run(Q)


def test_tool_returns_same_schema(patched: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    t = make_tool(pipe(StubClient([GOOD]), monkeypatch))
    assert t.name == "query_10k_diligence"
    a = t.invoke({"question": "What were Apple net sales in fiscal 2025?", "tickers": ["AAPL"]})
    assert DiligenceAnswer.model_validate(a).status == "answered"


def _client(monkeypatch: pytest.MonkeyPatch, pipeline: Any) -> TestClient:
    monkeypatch.setenv("FILINGLENS_LOAD_MODELS", "0")
    from filinglens.api import app

    c = TestClient(app)
    c.__enter__()
    app.state.pipeline = pipeline
    return c


def test_api_query_and_validation(patched: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client(monkeypatch, pipe(StubClient([GOOD]), monkeypatch))
    r = c.post(
        "/v1/diligence/query", json={"question": "What were Apple net sales in fiscal 2025?"}
    )
    assert r.status_code == 200 and r.json()["status"] == "answered"
    assert c.post("/v1/diligence/query", json={"question": "x"}).status_code == 422
    assert (
        c.post(
            "/v1/diligence/query", json={"question": "long enough question", "zzz": 1}
        ).status_code
        == 422
    )
    assert c.get("/healthz").json() == {"status": "ok"}


def test_api_gateway_down_is_503(patched: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client(monkeypatch, pipe(StubClient(GatewayDown("down")), monkeypatch))
    assert (
        c.post("/v1/diligence/query", json={"question": "What were Apple net sales?"}).status_code
        == 503
    )


def test_readyz_fails_when_a_dependency_is_down(
    patched: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    import filinglens.api as api

    c = _client(monkeypatch, pipe(StubClient([GOOD]), monkeypatch))
    monkeypatch.setattr(
        api, "_check_deps", lambda: {"postgres": "ok", "portkey": "down: ConnectError"}
    )
    r = c.get("/readyz")
    assert r.status_code == 503 and r.json()["portkey"].startswith("down")
    monkeypatch.setattr(api, "_check_deps", lambda: {"postgres": "ok", "portkey": "ok"})
    assert c.get("/readyz").status_code == 200
