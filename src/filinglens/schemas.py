"""Pydantic contracts for the diligence tool and the API (design section 4). [R30, R59]"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DiligenceQuery(Strict):
    question: Annotated[str, Field(min_length=8, max_length=1000)]
    tickers: list[str] | None = None
    filing_years: list[int] | None = None
    items: list[str] | None = None
    top_k: Annotated[int, Field(ge=1, le=20)] = 8


class Citation(Strict):
    ticker: str
    filing_year: int
    section: str
    chunk_id: int
    quote: Annotated[str, Field(min_length=10, max_length=600)]


class Claim(Strict):
    text: str
    citations: Annotated[list[Citation], Field(min_length=1)]


class DiligenceAnswer(Strict):
    status: Literal["answered", "not_disclosed", "refused"]
    summary: str | None
    claims: list[Claim]
    retrieved_chunk_ids: list[int]
    retriever_version: str
    prompt_version: str
    trace_id: str
    latency_ms: dict[str, int]
    reason: str | None = None


# What the model must return (before verification). Section is filled in from the chunk.
class ModelCitation(Strict):
    chunk_id: int
    ticker: str
    filing_year: int
    quote: str


class ModelClaim(Strict):
    text: str
    citations: list[ModelCitation]


class ModelOutput(Strict):
    status: Literal["answered", "not_disclosed"]
    summary: str | None = None
    claims: list[ModelClaim] = Field(default_factory=list)
