"""Judge: per-claim enum verdicts with evidence quotes that code verifies. Scores are computed
in code, not by the LLM. [R42, R43]

Results are cached by input hash through the client's record mode (cassettes).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from filinglens.config import get_settings
from filinglens.llmops.client import LLMClient
from filinglens.llmops.prompts import JUDGE, load_prompt
from filinglens.verify import normalize

VerdictName = Literal["supported", "contradicted", "not_in_context"]


class _Raw(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: VerdictName
    evidence_quote: str | None = None


class JudgeResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    verdict: VerdictName
    evidence_quote: str | None
    quote_failed: (
        bool  # the model gave a quote that is not in the context, so verdict was downgraded
    )
    parse_failed: bool


def judge_claim(
    client: LLMClient,
    claim: str,
    context: str,
    trace_id: str,
    run_id: str | None = None,
) -> JudgeResult:
    system, version = load_prompt(JUDGE)
    user = f"Claim:\n{claim}\n\nContext:\n{context}\n\nReturn the JSON object now."
    raw: _Raw | None = None
    for _ in range(2):
        r = client.chat_json(
            purpose="judge",
            model=get_settings().judge_model,
            system=system,
            user=user,
            prompt_version=version,
            trace_id=trace_id,
            run_id=run_id,
            max_tokens=2000,
        )
        try:
            raw = _Raw.model_validate(json.loads(r.content))
            break
        except (ValidationError, ValueError):
            raw = None
    if raw is None:
        return JudgeResult(
            verdict="not_in_context", evidence_quote=None, quote_failed=False, parse_failed=True
        )
    if raw.verdict == "not_in_context":
        return JudgeResult(
            verdict="not_in_context", evidence_quote=None, quote_failed=False, parse_failed=False
        )
    ok = bool(raw.evidence_quote) and normalize(raw.evidence_quote or "") in normalize(context)
    if not ok:  # an unverifiable quote cannot support or contradict anything
        return JudgeResult(
            verdict="not_in_context", evidence_quote=raw.evidence_quote,
            quote_failed=True, parse_failed=False,
        )  # fmt: skip
    return JudgeResult(
        verdict=raw.verdict,
        evidence_quote=raw.evidence_quote,
        quote_failed=False,
        parse_failed=False,
    )


def groundedness(verdicts: Sequence[VerdictName]) -> float:
    """Share of claims judged `supported`. Computed in code."""
    return sum(v == "supported" for v in verdicts) / len(verdicts) if verdicts else 0.0


def agreement(pred: Sequence[str], gold: Sequence[str]) -> dict[str, float]:
    """Accuracy and Cohen's kappa between judge verdicts and hand labels."""
    if len(pred) != len(gold) or not gold:
        raise ValueError("need equal, non-empty label lists")
    n = len(gold)
    acc = sum(p == g for p, g in zip(pred, gold, strict=True)) / n
    labels = sorted(set(pred) | set(gold))
    pe = sum(
        (sum(p == lab for p in pred) / n) * (sum(g == lab for g in gold) / n) for lab in labels
    )
    kappa = 1.0 if pe == 1.0 else (acc - pe) / (1 - pe)
    return {"n": float(n), "accuracy": acc, "kappa": kappa}
