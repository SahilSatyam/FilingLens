# ruff: noqa: T201
"""Golden-set helper. Quotes are located in the frozen text, never typed as offsets.

check FILE...  verify each draft line: quote is an exact, unique substring of its filing.
build FILE...  write eval/golden/v1.jsonl (status=draft, deterministic ids and splits).

Draft line (JSON): {"question", "type", "accession" (or null when unanswerable),
                    "quotes": [str, ...], "note"}. Cross-year drafts carry one quote per
                    filing as {"accession": ..., "quote": ...} objects in "evidence".
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from filinglens.eval.frozen import all_frozen_texts
from filinglens.eval.golden import GoldSpan, Question, summarize, validate_offsets, write_dataset

OUT = Path("eval/golden/v1.jsonl")


def _texts() -> dict[str, str]:
    cache = os.environ.get("FROZEN_TEXT_DIR")
    if cache:
        return {p.stem: p.read_bytes().decode("utf-8") for p in Path(cache).glob("*.txt")}
    return {a: t for a, (t, _) in all_frozen_texts().items()}


def _spans(d: dict[str, object], texts: dict[str, str]) -> tuple[list[GoldSpan], list[str]]:
    errs: list[str] = []
    spans: list[GoldSpan] = []
    ev = d.get("evidence")
    if ev is None:
        ev = [{"accession": d.get("accession"), "quote": q} for q in d.get("quotes") or []]  # type: ignore[attr-defined]
    for e in ev:  # type: ignore[attr-defined]
        acc, quote = e["accession"], e["quote"]
        t = texts.get(acc)
        if t is None:
            errs.append(f"unknown accession {acc}")
            continue
        n = t.count(quote)
        if n != 1:
            errs.append(f"quote found {n} times in {acc}: {quote[:60]!r}")
            continue
        if not 10 <= len(quote) <= 600:
            errs.append(f"quote length {len(quote)} outside 10..600: {quote[:40]!r}")
            continue
        i = t.index(quote)
        spans.append(GoldSpan(accession=acc, quote=quote, start=i, end=i + len(quote)))
    return spans, errs


def _read(files: list[str]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for f in files:
        for line in Path(f).read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows


def main(argv: list[str]) -> int:
    cmd, files = argv[0], argv[1:]
    texts = _texts()
    rows = _read(files)
    bad = 0
    built: list[tuple[dict[str, object], list[GoldSpan]]] = []
    for i, d in enumerate(rows, 1):
        spans, errs = _spans(d, texts)
        if d.get("type") == "unanswerable":
            spans = []
        elif not spans and not errs:
            errs.append("no evidence")
        if errs:
            bad += 1
            print(f"line {i} [{str(d.get('question'))[:50]}]: " + "; ".join(errs))
        else:
            built.append((d, spans))
    print(f"{len(built)} ok, {bad} bad")
    if cmd == "check" or bad:
        return 1 if bad else 0
    built.sort(
        key=lambda b: (str(b[0]["type"]), str(b[0].get("accession") or ""), str(b[0]["question"]))
    )
    qs: list[Question] = []
    for n, (d, spans) in enumerate(built):
        qs.append(
            Question(
                id=f"q{n + 1:02d}",
                question=str(d["question"]),
                type=d["type"],  # type: ignore[arg-type]
                split="dev" if n % 4 == 0 else "test",
                status="draft",
                gold=spans,
                note=str(d["note"]) if d.get("note") else None,
            )
        )
    errs = validate_offsets(qs, texts)
    if errs:
        print("\n".join(errs))
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    write_dataset(OUT, qs)
    print(summarize(qs))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

