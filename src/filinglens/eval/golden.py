"""Golden set: schema, loader, hash and gold-offset validator. [R37-R39, R44]

Gold evidence is a quote plus character offsets into the frozen normalized filing text
(the text whose sha256 is `filings.text_sha256`). It never refers to chunk IDs.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

QuestionType = Literal["lookup", "table", "multi_section", "cross_year", "unanswerable"]
Split = Literal["dev", "test"]
Status = Literal["draft", "approved"]


class GoldSpan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    accession: str
    quote: str = Field(min_length=10)
    start: int = Field(ge=0)
    end: int = Field(gt=0)

    @model_validator(mode="after")
    def _order(self) -> GoldSpan:
        if self.end <= self.start:
            raise ValueError("end must be greater than start")
        return self


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    question: str = Field(min_length=8)
    type: QuestionType
    split: Split
    status: Status
    gold: list[GoldSpan]
    note: str | None = None

    @model_validator(mode="after")
    def _gold_matches_type(self) -> Question:
        if self.type == "unanswerable" and self.gold:
            raise ValueError(f"{self.id}: unanswerable question must have no gold")
        if self.type != "unanswerable" and not self.gold:
            raise ValueError(f"{self.id}: answerable question needs gold")
        return self


def load_dataset(path: Path) -> list[Question]:
    qs: list[Question] = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            qs.append(Question.model_validate_json(line))
        except ValueError as e:
            raise ValueError(f"{path}:{n}: {e}") from e
    ids = [q.id for q in qs]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate question ids")
    return qs


def approved(qs: list[Question], split: Split | None = None) -> list[Question]:
    """Only approved rows count. Draft rows never reach a gate. [R39]"""
    return [q for q in qs if q.status == "approved" and (split is None or q.split == split)]


def dataset_hash(path: Path, text_hashes: Mapping[str, str]) -> str:
    """sha256 over the dataset file and the sorted (accession, text hash) pairs. [R44]

    Line endings are normalized to LF first, so a Windows checkout (CRLF) and a Linux checkout
    give the same hash."""
    h = hashlib.sha256()
    h.update(path.read_bytes().replace(b"\r\n", b"\n"))
    for acc in sorted(text_hashes):
        h.update(f"\n{acc}={text_hashes[acc]}".encode())
    return h.hexdigest()


def validate_offsets(qs: list[Question], texts: Mapping[str, str]) -> list[str]:
    """Every gold quote must equal the frozen text at its offsets. Returns error strings."""
    errors: list[str] = []
    for q in qs:
        for g in q.gold:
            text = texts.get(g.accession)
            if text is None:
                errors.append(f"{q.id}: unknown accession {g.accession}")
            elif g.end > len(text):
                errors.append(f"{q.id}: span {g.start}-{g.end} past end of text ({len(text)})")
            elif text[g.start : g.end] != g.quote:
                errors.append(f"{q.id}: quote does not match text at {g.start}-{g.end}")
    return errors


def write_dataset(path: Path, qs: list[Question]) -> None:
    lines = [json.dumps(q.model_dump(mode="json"), ensure_ascii=False) for q in qs]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def summarize(qs: list[Question]) -> dict[str, int]:
    out: dict[str, int] = {"total": len(qs)}
    for q in qs:
        for key in (f"split:{q.split}", f"type:{q.type}", f"status:{q.status}"):
            out[key] = out.get(key, 0) + 1
    return out
