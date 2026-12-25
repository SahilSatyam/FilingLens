"""Cost estimate from the owner's price table in config/prices.json. [R36]

The table is the owner's (2026-12-25). Peak rates are used, so costs are an upper bound.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from filinglens.logging import get_logger

log = get_logger(__name__)

PRICES = Path("config/prices.json")


class Rate(BaseModel):
    model_config = ConfigDict(frozen=True)

    cache_hit_in: float
    cache_miss_in: float
    out: float


class PriceTable(BaseModel):
    model_config = ConfigDict(frozen=True)

    source: str
    rate_card: str
    models: dict[str, dict[str, Rate]]


@lru_cache
def load_prices(path: Path = PRICES) -> PriceTable:
    return PriceTable.model_validate(json.loads(path.read_text(encoding="utf-8")))


def estimate_cost(
    model: str,
    tokens_in: int | None,
    tokens_out: int | None,
    cache_hit_tokens: int | None,
    table: PriceTable | None = None,
) -> float | None:
    """USD for one call, or None when the model or token counts are unknown.

    Input tokens not reported as cache hits are billed as cache misses (upper bound).
    """
    t = table or load_prices()
    rate = t.models.get(model, {}).get(t.rate_card)
    if rate is None:
        log.warning("no price for model; cost_usd left empty", extra={"model": model})
        return None
    if tokens_in is None or tokens_out is None:
        return None
    hit = min(cache_hit_tokens or 0, tokens_in)
    miss = tokens_in - hit
    return (hit * rate.cache_hit_in + miss * rate.cache_miss_in + tokens_out * rate.out) / 1e6
