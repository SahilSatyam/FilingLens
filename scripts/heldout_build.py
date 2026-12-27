# ruff: noqa: T201
"""Build eval/golden/heldout_v1.jsonl: held-out questions on filings added with the refresh API
(Microsoft FY2026 and NVIDIA FY2026 10-Ks), which played no part in tuning (finding H1).

Each quote must be an exact substring of the frozen filing text; offsets come from the text,
never typed by hand. A passage the filing repeats word for word in two Items gets a gold span
for each copy. Rows are written as status=draft: the owner reviews and approves.

    python scripts/heldout_build.py          (DATABASE_URL and data/raw must hold both filings)
"""

from __future__ import annotations

import sys
from pathlib import Path

from filinglens.eval.frozen import load_frozen_text
from filinglens.eval.golden import GoldSpan, Question, write_dataset

OUT = Path("eval/golden/heldout_v1.jsonl")
MSFT = "0001193125-26-323660"
NVDA = "0001045810-26-000021"

# (id, type, question, accession or None, quotes, note)
ROWS: list[tuple[str, str, str, str | None, list[str], str]] = [
    ("h01", "lookup", "How many people did Microsoft employ full time as of June 30, 2026?",
     MSFT, ["As of June 30, 2026, we employed approximately 223,000 people on a full-time basis, "
            "121,000 in the U.S. and 102,000 internationally."], "headcount"),
    ("h02", "lookup", "How many registered holders of record of Microsoft common stock were "
     "there in July 2026?", MSFT,
     ["On July 23, 2026, there were 74,199 registered holders of record of our common stock."],
     "holders"),
    ("h03", "lookup", "What was Microsoft Cloud revenue in fiscal year 2026?", MSFT,
     ["Microsoft Cloud revenue increased 27% to $214.4 billion."], "cloud revenue"),
    ("h04", "lookup", "How much did Microsoft's commercial remaining performance obligation grow "
     "in fiscal year 2026?", MSFT,
     ["Commercial remaining performance obligation increased 84% to $678 billion."], "RPO"),
    ("h05", "lookup", "What were Microsoft's effective tax rates for fiscal years 2026 and 2025?",
     MSFT, ["Our effective tax rate for fiscal years 2026 and 2025 was 19% and 18%, "
            "respectively."], "tax rate"),
    ("h06", "lookup", "How much did LinkedIn revenue grow in fiscal year 2026?", MSFT,
     ["LinkedIn revenue increased 11%."], "LinkedIn"),
    ("h07", "table", "What was Microsoft's total revenue in fiscal year 2026?", MSFT,
     ["| Total revenue | 331,839 | 281,724 | 245,122 |"], "income statement"),
    ("h08", "table", "What was Microsoft's net income in fiscal year 2026 and how much did it "
     "change from fiscal year 2025?", MSFT, ["| Net income | 133,749 | 101,832 | 31% |"],
     "net income"),
    ("h09", "table", "How much did Microsoft spend on research and development in fiscal year "
     "2026?", MSFT, ["| Research and development | $35,562 | $32,488 | 9% |"], "R&D"),
    ("h10", "table", "What dividend per share did Microsoft declare on June 10, 2026?", MSFT,
     ["| Declaration Date June 10, 2026 | Record Date August 20, 2026 | Payment Date September "
      "10, 2026 | $Dividend Per Share 0.91 |"], "dividend"),
    ("h11", "lookup", "How many employees did NVIDIA have at the end of fiscal year 2026?", NVDA,
     ["As of the end of fiscal year 2026, we had approximately 42,000 employees in 38 countries"],
     "headcount"),
    ("h12", "lookup", "What was NVIDIA's revenue for fiscal year 2026?", NVDA,
     ["Revenue for fiscal year 2026 was $215.9 billion, up 65% from a year ago."], "revenue"),
    ("h13", "lookup", "How much did NVIDIA's Data Center revenue grow in fiscal year 2026?", NVDA,
     ["Data Center revenue for fiscal year 2026 was up 68% from a year ago."], "data center"),
    ("h14", "lookup", "How many shares did NVIDIA repurchase in fiscal year 2026, and for how "
     "much?", NVDA, ["In fiscal year 2026, we repurchased 282 million shares of our common stock "
                     "for $40.4 billion."], "buyback"),
    ("h15", "lookup", "How much share repurchase authorization did NVIDIA have left as of "
     "January 25, 2026?", NVDA,
     ["As of January 25, 2026, we were authorized, subject to certain specifications, to "
      "repurchase up to $58.5 billion of our common stock."], "authorization"),
    ("h16", "table", "What were NVIDIA's research and development expenses in fiscal year 2026?",
     NVDA, ["| Research and development | $18,497 | $12,914 | $5,583 | 43% |"], "R&D"),
    ("h17", "table", "How much revenue did NVIDIA's Automotive market platform generate in "
     "fiscal year 2026?", NVDA, ["| Automotive | 2,349 | 1,694 | 1,091 |"], "automotive"),
    ("h18", "unanswerable", "What was Microsoft's total revenue in fiscal year 2030?", None, [],
     "future year"),
    ("h19", "unanswerable", "How many Xbox consoles did Microsoft sell in fiscal year 2026?",
     None, [], "units not disclosed"),
    ("h20", "unanswerable", "What was NVIDIA's net income for fiscal year 2030?", None, [],
     "future year"),
]  # fmt: skip


def main() -> None:
    texts = {a: load_frozen_text(a)[0] for a in (MSFT, NVDA)}
    qs: list[Question] = []
    errs: list[str] = []
    for qid, typ, question, acc, quotes, note in ROWS:
        gold = []
        for quote in quotes:
            assert acc is not None
            i = texts[acc].find(quote)
            if i < 0:
                errs.append(f"{qid}: quote not found: {quote[:60]!r}")
            while i >= 0:  # a passage repeated in two Items gives one gold span per copy
                gold.append(GoldSpan(accession=acc, quote=quote, start=i, end=i + len(quote)))
                i = texts[acc].find(quote, i + 1)
        if quotes and not gold:
            continue
        qs.append(Question(id=qid, question=question, type=typ, split="test",  # type: ignore[arg-type]
                           status="draft", gold=gold, note=note))  # fmt: skip
    if errs:
        print("\n".join(errs))
        sys.exit(1)
    write_dataset(OUT, qs)
    print(f"wrote {len(qs)} draft questions to {OUT}")


if __name__ == "__main__":
    main()
