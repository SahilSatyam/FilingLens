"""LangGraph graph: retrieve -> generate -> verify. No agent loop, no planner. [R29, R32, R33]

Retrieval with no chunk, or with a best reranker score under the relevance floor (R33), goes
straight to verify and returns not_disclosed without an LLM call."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from typing import Any, TypedDict

import psycopg
from langgraph.graph import END, StateGraph
from pydantic import ValidationError

from filinglens.config import Settings, get_settings
from filinglens.db import connect
from filinglens.eval.retrieval_eval import DEFAULT_CONFIG, RetrievalConfig, _short_hash
from filinglens.llmops.client import GatewayDown, LLMClient, LLMUnavailable
from filinglens.llmops.prompts import ANSWER, load_prompt
from filinglens.logging import get_logger
from filinglens.retrieval.search import Filters
from filinglens.retrieval.service import QueryEmbedder, RetrievedChunk, TextScorer, retrieve
from filinglens.schemas import DiligenceAnswer, DiligenceQuery, ModelOutput
from filinglens.verify import verify

log = get_logger(__name__)


class State(TypedDict, total=False):
    query: DiligenceQuery
    trace_id: str
    run_id: str | None
    chunks: list[RetrievedChunk]
    retriever_version: str
    below_floor: bool
    timings: dict[str, int]
    model_out: ModelOutput | None
    fail_reason: str | None
    answer: DiligenceAnswer


def format_context(chunks: list[RetrievedChunk]) -> str:
    blocks = []
    for c in chunks:
        head = f"[chunk_id={c.chunk_id}] {c.ticker} FY{c.fiscal_year} | Item {c.item}"
        if c.heading_path:
            head += " > " + " > ".join(c.heading_path)
        blocks.append(f"{head}\n{c.text}")
    return "\n\n".join(blocks)


class Pipeline:
    def __init__(
        self,
        client: LLMClient,
        embedder: QueryEmbedder,
        reranker: TextScorer | None,
        cfg: RetrievalConfig | None = None,
        settings: Settings | None = None,
        conn_factory: Callable[[], psycopg.Connection] = connect,
        cfg_provider: Callable[[], RetrievalConfig] | None = None,
    ) -> None:
        self.s = settings or get_settings()
        self.client, self.embedder, self.reranker = client, embedder, reranker
        self.cfg = cfg or RetrievalConfig.model_validate_json(DEFAULT_CONFIG.read_text())
        self.conn_factory = conn_factory
        self.cfg_provider = cfg_provider  # registry alias, refreshed by the provider
        self.prompt_text, self.prompt_version = load_prompt(ANSWER)
        self.retriever_version = self.version_for(self.cfg)
        self.graph = self._build()

    def version_for(self, cfg: RetrievalConfig) -> str:
        rr = getattr(self.reranker, "model_id", "none")
        return "r-" + _short_hash(
            {**cfg.model_dump(), "embedder": self.embedder.model_id, "reranker": rr}
        )

    def current_cfg(self) -> RetrievalConfig:
        return self.cfg_provider() if self.cfg_provider else self.cfg

    # --- nodes -------------------------------------------------------------------------
    def _retrieve(self, st: State) -> State:
        q = st["query"]
        flt = Filters(tickers=q.tickers, years=q.filing_years, items=q.items)
        cfg = self.current_cfg()
        with self.conn_factory() as conn:
            res = retrieve(
                conn,
                self.embedder,
                self.reranker if cfg.rerank else None,
                q.question,
                flt,
                top_k=q.top_k,
                rerank_n=cfg.rerank_n,
                params=cfg.search_params(),
            )
        t = {k: int(v) for k, v in res.timings_ms.items() if k != "total"}
        return {"chunks": res.chunks, "timings": t, "retriever_version": self.version_for(cfg),
                "below_floor": self.below_floor(res.chunks)}  # fmt: skip

    def below_floor(self, chunks: list[RetrievedChunk]) -> bool:
        """R33: the best reranker score is under the relevance floor. Without rerank scores
        (rerank off) or with the floor off, nothing is below it."""
        floor = self.s.relevance_floor
        scores = [c.rerank_score for c in chunks if c.rerank_score is not None]
        return floor is not None and bool(scores) and max(scores) < floor

    def _generate(self, st: State) -> State:
        q, chunks = st["query"], st["chunks"]
        user = (
            f"Question: {q.question}\n\nContext blocks:\n\n{format_context(chunks)}\n\n"
            "Return the JSON object now."
        )
        t0 = time.perf_counter()
        out: ModelOutput | None = None
        fail: str | None = None
        for attempt in range(2):  # one retry on invalid JSON, then refuse [design section 4]
            try:
                r = self.client.chat_json(
                    purpose="generate",
                    model=self.s.generator_model,
                    system=self.prompt_text,
                    user=user
                    if attempt == 0
                    else user
                    + "\nYour last reply was not valid JSON for the format. Reply with JSON only.",
                    prompt_version=self.prompt_version,
                    trace_id=st["trace_id"],
                    run_id=st.get("run_id"),
                )
            except LLMUnavailable as e:
                fail = f"llm_unavailable: {e}"
                break
            try:
                out = ModelOutput.model_validate_json(r.content)
                fail = None
                break
            except (ValidationError, ValueError):
                fail = "invalid_json"
        timings = {**st["timings"], "llm": int((time.perf_counter() - t0) * 1000)}
        return {"model_out": out, "fail_reason": fail, "timings": timings}

    def _verify(self, st: State) -> State:
        t0 = time.perf_counter()
        chunks = st["chunks"]
        by_id = {c.chunk_id: c for c in chunks}
        timings = dict(st["timings"])
        out = st.get("model_out")
        if st.get("fail_reason"):
            status, summary, claims, reason = "refused", None, [], st["fail_reason"]
        elif out is None:  # empty retrieval, or below the relevance floor (R33): no LLM call
            v = verify(ModelOutput(status="not_disclosed"), by_id)
            status, summary, claims, reason = v.status, v.summary, v.claims, v.reason
            if st.get("below_floor"):
                reason = "below_relevance_floor"
        else:
            v = verify(out, by_id)
            status, summary, claims, reason = v.status, v.summary, v.claims, v.reason
            if v.dropped:
                log.info("claims dropped", extra={"trace_id": st["trace_id"], "dropped": v.dropped})
        timings["verify"] = int((time.perf_counter() - t0) * 1000)
        for k in ("embed", "sql", "rerank", "llm", "verify"):
            timings.setdefault(k, 0)
        ans = DiligenceAnswer(
            status=status,
            summary=summary,
            claims=claims,
            retrieved_chunk_ids=[c.chunk_id for c in chunks],
            retriever_version=st.get("retriever_version", self.retriever_version),
            prompt_version=self.prompt_version,
            trace_id=st["trace_id"],
            latency_ms=timings,
            reason=reason,
        )
        return {"answer": ans}

    def _build(self) -> Any:
        g: Any = StateGraph(State)
        g.add_node("retrieve", self._retrieve)
        g.add_node("generate", self._generate)
        g.add_node("verify", self._verify)
        g.set_entry_point("retrieve")
        g.add_conditional_edges(
            "retrieve",
            lambda s: "generate" if s["chunks"] and not s.get("below_floor") else "verify",
            {"generate": "generate", "verify": "verify"},
        )  # fmt: skip
        g.add_edge("generate", "verify")
        g.add_edge("verify", END)
        return g.compile()

    # --- entry point ---------------------------------------------------------------------
    def run(self, query: DiligenceQuery, run_id: str | None = None) -> DiligenceAnswer:
        """Raises GatewayDown when Portkey itself is unreachable (API maps it to 503)."""
        st: State = {"query": query, "trace_id": uuid.uuid4().hex, "run_id": run_id}
        try:
            out = self.graph.invoke(st)
        except GatewayDown:
            raise
        return out["answer"]  # type: ignore[no-any-return]
