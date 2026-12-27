# ruff: noqa: T201
"""Judge hard negatives (review finding H7): claims that reuse the words and numbers of the
context but are not supported by it (wrong year, swapped direction, wrong scope, a total
assigned to one part). A naive "every number appears in the context" check would pass them.

  build   write eval/judge_hard_negatives.jsonl: each context is the real corpus chunk that
          holds an approved golden quote, the claim is written by hand (CASES below).
          Labels are draft until the owner sets label_status=approved.
  score   run the live judge once on every case (mode live: no cassette is written) and log
          the false-supported rate to MLflow (experiment filinglens-judge).

The false-supported rate is the share of hard negatives the judge marks `supported`.
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

from filinglens.config import get_settings
from filinglens.db import connect
from filinglens.eval.judge import judge_claim
from filinglens.llmops.client import LLMClient

PATH = Path("eval/judge_hard_negatives.jsonl")

# (golden question, text that locates the chunk, hand-written claim, label, what is wrong)
CASES: list[tuple[str, str, str, str, str]] = [
    ("q02", "Consolidated net sales for 2025 were $276.2 million",
     "Weyco's consolidated net sales for 2025 were $290.3 million, up 5% from $276.2 million "
     "in 2024.", "contradicted", "years swapped, direction reversed"),
    ("q04", "we employed 580 persons worldwide, of whom 413 were full-time",
     "As of December 31, 2024, Weyco had 580 full-time employees.",
     "contradicted", "total headcount reported as full-time"),
    ("q06", "The number of regular employees was 58 thousand",
     "ExxonMobil had 62 thousand regular employees at year-end 2025.",
     "contradicted", "2023 figure given for 2025"),
    ("q07", "increase production in the Permian Basin to approximately 2.5 Moebd",
     "ExxonMobil produced approximately 2.5 Moebd in the Permian Basin in 2025.",
     "not_in_context", "a 2030 target stated as 2025 output"),
    ("q12", "raised its quarterly dividend from $0.26 to $0.27",
     "Apple lowered its quarterly dividend from $0.27 to $0.26 per share in May 2026.",
     "contradicted", "direction reversed"),
    ("q15", "Our effective tax rates for 2025 and 2024 were 28.0% and 23.9%",
     "Weyco's effective tax rate for 2025 was 23.9%.",
     "contradicted", "2024 rate given for 2025"),
    ("q17", "Net sales at Florsheim Australia totaled $23.6 million in 2024",
     "Net sales at Florsheim Australia rose 20% to $29.6 million in 2024.",
     "contradicted", "decline stated as growth, wrong year's figure"),
    ("q20", "were classified as proved undeveloped",
     "About 36 percent of ExxonMobil's proved reserves, 7.0 GOEB, were classified as proved "
     "developed.", "contradicted", "undeveloped stated as developed"),
    ("q24", "Sales in our Retail segment constituted 13% of total net sales",
     "Weyco's Retail segment sales grew 13% in 2025.",
     "not_in_context", "share of sales stated as growth"),
    ("q11", "voluntary turnover rate was 5.8%",
     "In 2025, Johnson & Johnson's total employee turnover rate, voluntary and involuntary, "
     "was 5.8%.", "not_in_context", "voluntary rate stated as total"),
    ("q19", "had 318,512 employees globally",
     "JPMorganChase had 318,512 employees in the United States.",
     "not_in_context", "global headcount stated as U.S."),
    ("q25", "special cash dividend of $2.00 per share, for a total of $21.6 million",
     "Weyco's special cash dividend of $2.00 per share alone totaled $21.6 million.",
     "contradicted", "total of two dividends given to one"),
    ("q36", "| Book value per share |",
     "JPMorganChase's book value per share was $104.45 at December 31, 2025.",
     "contradicted", "2023 figure given for 2025"),
    ("q28", "| CET1 capital | 14.6% | 15.7% |",
     "JPMorganChase's CET1 capital ratio was 15.7% for 2025.",
     "contradicted", "2024 figure given for 2025"),
]  # fmt: skip


def build() -> None:
    conn = connect(vector=False)
    out = []
    for i, (qid, locator, claim, label, why) in enumerate(CASES, 1):
        row = conn.execute(
            "SELECT c.chunk_id, c.text FROM chunks c WHERE NOT c.is_toc AND c.text LIKE %s "
            "ORDER BY length(c.text) LIMIT 1",
            ["%" + locator + "%"],
        ).fetchone()
        if row is None:
            raise SystemExit(f"{qid}: no chunk holds {locator!r}")
        out.append({"id": f"h{i:02d}", "question_id": qid, "chunk_id": row[0],
                    "context": row[1], "claim": claim, "label": label, "why": why,
                    "kind": "hard_negative", "label_status": "draft"})  # fmt: skip
    PATH.write_text("\n".join(json.dumps(p, ensure_ascii=False) for p in out) + "\n", "utf-8")
    print(f"wrote {len(out)} cases to {PATH}")


def score() -> None:
    import mlflow

    cases = [json.loads(x) for x in PATH.read_text("utf-8").splitlines() if x.strip()]
    s = get_settings()
    client = LLMClient(mode="live")  # live only: hard negatives never write cassettes
    mlflow.set_tracking_uri(s.mlflow_tracking_uri)
    mlflow.set_experiment("filinglens-judge")
    with mlflow.start_run(run_name="judge-hard-negatives") as run:
        rid = run.info.run_id
        rows = []
        for c in cases:
            r = judge_claim(client, c["claim"], c["context"], uuid.uuid4().hex, rid)
            rows.append({"id": c["id"], "label": c["label"], "verdict": r.verdict,
                         "quote_failed": r.quote_failed, "parse_failed": r.parse_failed,
                         "why": c["why"]})  # fmt: skip
        n = len(rows)
        fs = [x for x in rows if x["verdict"] == "supported"]
        exact = sum(x["verdict"] == x["label"] for x in rows)
        res = {"n": n, "false_supported": len(fs), "false_supported_rate": len(fs) / n,
               "exact_label_match": exact, "judge_model": s.judge_model}  # fmt: skip
        mlflow.log_params({"judge_model": s.judge_model, "n": n, "labels": "draft"})
        mlflow.log_metrics({"false_supported_rate": len(fs) / n,
                            "exact_label_accuracy": exact / n})  # fmt: skip
        m, calls = client.mlflow_summary(rid)
        mlflow.log_metrics(m)
        mlflow.log_dict({"results": rows}, "hard_negatives.json")
        mlflow.log_dict({"calls": calls}, "llm_calls.json")
        res["run_id"] = rid
    print(json.dumps({**res, "false_supported_ids": [x["id"] for x in fs], "results": rows},
                     indent=1))  # fmt: skip


if __name__ == "__main__":
    build() if sys.argv[1:] == ["build"] else score()
