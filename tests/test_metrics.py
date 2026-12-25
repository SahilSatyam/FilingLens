"""Hand-computed cases. Spans: gold G = [100, 200) in filing A (length 100)."""

import pytest

from filinglens.eval.metrics import (
    Span,
    hit_at_k,
    is_hit,
    mean,
    overlap_fraction,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)

G = Span(accession="A", start=100, end=200)
G2 = Span(accession="A", start=500, end=600)


def s(start: int, end: int, acc: str = "A") -> Span:
    return Span(accession=acc, start=start, end=end)


def test_overlap_rule_boundaries() -> None:
    assert overlap_fraction(s(150, 400), G) == 0.5  # 50 of 100
    assert is_hit(s(150, 400), G)  # exactly 50% counts
    assert not is_hit(s(151, 400), G)  # 49%
    assert overlap_fraction(s(0, 1000), G) == 1.0  # chunk larger than gold
    assert overlap_fraction(s(120, 130), G) == 0.1  # chunk inside gold: share of gold covered
    assert overlap_fraction(s(200, 300), G) == 0.0  # touching, no overlap
    assert overlap_fraction(s(100, 200, "B"), G) == 0.0  # other filing


def test_reciprocal_rank() -> None:
    r = [s(0, 50), s(300, 400), s(90, 210), s(100, 200)]
    assert reciprocal_rank(r, [G]) == pytest.approx(1 / 3)
    assert reciprocal_rank([s(0, 50)], [G]) == 0.0
    assert reciprocal_rank([], [G]) == 0.0


def test_recall_with_two_gold_spans() -> None:
    r = [s(0, 50), s(90, 210), s(1000, 1100), s(480, 620)]
    assert recall_at_k(r, [G, G2], 2) == 0.5  # only G in top 2
    assert recall_at_k(r, [G, G2], 4) == 1.0
    assert recall_at_k(r, [G, G2], 1) == 0.0
    assert hit_at_k(r, [G, G2], 2)
    assert not hit_at_k(r, [G, G2], 1)


def test_precision_at_k() -> None:
    r = [s(90, 210), s(0, 10), s(500, 600), s(0, 5)]
    assert precision_at_k(r, [G, G2], 4) == 0.5  # 2 of 4 chunks hit
    assert precision_at_k(r, [G, G2], 2) == 0.5  # 1 of 2
    assert precision_at_k(r[:1], [G], 5) == 0.2  # fewer than k results: divide by k


def test_recall_rejects_empty_gold() -> None:
    with pytest.raises(ValueError):
        recall_at_k([s(0, 1)], [], 5)


def test_mean() -> None:
    assert mean([1.0, 0.5, 0.0]) == 0.5
    assert mean([]) == 0.0


def test_ndcg_hand_computed() -> None:
    from filinglens.eval.metrics import ndcg_at_k

    r = [s(0, 50), s(90, 210), s(1000, 1100), s(480, 620)]
    # hits at ranks 2 and 4: DCG = 1/log2(3) + 1/log2(5) = 0.630930 + 0.430677 = 1.061607
    # ideal (2 gold): 1/log2(2) + 1/log2(3) = 1 + 0.630930 = 1.630930
    assert ndcg_at_k(r, [G, G2], 4) == pytest.approx(0.650913, abs=1e-5)
    assert ndcg_at_k([s(100, 200), s(500, 600)], [G, G2], 5) == 1.0
    assert ndcg_at_k([s(0, 1)], [G], 5) == 0.0


def test_ndcg_counts_each_gold_span_once() -> None:
    from filinglens.eval.metrics import ndcg_at_k

    # two overlapping chunks both hit the single gold span; old code gave DCG 1.63 / 1.0
    assert ndcg_at_k([s(100, 200), s(90, 210)], [G], 5) == 1.0
