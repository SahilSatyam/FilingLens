"""Cost estimate from the owner's price table (config/prices.json), hand-computed cases."""

from __future__ import annotations

import pytest

from filinglens.llmops.pricing import estimate_cost, load_prices


def test_table_is_the_owners_numbers() -> None:
    t = load_prices()
    assert t.rate_card == "peak"
    f = t.models["deepseek-flash"]["peak"]
    assert (f.cache_hit_in, f.cache_miss_in, f.out) == (0.006, 0.30, 1.20)
    o = t.models["deepseek-flash"]["off_peak"]
    assert (o.cache_hit_in, o.cache_miss_in, o.out) == (0.003, 0.15, 0.60)
    p = t.models["deepseek-v4-pro"]["peak"]
    assert (p.cache_hit_in, p.cache_miss_in, p.out) == (0.044, 1.32, 3.96)
    q = t.models["deepseek-v4-pro"]["off_peak"]
    assert (q.cache_hit_in, q.cache_miss_in, q.out) == (0.022, 0.66, 1.98)


def test_flash_peak_by_hand() -> None:
    # 1,000,000 miss tokens in = 0.30 USD; 1,000,000 out = 1.20 USD
    assert estimate_cost("deepseek-flash", 1_000_000, 1_000_000, 0) == pytest.approx(1.50)
    # 1,000,000 in, all cache hits = 0.006; no output
    assert estimate_cost("deepseek-flash", 1_000_000, 0, 1_000_000) == pytest.approx(0.006)
    # 2000 in, 500 hits: (500*0.006 + 1500*0.30) / 1e6 = 0.000453; 100 out: 100*1.20 / 1e6
    assert estimate_cost("deepseek-flash", 2000, 100, 500) == pytest.approx(0.000573)


def test_pro_peak_by_hand() -> None:
    assert estimate_cost("deepseek-v4-pro", 1_000_000, 1_000_000, 0) == pytest.approx(1.32 + 3.96)


def test_unknown_model_or_missing_tokens_is_none() -> None:
    assert estimate_cost("other-model", 10, 10, 0) is None
    assert estimate_cost("deepseek-flash", None, 10, 0) is None


def test_missing_cache_count_bills_all_input_as_miss() -> None:
    assert estimate_cost("deepseek-flash", 1000, 0, None) == pytest.approx(1000 * 0.30 / 1e6)
    assert estimate_cost("deepseek-flash", 1000, 0, 5000) == pytest.approx(1000 * 0.006 / 1e6)

