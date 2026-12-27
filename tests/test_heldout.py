"""Held-out set (finding H1): file shape and draft handling. No database, no LLM."""

from __future__ import annotations

from pathlib import Path

from filinglens.eval.golden import load_dataset
from filinglens.eval.heldout import DATASET, select

V1 = Path("eval/golden/v1.jsonl")


def test_heldout_file_is_separate_draft_and_about_new_filings() -> None:
    qs = load_dataset(DATASET)
    assert len(qs) == 20 and all(q.status == "draft" and q.split == "test" for q in qs)
    assert sum(q.type == "unanswerable" for q in qs) == 3
    v1_accessions = {g.accession for q in load_dataset(V1) for g in q.gold}
    held = {g.accession for q in qs for g in q.gold}
    assert held == {"0001193125-26-323660", "0001045810-26-000021"}
    assert not held & v1_accessions  # no tuned filing appears in the held-out set
    assert not {q.question for q in qs} & {q.question for q in load_dataset(V1)}


def test_drafts_count_only_when_asked() -> None:
    qs = load_dataset(DATASET)
    assert select(qs, include_draft=False) == []
    assert select(qs, include_draft=True) == qs
