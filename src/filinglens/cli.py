"""CLI: `python -m filinglens.cli ingest --all`, `report items`, `migrate`."""

from __future__ import annotations

import time
from pathlib import Path

import typer

from filinglens.config import get_settings
from filinglens.corpus import CORPUS
from filinglens.db import connect
from filinglens.logging import configure_logging, get_logger

app = typer.Typer(no_args_is_help=True, add_completion=False)
report_app = typer.Typer(no_args_is_help=True)
app.add_typer(report_app, name="report")
log = get_logger(__name__)


@app.callback()
def _main() -> None:
    configure_logging(get_settings().log_level)


@app.command()
def migrate() -> None:
    """Apply Alembic migrations to DATABASE_URL."""
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config("alembic.ini"), "head")


@app.command()
def ingest(
    all_: bool = typer.Option(False, "--all", help="Ingest the 6-filing corpus."),
    accession: str | None = typer.Option(None, "--accession", help="One accession."),
    force: bool = typer.Option(False, "--force", help="Re-run even if already indexed."),
    eager: bool = typer.Option(False, "--eager", help="Run in this process, no worker."),
    wait: bool = typer.Option(True, "--wait/--no-wait", help="Wait until filings are done."),
    timeout: int = typer.Option(3600, help="Seconds to wait."),
) -> None:
    """Queue ingestion tasks (idempotent). Use --eager for in-process runs."""
    from filinglens.ingest.pipeline import DONE_STATUSES
    from filinglens.tasks import app as celery_app
    from filinglens.tasks import ingest_filing

    if all_ == (accession is not None):
        raise typer.BadParameter("give exactly one of --all or --accession")
    accessions = [f.accession for f in CORPUS] if all_ else [str(accession)]
    if eager:
        celery_app.conf.task_always_eager = True
        celery_app.conf.task_eager_propagates = True
    t0 = time.time()
    for acc in accessions:
        ingest_filing.apply_async(args=[acc, force])
    if eager or not wait:
        return
    deadline = t0 + timeout
    while time.time() < deadline:
        with connect(vector=False) as conn:
            rows = conn.execute(
                """SELECT accession, status,
                     (SELECT count(*) FROM chunks c WHERE c.filing_id=f.filing_id),
                     (SELECT count(*) FROM chunks c JOIN embeddings e USING (chunk_id)
                       WHERE c.filing_id=f.filing_id)
                   FROM filings f WHERE accession = ANY(%s)""",
                [accessions],
            ).fetchall()
        done = {r[0] for r in rows if (r[1] in DONE_STATUSES and r[2] == r[3]) or r[1] == "failed"}
        if len(done) == len(accessions):
            log.info("ingest finished", extra={"seconds": round(time.time() - t0, 1)})
            return
        time.sleep(5)
    raise typer.Exit(code=2)


@report_app.command("items")
def report_items(out: Path | None = typer.Option(None, help="Write markdown here.")) -> None:
    """Item lengths and chunk counts per filing, straight from the database."""
    lines = [
        "| Ticker | FY | Accession | Item | Title | Chars | Chunks | Status |",
        "|---|---|---|---|---|---|---|---|",
    ]
    with connect(vector=False) as conn:
        rows = conn.execute(
            """SELECT f.ticker, f.fiscal_year, f.accession, s.item, s.title,
                      s.end_char - s.start_char,
                      (SELECT count(*) FROM chunks c WHERE c.section_id = s.section_id), f.status
               FROM sections s JOIN filings f USING (filing_id)
               ORDER BY f.ticker, f.fiscal_year, split_part(
                 regexp_replace(s.item, '[A-C]$', ''), ' ', 1)::int, s.item"""
        ).fetchall()
    for r in rows:
        lines.append("| " + " | ".join(str(x).replace("|", "/") for x in r) + " |")
    text = "\n".join(lines)
    if out:
        out.write_text(text + "\n")
    else:
        typer.echo(text)


if __name__ == "__main__":
    app()
