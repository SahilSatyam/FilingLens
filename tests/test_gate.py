"""Gate tests: pass, hard gates, tolerance edge, floors, baseline problems. [R45, R47]"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from filinglens.eval.gate import (
    EXIT_BASELINE,
    EXIT_HARD,
    EXIT_PASS,
    EXIT_REGRESSION,
    HARD_KEYS,
    Baseline,
    evaluate_gate,
    gate_files,
)

BASE = Baseline(
    run_id="r1", tier="A", dataset_hash="h", git_sha="g", created="2026-12-25",
    metrics={"recall_at_10": 0.75, "mrr": 0.60, "groundedness": 0.90},
    floors={"recall_at_10": 0.60},
)  # fmt: skip
OK = {"recall_at_10": 0.75, "mrr": 0.60, "groundedness": 0.90}


def gate(metrics: dict[str, float], hard: dict[str, int] | None = None, h: str = "h") -> int:
    return evaluate_gate(metrics, hard or {}, h, BASE).exit_code


def test_pass_when_equal_or_better() -> None:
    assert gate(OK) == EXIT_PASS
    assert gate({"recall_at_10": 0.9, "mrr": 0.7, "groundedness": 1.0}) == EXIT_PASS


@pytest.mark.parametrize("key", HARD_KEYS)
def test_each_hard_gate_fails_even_with_perfect_metrics(key: str) -> None:
    r = evaluate_gate({"recall_at_10": 1.0, "mrr": 1.0, "groundedness": 1.0}, {key: 1}, "h", BASE)
    assert r.exit_code == EXIT_HARD and r.hard_failures == {key: 1}


def test_tolerance_edge() -> None:
    assert gate({**OK, "mrr": 0.58}) == EXIT_PASS  # drop of exactly 0.02 is allowed
    assert gate({**OK, "mrr": 0.5799}) == EXIT_REGRESSION  # drop of 0.0201 fails
    assert gate({**OK, "groundedness": 0.879}) == EXIT_REGRESSION


def test_missing_metric_is_a_regression() -> None:
    assert gate({"recall_at_10": 0.75, "mrr": 0.60}) == EXIT_REGRESSION


def test_floor_failure_even_inside_tolerance() -> None:
    b = BASE.model_copy(update={"floors": {"recall_at_10": 0.76}})
    assert evaluate_gate(OK, {}, "h", b).exit_code == EXIT_REGRESSION


def test_other_dataset_hash_is_a_baseline_error() -> None:
    assert gate(OK, h="different") == EXIT_BASELINE


def test_gate_files_missing_or_bad_baseline(tmp_path: Path) -> None:
    m = tmp_path / "m.json"
    m.write_text(json.dumps({"metrics": OK, "hard": {}, "dataset_hash": "h"}))
    assert gate_files(m, tmp_path / "none.json").exit_code == EXIT_BASELINE
    bad = tmp_path / "b.json"
    bad.write_text('{"run_id": "x"}')
    assert gate_files(m, bad).exit_code == EXIT_BASELINE
    good = tmp_path / "g.json"
    good.write_text(BASE.model_dump_json())
    assert gate_files(m, good).exit_code == EXIT_PASS


def test_hard_failure_still_reports_the_metric_regressions() -> None:
    r = evaluate_gate({**OK, "mrr": 0.1}, {"cassette_miss": 3}, "h", BASE)
    assert r.exit_code == EXIT_HARD and r.hard_failures == {"cassette_miss": 3}
    assert any(x.startswith("mrr") for x in r.regressions)
