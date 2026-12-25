# ruff: noqa: T201
"""T3.8: build and score the judge calibration set.

  build  make eval/judge_calibration.jsonl from the e2e run answers (labels are DRAFT; the
         owner must check every label and set label_status=approved)
  score  run the judge on each pair and report agreement against the labels

Pair kinds: genuine (a real claim and its cited chunks), perturbed (one number in the claim is
changed, label contradicted), mismatched (claim paired with a chunk from another filing, label
not_in_context). Draft labels for genuine pairs: supported when every number in the claim occurs
in the context, else not_in_context.
"""

from __future__ import annotations

import json
import random
import re
import sys
import uuid
from pathlib import Path

from filinglens.db import connect
from filinglens.eval.judge import agreement, judge_claim
from filinglens.llmops.client import LLMClient

PATH = Path("eval/judge_calibration.jsonl")
NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def perturb(claim: str, ctx: str) -> str | None:
    for n in NUM.findall(claim):
        if n in ctx and len(n) >= 2:
            digits = [c for c in n if c.isdigit()]
            last = int(digits[-1])
            new = n[: n.rfind(digits[-1])] + str((last + 3) % 10) + n[n.rfind(digits[-1]) + 1 :]
            return claim.replace(n, new, 1)
    return None


def build(run_id: str) -> None:
    conn = connect()
    rows = conn.execute(
        "SELECT question_id, answer FROM eval_results WHERE run_id = %s ORDER BY question_id",
        [run_id],
    ).fetchall()
    rng = random.Random(1234)
    pairs: list[dict[str, object]] = []
    all_chunks = conn.execute(
        "SELECT c.chunk_id, f.ticker, c.text FROM chunks c JOIN filings f USING (filing_id) "
        "WHERE NOT c.is_toc AND length(c.text) > 300 ORDER BY c.chunk_id"
    ).fetchall()
    for qid, ans in rows:
        for claim in ans["claims"]:
            ids = sorted({c["chunk_id"] for c in claim["citations"]})
            ctx = "\n\n".join(
                conn.execute("SELECT text FROM chunks WHERE chunk_id = %s", [i]).fetchone()[0]  # type: ignore[index]
                for i in ids
            )
            nums = NUM.findall(claim["text"])
            lab = "supported" if all(n in ctx for n in nums) else "not_in_context"
            base = {"question_id": qid, "context": ctx, "label_status": "draft"}
            pairs.append({**base, "kind": "genuine", "claim": claim["text"], "label": lab})
            p = perturb(claim["text"], ctx)
            if p:
                pairs.append({**base, "kind": "perturbed", "claim": p, "label": "contradicted"})
            tk = claim["citations"][0]["ticker"]
            other = rng.choice([c for c in all_chunks if c[1] != tk])
            pairs.append({**base, "kind": "mismatched", "claim": claim["text"],
                          "context": other[2], "label": "not_in_context"})  # fmt: skip
    rng.shuffle(pairs)
    pairs = pairs[:48]
    for i, p in enumerate(pairs, 1):
        p["id"] = f"j{i:02d}"
    PATH.write_text("\n".join(json.dumps(p, ensure_ascii=False) for p in pairs) + "\n", "utf-8")
    kinds = {k: sum(p["kind"] == k for p in pairs) for k in ("genuine", "perturbed", "mismatched")}
    print(len(pairs), kinds)


def score() -> None:
    pairs = [json.loads(line) for line in PATH.read_text("utf-8").splitlines() if line.strip()]
    client = LLMClient(mode="record")
    pred, gold = [], []
    miss = []
    for p in pairs:
        r = judge_claim(client, p["claim"], p["context"], uuid.uuid4().hex)
        pred.append(r.verdict)
        gold.append(p["label"])
        if r.verdict != p["label"]:
            miss.append((p["id"], p["kind"], p["label"], r.verdict))
    a = agreement(pred, gold)
    by_kind = {}
    for k in ("genuine", "perturbed", "mismatched"):
        idx = [i for i, p in enumerate(pairs) if p["kind"] == k]
        by_kind[k] = [sum(pred[i] == gold[i] for i in idx), len(idx)]
    print(json.dumps({**a, "by_kind_correct_total": by_kind, "disagreements": miss}, indent=1))


if __name__ == "__main__":
    build(sys.argv[2]) if sys.argv[1] == "build" else score()
