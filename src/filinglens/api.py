"""FastAPI app: liveness, readiness and the diligence query route. [R58-R60]"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from filinglens.config import get_settings
from filinglens.db import connect
from filinglens.llmops.client import GatewayDown, LLMClient
from filinglens.logging import configure_logging, get_logger
from filinglens.schemas import DiligenceAnswer, DiligenceQuery

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    configure_logging(s.log_level)
    app.state.pipeline = None
    if os.environ.get("FILINGLENS_LOAD_MODELS", "1") == "1":
        from filinglens.agents.graph import Pipeline
        from filinglens.embedding import get_embedder
        from filinglens.retrieval.rerank import get_reranker

        mode = os.environ.get("LLM_MODE", "live")
        app.state.pipeline = Pipeline(
            LLMClient(mode=mode),  # type: ignore[arg-type]
            get_embedder(),
            get_reranker(),
        )
        log.info("pipeline ready", extra={"llm_mode": mode})
    yield


app = FastAPI(title="FilingLens", lifespan=lifespan)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


def _check_deps() -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        with connect(vector=False) as c:
            c.execute("SELECT 1")
        out["postgres"] = "ok"
    except Exception as e:  # noqa: BLE001
        out["postgres"] = f"down: {type(e).__name__}"
    try:
        r = httpx.get(get_settings().portkey_url, timeout=2.0)
        out["portkey"] = "ok" if r.status_code < 500 else f"down: http {r.status_code}"
    except httpx.HTTPError as e:
        out["portkey"] = f"down: {type(e).__name__}"
    return out


@app.get("/readyz")
def readyz(request: Request) -> JSONResponse:
    deps = _check_deps()
    deps["pipeline"] = "ok" if request.app.state.pipeline is not None else "not loaded"
    ok = all(v == "ok" for v in deps.values())
    return JSONResponse({"status": "ready" if ok else "not_ready", **deps}, 200 if ok else 503)


@app.post("/v1/diligence/query", response_model=DiligenceAnswer)
def query(body: DiligenceQuery, request: Request) -> Any:
    pipe = request.app.state.pipeline
    if pipe is None:
        raise HTTPException(503, "pipeline not loaded")
    try:
        return pipe.run(body)
    except GatewayDown as e:
        raise HTTPException(503, "LLM gateway unavailable") from e
