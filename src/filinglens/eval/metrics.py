"""Retrieval metrics over character spans. A chunk is a hit for a gold span when it is in the
same filing and overlaps at least 50% of the gold span. [R40, R41]"""

from __future__ import annotations

import math
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict

OVERLAP_MIN = 0.5


class Span(BaseModel):
    model_config = ConfigDict(frozen=True)

    accession: str
    start: int
    end: int


def overlap_fraction(chunk: Span, gold: Span) -> float:
    """Share of the gold span covered by the chunk. 0.0 when filings differ."""
    if chunk.accession != gold.accession or gold.end <= gold.start:
        return 0.0
    inter = min(chunk.end, gold.end) - max(chunk.start, gold.start)
    return max(inter, 0) / (gold.end - gold.start)


def is_hit(chunk: Span, gold: Span) -> bool:
    return overlap_fraction(chunk, gold) >= OVERLAP_MIN


def covered_gold(retrieved: Sequence[Span], gold: Sequence[Span], k: int) -> int:
    """Number of gold spans that some chunk in the top k hits."""
    top = retrieved[:k]
    return sum(1 for g in gold if any(is_hit(c, g) for c in top))


def recall_at_k(retrieved: Sequence[Span], gold: Sequence[Span], k: int) -> float:
    """Fraction of gold spans covered by the top k. Needs at least one gold span."""
    if not gold:
        raise ValueError("recall needs gold spans; unanswerable questions are not scored")
    return covered_gold(retrieved, gold, k) / len(gold)


def hit_at_k(retrieved: Sequence[Span], gold: Sequence[Span], k: int) -> bool:
    return covered_gold(retrieved, gold, k) > 0


def precision_at_k(retrieved: Sequence[Span], gold: Sequence[Span], k: int) -> float:
    """Share of the top k chunks that hit at least one gold span."""
    if k <= 0:
        raise ValueError("k must be positive")
    top = retrieved[:k]
    return sum(1 for c in top if any(is_hit(c, g) for g in gold)) / k


def reciprocal_rank(retrieved: Sequence[Span], gold: Sequence[Span]) -> float:
    for i, c in enumerate(retrieved, start=1):
        if any(is_hit(c, g) for g in gold):
            return 1.0 / i
    return 0.0


def mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def ndcg_at_k(retrieved: Sequence[Span], gold: Sequence[Span], k: int) -> float:
    """Binary-relevance nDCG. Each gold span counts once, at the first rank that hits it, so
    overlapping chunks cannot push the score above 1. Ideal: one hit per gold span."""
    if not gold:
        raise ValueError("nDCG needs gold spans")
    found: set[int] = set()
    dcg = 0.0
    for i, c in enumerate(retrieved[:k], start=1):
        new = [j for j, g in enumerate(gold) if j not in found and is_hit(c, g)]
        if new:
            found.update(new)
            dcg += 1.0 / math.log2(i + 1)
    ideal = sum(1.0 / math.log2(i + 1) for i in range(1, min(len(gold), k) + 1))
    return dcg / ideal
