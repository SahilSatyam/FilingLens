"""Frozen corpus fixture for Tier A: the real chunks and vectors from an ingest run. [R46]

Export keeps chunk_id, section_id and filing_id exactly as they were, because cassette keys
contain the chunk IDs shown to the model. The HNSW index is not part of the fixture, so a query
on the fixture is an exact scan.
"""

from __future__ import annotations

import gzip
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import psycopg

FIXTURE_DIR = Path("eval/fixture")
TABLES: dict[str, list[str]] = {
    "filings": [
        "filing_id", "accession", "cik", "ticker", "company", "fiscal_year", "period_end",
        "raw_path", "text_sha256", "status", "status_reason", "review_reason",
        "chunker_version", "updated_at",
    ],
    "sections": ["section_id", "filing_id", "item", "title", "start_char", "end_char"],
    "chunks": [
        "chunk_id", "chunk_hash", "filing_id", "section_id", "ordinal", "kind", "heading_path",
        "text", "embed_text", "start_char", "end_char", "units", "is_toc", "chunker_version",
    ],
}  # fmt: skip
PK = {"filings": "filing_id", "sections": "section_id", "chunks": "chunk_id"}


def _arr(v: Any) -> np.ndarray:
    return np.asarray(v.to_numpy() if hasattr(v, "to_numpy") else v, dtype=np.float32)


def _jsonable(v: Any) -> Any:
    return v.isoformat() if isinstance(v, (date, datetime)) else v


def export_fixture(conn: psycopg.Connection, out: Path = FIXTURE_DIR) -> dict[str, int]:
    out.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    for table, cols in TABLES.items():
        rows = conn.execute(
            f"SELECT {', '.join(cols)} FROM {table} ORDER BY {PK[table]}"
        ).fetchall()
        with gzip.open(out / f"{table}.jsonl.gz", "wt", encoding="utf-8", compresslevel=9) as f:
            for r in rows:
                f.write(
                    json.dumps(dict(zip(cols, map(_jsonable, r), strict=True)), ensure_ascii=False)
                )
                f.write("\n")
        counts[table] = len(rows)
    emb = conn.execute(
        "SELECT chunk_id, model_id, vec FROM embeddings ORDER BY chunk_id, model_id"
    ).fetchall()
    models = sorted({r[1] for r in emb})
    if len(models) != 1:
        raise ValueError(f"fixture holds one embedding model, found {models}")
    np.savez_compressed(
        out / "embeddings.npz",
        chunk_ids=np.array([r[0] for r in emb], dtype=np.int64),
        vecs=np.vstack([_arr(r[2]) for r in emb]),
        model_id=np.array(models[0]),
    )
    counts["embeddings"] = len(emb)
    return counts


def load_fixture(conn: psycopg.Connection, src: Path = FIXTURE_DIR) -> dict[str, int]:
    """Load into a migrated, empty database. Refuses a non-empty one."""
    n = conn.execute("SELECT count(*) FROM filings").fetchone()
    conn.rollback()
    if n and n[0]:
        raise RuntimeError("database already has filings; refusing to load the fixture")
    counts: dict[str, int] = {}
    with conn.transaction():
        for table, cols in TABLES.items():
            with gzip.open(src / f"{table}.jsonl.gz", "rt", encoding="utf-8") as f:
                rows = [json.loads(line) for line in f if line.strip()]
            ph = ", ".join(["%s"] * len(cols))
            with conn.cursor() as cur:
                cur.executemany(
                    f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({ph})",
                    [[r[c] for c in cols] for r in rows],
                )
            conn.execute(
                f"SELECT setval(pg_get_serial_sequence('{table}', '{PK[table]}'), "
                f"(SELECT max({PK[table]}) FROM {table}))"
            )
            counts[table] = len(rows)
        z = np.load(src / "embeddings.npz")
        model_id = str(z["model_id"])
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO embeddings (chunk_id, model_id, vec) VALUES (%s, %s, %s)",
                [
                    (int(cid), model_id, vec.tolist())
                    for cid, vec in zip(z["chunk_ids"], z["vecs"], strict=True)
                ],
            )
        counts["embeddings"] = len(z["chunk_ids"])
    conn.commit()
    conn.execute("ANALYZE")
    conn.commit()
    return counts
