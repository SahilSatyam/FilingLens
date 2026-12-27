"""Eval CLI: `python -m filinglens.eval run --tier A|B`. [R44-R49, R51, R64]

run             run a tier, write the metrics file, apply the gate (exit code = gate result)
gate            apply the gate to an existing metrics file
fixture-export  write eval/fixture from the corpus database
fixture-load    load eval/fixture into an empty, migrated database
hnsw-check      HNSW vs exact recall of the dense leg (finding H3), no LLM
baseline        write metrics.baseline.json from a metrics file (T4.5, R49)
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import typer

from filinglens.eval.gate import Baseline, gate_files
from filinglens.eval.retrieval_eval import DEFAULT_CONFIG, RetrievalConfig

app = typer.Typer(add_completion=False, no_args_is_help=True)
BASELINE = Path("metrics.baseline.json")
# Owner-approved retrieval floors on the test split (R50, 2026-12-25).
OWNER_FLOORS = {"test_recall_at_10": 0.60, "test_mrr": 0.53}
OUT = Path("eval/out/metrics.json")


def _echo_gate(metrics: Path, baseline: Path) -> int:
    r = gate_files(metrics, baseline)
    for m in r.messages:
        typer.echo(m)
    for m in r.regressions:
        typer.echo(f"REGRESSION: {m}")
    for m in r.floor_failures:
        typer.echo(f"FLOOR: {m}")
    typer.echo(f"gate exit code {r.exit_code}")
    return r.exit_code


@app.command()
def run(
    tier: str = typer.Option(..., help="A (offline replay) or B (live, repeated)"),
    config: Path = typer.Option(DEFAULT_CONFIG),
    repeats: int = typer.Option(0, help="Tier B default 3, Tier A 1"),
    out: Path = typer.Option(OUT),
    baseline: Path = typer.Option(BASELINE),
    no_gate: bool = typer.Option(False),
    record: bool = typer.Option(False, help="Tier A only: record missing cassettes live"),
    name: str = typer.Option(""),
    mlflow_uri: str = typer.Option(""),
) -> None:
    from filinglens.eval.runner import run_tier

    if tier not in ("A", "B"):
        raise typer.BadParameter("tier must be A or B")
    cfg = RetrievalConfig.model_validate_json(config.read_text(encoding="utf-8"))
    n = repeats or (3 if tier == "B" else 1)
    res = run_tier(tier, cfg, out, n, name, mlflow_uri or None, record)  # type: ignore[arg-type]
    typer.echo(json.dumps({k: res[k] for k in ("run_id", "metrics", "counts", "hard")}, indent=1))
    if "spread" in res:
        typer.echo("spread: " + json.dumps(res["spread"]))
    if no_gate:
        return
    sys.exit(_echo_gate(out, baseline))


@app.command()
def gate(metrics: Path = typer.Option(OUT), baseline: Path = typer.Option(BASELINE)) -> None:
    sys.exit(_echo_gate(metrics, baseline))


@app.command("fixture-export")
def fixture_export() -> None:
    from filinglens.db import connect
    from filinglens.eval.fixture import export_fixture

    typer.echo(json.dumps(export_fixture(connect())))


@app.command("fixture-load")
def fixture_load() -> None:
    from filinglens.db import connect
    from filinglens.eval.fixture import load_fixture

    conn = connect()
    typer.echo(json.dumps(load_fixture(conn)))


@app.command("hnsw-check")
def hnsw_check(
    k: int = typer.Option(10, help="Compare the top k dense results."),
    floor: float = typer.Option(0.95, help="Fail when mean recall@k is below this."),
    ef_search: int = typer.Option(0, help="0 = the retriever default."),
    out: Path = typer.Option(Path("eval/out/hnsw_check.json")),
) -> None:
    """HNSW vs exact recall of the dense leg on the golden questions (finding H3). No LLM."""
    from filinglens.db import connect
    from filinglens.embedding import get_query_embedder
    from filinglens.eval.hnsw_check import run_check

    rep = run_check(connect(), get_query_embedder(), k, floor, ef_search or None)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(rep.model_dump_json(indent=1) + "\n", encoding="utf-8")
    typer.echo(json.dumps(rep.model_dump(exclude={"results"})))
    sys.exit(0 if rep.passed else 1)


@app.command("baseline")
def write_baseline(
    metrics: Path = typer.Option(OUT),
    out: Path = typer.Option(BASELINE),
    floor_band: float = typer.Option(0.10, help="floor = baseline metric minus this band"),
    note: str = typer.Option(""),
) -> None:
    """Write the baseline from a Tier A metrics file. The run ID in the file is the proof (R49)."""
    from filinglens.eval.runner import GATE_METRICS

    cur = json.loads(metrics.read_text(encoding="utf-8"))
    if cur["tier"] != "A":
        raise typer.BadParameter("the baseline must come from a Tier A run (reproducible)")
    vals = {k: round(cur["metrics"][k], 6) for k in GATE_METRICS}
    floors = {k: round(max(v - floor_band, 0.0), 6) for k, v in vals.items()}
    floors.update(OWNER_FLOORS)
    b = Baseline(
        run_id=cur["run_id"], tier="A", dataset_hash=cur["dataset_hash"], git_sha=cur["git_sha"],
        created=date.today().isoformat(), metrics=vals, counts=cur["counts"], floors=floors,
        notes={"floor_rule": f"floor = baseline minus {floor_band}", "note": note},
    )  # fmt: skip
    out.write_text(b.model_dump_json(indent=1) + "\n", encoding="utf-8")
    typer.echo(f"wrote {out} from run {b.run_id}")


if __name__ == "__main__":
    app()
