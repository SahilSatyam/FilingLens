"""CI gate: hard gates, floors, and the 0.02 baseline tolerance. [R45, R47, R49, R50]

Exit codes: 0 pass, 1 metric regression or floor failure, 2 hard-gate failure (schema, citation,
quote, network, unanswerable figure, cassette miss), 3 unusable baseline (missing, malformed or
a different dataset hash).
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

TOLERANCE = 0.02
EPS = 1e-9
HARD_KEYS = (
    "schema_invalid",
    "cited_id_not_retrieved",
    "quote_not_verbatim",
    "network_calls",
    "figure_in_unanswerable",
    "cassette_miss",
    "verifier_canary_failed",
)
EXIT_PASS, EXIT_REGRESSION, EXIT_HARD, EXIT_BASELINE = 0, 1, 2, 3


class Baseline(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    tier: str
    dataset_hash: str
    git_sha: str
    created: str
    metrics: dict[str, float]
    counts: dict[str, int] = Field(default_factory=dict)
    floors: dict[str, float] = Field(default_factory=dict)
    notes: dict[str, str] = Field(default_factory=dict)


class GateResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    exit_code: int
    hard_failures: dict[str, int]
    regressions: list[str]
    floor_failures: list[str]
    messages: list[str]


def load_baseline(path: Path) -> Baseline:
    return Baseline.model_validate(json.loads(path.read_text(encoding="utf-8")))


def evaluate_gate(
    metrics: dict[str, float],
    hard: dict[str, int],
    dataset_hash: str,
    baseline: Baseline,
    counts: dict[str, int] | None = None,
) -> GateResult:
    msgs: list[str] = []
    failed_hard = {k: int(hard.get(k, 0)) for k in HARD_KEYS if hard.get(k, 0) > 0}
    if failed_hard:
        msgs.append(f"HARD GATE FAILED: {failed_hard}")
    same_data = dataset_hash == baseline.dataset_hash
    if not same_data:
        msgs.append(
            f"dataset hash {dataset_hash[:12]} differs from baseline {baseline.dataset_hash[:12]}: "
            "regenerate the baseline in a PR that cites the run ID (R49)"
        )
    regressions: list[str] = []
    floor_failures: list[str] = []
    if same_data:  # metric comparison is also shown next to a hard failure
        for name, base in sorted(baseline.metrics.items()):
            if name not in metrics:
                regressions.append(f"{name}: missing from this run")
                continue
            cur = metrics[name]
            drop = base - cur
            line = f"{name}: {cur:.4f} vs baseline {base:.4f} (drop {drop:+.4f}, limit {TOLERANCE})"
            if drop > TOLERANCE + EPS:
                regressions.append(line)
            msgs.append(line)
        floor_failures = [
            f"{n}: {metrics.get(n, 0.0):.4f} is below floor {f:.4f}"
            for n, f in sorted(baseline.floors.items())
            if metrics.get(n, 0.0) < f - EPS
        ]
    if counts:
        msgs.append(
            f"counts: {counts} (one question moves a rate by 1/n; owner decides borderline)"
        )
    if failed_hard:
        code = EXIT_HARD
    elif not same_data:
        code = EXIT_BASELINE
    else:
        code = EXIT_REGRESSION if (regressions or floor_failures) else EXIT_PASS
    return GateResult(
        exit_code=code, hard_failures=failed_hard, regressions=regressions,
        floor_failures=floor_failures, messages=msgs,
    )  # fmt: skip


def gate_files(metrics_path: Path, baseline_path: Path) -> GateResult:
    try:
        baseline = load_baseline(baseline_path)
    except (OSError, ValueError, ValidationError) as e:
        return GateResult(
            exit_code=EXIT_BASELINE, hard_failures={}, regressions=[], floor_failures=[],
            messages=[f"cannot read baseline {baseline_path}: {e}"],
        )  # fmt: skip
    cur = json.loads(metrics_path.read_text(encoding="utf-8"))
    return evaluate_gate(
        cur["metrics"], cur["hard"], cur["dataset_hash"], baseline, cur.get("counts")
    )
