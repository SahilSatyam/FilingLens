"""API stub for M1: process liveness only. Routes arrive in M3."""

from __future__ import annotations

from fastapi import FastAPI

app = FastAPI(title="FilingLens")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}
