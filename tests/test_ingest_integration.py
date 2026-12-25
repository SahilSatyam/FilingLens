"""M1 integration: migration schema, then ingest a fixture filing twice on real Postgres
with the real bge-small model and compare rows and hashes."""

from __future__ import annotations

import hashlib
from datetime import date

import psycopg
import pytest

from filinglens.corpus import CorpusFiling
from filinglens.db import connect
from filinglens.embedding import Embedder, get_embedder
from filinglens.ingest.pipeline import (
    build_indexes_if_ready,
    embed_filing,
    ensure_filing,
    filing_row,
    is_done,
    parse_and_chunk,
)

ACC = "0000000001-25-000001"
CF = CorpusFiling(ticker="ACME", company="Acme Corp", cik="0000000001", accession=ACC)

FILLER = (
    "The company sells widgets to retailers and distributors in North America and Europe. "
    "Demand depends on consumer spending, input costs and the availability of shipping. "
)


def para(n: int, tag: str) -> str:
    return "".join(f"<p>{tag} paragraph {i}. {FILLER * 3}</p>" for i in range(n))


def fixture_html() -> str:
    table = (
        "<p><b>CONSOLIDATED STATEMENTS OF INCOME</b></p><p>(In thousands)</p>"
        "<table><tr><td></td><td>2025</td><td>2024</td></tr>"
        "<tr><td>Net sales</td><td>$1,000</td><td>$900</td></tr>"
        "<tr><td>Net income</td><td>$100</td><td>$80</td></tr></table>"
        "<p>(1) Includes a one-time gain.</p>"
    )
    return (
        "<html><body>"
        "<p>Item 1. Business</p>"
        + para(8, "Business")
        + "<p>Item 1A. Risk Factors</p>"
        + para(8, "Risk")
        + "<p>Item 2. Properties</p><p>None.</p>"
        "<p>Item 7. Management's Discussion and Analysis</p>"
        + para(6, "MDA")
        + "<p>Item 8. Financial Statements</p>"
        + para(3, "Notes")
        + table
        + para(3, "More")
        + "<p>Item 9A. Controls and Procedures</p><p>Controls were effective. "
        + FILLER
        + "</p>"
        "</body></html>"
    )


def snapshot(conn: psycopg.Connection) -> dict[str, object]:
    out: dict[str, object] = {}
    for t in ("filings", "sections", "chunks", "embeddings", "dead_letters"):
        out[t] = conn.execute(f"SELECT count(*) FROM {t}").fetchone()  # noqa: S608
    hashes = [r[0] for r in conn.execute("SELECT chunk_hash FROM chunks ORDER BY chunk_hash")]
    out["chunk_hash_digest"] = hashlib.sha256("".join(hashes).encode()).hexdigest()
    out["filing_rows"] = conn.execute(
        "SELECT status, updated_at, text_sha256, chunker_version FROM filings"
    ).fetchall()
    out["vec_digest"] = hashlib.sha256(
        "".join(
            f"{r[0]}:{[round(float(x), 4) for x in r[1].to_list()]}"
            for r in conn.execute(
                "SELECT c.chunk_hash, e.vec FROM embeddings e JOIN chunks c USING (chunk_id) "
                "ORDER BY c.chunk_hash"
            )
        ).encode()
    ).hexdigest()
    return out


def run_pipeline(conn: psycopg.Connection, embedder: Embedder, force: bool = False) -> None:
    ensure_filing(conn, CF, date(2025, 12, 31), "raw")
    if not force and is_done(filing_row(conn, ACC)):
        return
    parse_and_chunk(conn, ACC, fixture_html(), embedder.token_count)
    embed_filing(conn, ACC, embedder)
    build_indexes_if_ready(conn, embedder.model_id)


def test_migration_creates_schema_on_empty_db(db_url: str) -> None:
    with connect(db_url, vector=False) as conn:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema='public'"
            )
        }
        assert {
            "filings",
            "sections",
            "chunks",
            "embeddings",
            "dead_letters",
            "llm_calls",
            "eval_runs",
            "eval_results",
        } <= tables
        cols = {
            r[0]: r[1]
            for r in conn.execute(
                "SELECT column_name, is_generated FROM information_schema.columns "
                "WHERE table_name='chunks'"
            )
        }
        assert cols["tsv"] == "ALWAYS"
        assert conn.execute("SELECT 1 FROM pg_extension WHERE extname='vector'").fetchone()
        idx = {
            r[0] for r in conn.execute("SELECT indexname FROM pg_indexes WHERE tablename='chunks'")
        }
        assert "chunks_tsv_gin" in idx
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO filings (accession,cik,ticker,company,fiscal_year,period_end,"
                "raw_path,status) VALUES ('a','c','t','c',2025,'2025-01-01','p','bogus')"
            )


def test_ingest_twice_changes_nothing(db_url: str) -> None:
    emb = get_embedder()
    with connect(db_url) as conn:
        run_pipeline(conn, emb)
        first = snapshot(conn)
        row = filing_row(conn, ACC)
        assert row["status"] == "indexed" and row["chunks"] == row["vecs"] and row["chunks"] > 5
        kinds = {r[0] for r in conn.execute("SELECT DISTINCT kind FROM chunks")}
        assert "table" in kinds and "prose" in kinds
        units = conn.execute("SELECT units FROM chunks WHERE kind='table'").fetchone()
        assert units and units[0] == "in thousands"

        run_pipeline(conn, emb)  # skipped: already indexed
        assert snapshot(conn) == first
        run_pipeline(conn, emb, force=True)  # full re-run: every write is an upsert
        assert snapshot(conn) == first


def test_no_chunk_spans_two_items(db_url: str) -> None:
    emb = get_embedder()
    with connect(db_url) as conn:
        run_pipeline(conn, emb)
        bad = conn.execute(
            """SELECT count(*) FROM chunks c JOIN sections s USING (section_id)
               WHERE c.start_char < s.start_char OR c.end_char > s.end_char"""
        ).fetchone()
        assert bad == (0,)


def test_crash_mid_embed_then_rerun_equals_clean_run(db_url: str) -> None:
    emb = get_embedder()

    class Crash(Exception):
        pass

    class CrashingEmbedder:
        """Wraps the real embedder and dies after the first batch, like a killed worker."""

        def __init__(self) -> None:
            self.calls = 0
            self.model_id = emb.model_id
            self.batch_size = 4

        def embed_documents(self, texts: list[str]):  # type: ignore[no-untyped-def]
            self.calls += 1
            if self.calls == 2:
                raise Crash
            return emb.embed_documents(texts)

    with connect(db_url) as conn:
        ensure_filing(conn, CF, date(2025, 12, 31), "raw")
        parse_and_chunk(conn, ACC, fixture_html(), emb.token_count)
        with pytest.raises(Crash):
            embed_filing(conn, ACC, CrashingEmbedder())  # type: ignore[arg-type]
        partial = filing_row(conn, ACC)
        assert 0 < int(str(partial["vecs"])) < int(str(partial["chunks"]))
        run_pipeline(conn, emb)
        crashed_then_rerun = snapshot(conn)
    # clean run in a fresh database
    with connect(db_url) as conn:
        conn.execute("TRUNCATE filings CASCADE")
        conn.commit()
        run_pipeline(conn, emb)
        clean = snapshot(conn)
    for k in ("filings", "sections", "chunks", "embeddings", "chunk_hash_digest", "vec_digest"):
        assert crashed_then_rerun[k] == clean[k], k


def test_embedder_truncates_overlong_input_instead_of_crashing() -> None:
    emb = get_embedder()
    long_text = "revenue increased " * 700
    assert emb.token_count(long_text) > 512
    vec = emb.embed_documents([long_text, "short"])
    assert vec.shape == (2, 384)
