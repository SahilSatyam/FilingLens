"""The committed Tier A fixture loads into an empty database and is the real corpus [R46]"""

from __future__ import annotations

import pytest

from filinglens.db import connect
from filinglens.eval.fixture import load_fixture
from filinglens.eval.runner import spread

CHUNK_HASH_MD5 = "0cd1bf3f4884c87d8eb16f4e4d8c0bd8"  # same value as the M1 ingest check


def test_fixture_loads_and_matches_the_ingested_corpus(db_url: str) -> None:
    conn = connect(db_url)
    counts = load_fixture(conn)
    assert counts == {"filings": 6, "sections": 136, "chunks": 2693, "embeddings": 2693}
    md5 = conn.execute(
        "SELECT md5(string_agg(chunk_hash, '' ORDER BY chunk_hash)) FROM chunks"
    ).fetchone()
    assert md5 is not None and md5[0] == CHUNK_HASH_MD5
    dim = conn.execute("SELECT vector_dims(vec) FROM embeddings LIMIT 1").fetchone()
    assert dim is not None and dim[0] == 384
    # ids survive the round trip (cassette keys contain chunk ids) and the sequence continues
    nxt = conn.execute("SELECT nextval(pg_get_serial_sequence('chunks', 'chunk_id'))").fetchone()
    mx = conn.execute("SELECT max(chunk_id) FROM chunks").fetchone()
    assert nxt is not None and mx is not None and nxt[0] > mx[0]
    with pytest.raises(RuntimeError):
        load_fixture(conn)  # refuses a non-empty database


def test_spread_by_hand() -> None:
    s = spread([{"m": 0.5}, {"m": 0.7}, {"m": 0.6}])["m"]
    assert s["mean"] == pytest.approx(0.6) and s["min"] == 0.5 and s["max"] == 0.7
    assert s["std"] == pytest.approx(0.0816497, abs=1e-6)  # population std of 0.5, 0.6, 0.7
