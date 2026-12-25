# ruff: noqa: T201
"""M3 checks 1 and 2 against a running API: schema-valid answers, every quote a verbatim
substring of its cited chunk (read from the database, independent of the verifier), and all
unanswerable questions answered `not_disclosed` with no figures.

  python scripts/m3_check_answers.py [--url http://127.0.0.1:8000]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import httpx

from filinglens.db import connect
from filinglens.eval.golden import approved, load_dataset
from filinglens.schemas import DiligenceAnswer

URL = sys.argv[sys.argv.index("--url") + 1] if "--url" in sys.argv else "http://127.0.0.1:8000"
fold = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "\u00a0": " "})


def flat(s: str) -> str:
    return re.sub(r"\s+", " ", s.translate(fold)).strip()


def main() -> int:
    qs = approved(load_dataset(Path("eval/golden/v1.jsonl")))
    answerable = [q for q in qs if q.type != "unanswerable"]
    sample = [answerable[i] for i in (0, 9, 14, 21, 30)]  # spread over types and filings
    unans = [q for q in qs if q.type == "unanswerable"]
    conn = connect()
    bad = 0
    for q in sample + unans:
        r = httpx.post(f"{URL}/v1/diligence/query", json={"question": q.question}, timeout=120)
        if r.status_code != 200:
            print(q.id, "HTTP", r.status_code)
            bad += 1
            continue
        a = DiligenceAnswer.model_validate(r.json())  # schema check
        n_quotes = n_ok = 0
        for c in a.claims:
            for ct in c.citations:
                n_quotes += 1
                row = conn.execute(
                    "SELECT text FROM chunks WHERE chunk_id=%s", [ct.chunk_id]
                ).fetchone()
                n_ok += bool(row) and flat(ct.quote) in flat(row[0])
        figures = bool(re.search(r"\d", (a.summary or "") + " ".join(c.text for c in a.claims)))
        ok = n_ok == n_quotes and (
            q.type != "unanswerable" or (a.status == "not_disclosed" and not figures)
        )
        bad += not ok
        print(
            f"{q.id} {q.type:13} {a.status:13} quotes {n_ok}/{n_quotes} "
            f"figures={figures} {'OK' if ok else 'FAIL'}"
        )
    print("FAILURES:", bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
