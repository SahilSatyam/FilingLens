# ruff: noqa: T201
"""T2.9: lexical Recall@50 on the dev split: ts_rank_cd (AND and OR) vs pg_search BM25.

BM25 runs in a throwaway container (not in compose):
  docker run -d --rm --name fl-paradedb -e POSTGRES_PASSWORD=throwaway -e POSTGRES_USER=bm \
    -e POSTGRES_DB=bm -p 127.0.0.1:5433:5432 paradedb/paradedb:0.28.4-pg17
Usage: python scripts/lexical_compare.py
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import psycopg

from filinglens.db import connect
from filinglens.eval import metrics as m
from filinglens.eval.golden import approved, load_dataset
from filinglens.retrieval.search import or_query

K = 50
BM = "postgresql://bm:throwaway@127.0.0.1:5433/bm"


def spans_for(rows: dict[int, tuple[str, int, int]], ids: list[int]) -> list[m.Span]:
    return [m.Span(accession=rows[i][0], start=rows[i][1], end=rows[i][2]) for i in ids]


def main() -> None:
    main_db = connect()
    chunks = main_db.execute(
        """SELECT c.chunk_id, f.accession, c.start_char, c.end_char, c.embed_text
           FROM chunks c JOIN filings f USING (filing_id) WHERE NOT c.is_toc ORDER BY c.chunk_id"""
    ).fetchall()
    info = {r[0]: (r[1], r[2], r[3]) for r in chunks}
    bm = psycopg.connect(BM, autocommit=True)
    ver = bm.execute("select extversion from pg_extension where extname='pg_search'").fetchone()
    bm.execute("DROP TABLE IF EXISTS lex")
    bm.execute("CREATE TABLE lex (chunk_id bigint PRIMARY KEY, embed_text text)")
    with bm.cursor() as cur, cur.copy("COPY lex (chunk_id, embed_text) FROM STDIN") as cp:
        for r in chunks:
            cp.write_row((r[0], r[4]))
    t0 = time.perf_counter()
    bm.execute(
        "CREATE INDEX lex_bm25 ON lex USING bm25 "
        "(chunk_id, (embed_text::pdb.simple('stemmer=english'))) WITH (key_field='chunk_id')"
    )
    build_s = time.perf_counter() - t0
    qs = [q for q in approved(load_dataset(Path("eval/golden/v1.jsonl")), "dev") if q.gold]
    variants: dict[str, list[list[int]]] = {
        "ts_rank_cd websearch (AND)": [],
        "ts_rank_cd OR": [],
        "BM25 (pg_search)": [],
    }
    lat: dict[str, list[float]] = {k: [] for k in variants}
    for q in qs:
        t0 = time.perf_counter()
        a = main_db.execute(
            """SELECT c.chunk_id FROM chunks c, websearch_to_tsquery('english', %s) t
               WHERE c.tsv @@ t AND NOT c.is_toc ORDER BY ts_rank_cd(c.tsv, t, 32) DESC, c.chunk_id
               LIMIT %s""",
            [q.question, K],
        ).fetchall()
        lat["ts_rank_cd websearch (AND)"].append((time.perf_counter() - t0) * 1000)
        t0 = time.perf_counter()
        b = main_db.execute(
            """SELECT c.chunk_id FROM chunks c, to_tsquery('english', %s) t
               WHERE c.tsv @@ t AND NOT c.is_toc ORDER BY ts_rank_cd(c.tsv, t, 32) DESC, c.chunk_id
               LIMIT %s""",
            [or_query(q.question), K],
        ).fetchall()
        lat["ts_rank_cd OR"].append((time.perf_counter() - t0) * 1000)
        words = " ".join(or_query(q.question).split(" | "))
        t0 = time.perf_counter()
        c = bm.execute(
            "SELECT chunk_id FROM lex WHERE embed_text ||| %s ORDER BY pdb.score(chunk_id) DESC, "
            "chunk_id LIMIT %s",
            [words, K],
        ).fetchall()
        lat["BM25 (pg_search)"].append((time.perf_counter() - t0) * 1000)
        variants["ts_rank_cd websearch (AND)"].append([r[0] for r in a])
        variants["ts_rank_cd OR"].append([r[0] for r in b])
        variants["BM25 (pg_search)"].append([r[0] for r in c])
    out = {
        "pg_search": ver[0] if ver else None,
        "bm25_build_s": round(build_s, 2),
        "n": len(qs),
        "variants": {},
    }
    for name, lists in variants.items():
        rec50, rec10, hit50, empty = [], [], 0, 0
        for q, ids in zip(qs, lists, strict=True):
            gold = [m.Span(accession=g.accession, start=g.start, end=g.end) for g in q.gold]
            ret = spans_for(info, ids)
            rec50.append(m.recall_at_k(ret, gold, K))
            rec10.append(m.recall_at_k(ret, gold, 10))
            hit50 += m.hit_at_k(ret, gold, K)
            empty += not ids
        s = sorted(lat[name])
        out["variants"][name] = {
            "recall_at_50": round(m.mean(rec50), 4),
            "recall_at_10": round(m.mean(rec10), 4),
            "hit_at_50": hit50,
            "queries_with_no_rows": empty,
            "p50_ms": round(s[len(s) // 2], 2),
            "max_ms": round(s[-1], 2),
        }
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
