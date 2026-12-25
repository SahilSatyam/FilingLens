import json
from pathlib import Path

import pytest

from filinglens.eval.golden import (
    GoldSpan,
    Question,
    approved,
    dataset_hash,
    load_dataset,
    summarize,
    validate_offsets,
    write_dataset,
)

TEXT = "Alpha beta gamma. The company had net sales of $100 million in 2025. Delta."
QUOTE = "net sales of $100 million"
START = TEXT.index(QUOTE)


def q(**kw: object) -> Question:
    base: dict[str, object] = {
        "id": "q1",
        "question": "What were net sales in 2025?",
        "type": "lookup",
        "split": "dev",
        "status": "draft",
        "gold": [GoldSpan(accession="A", quote=QUOTE, start=START, end=START + len(QUOTE))],
    }
    base.update(kw)
    return Question.model_validate(base)


def test_offsets_ok_and_mismatch() -> None:
    assert validate_offsets([q()], {"A": TEXT}) == []
    bad = q(
        gold=[GoldSpan(accession="A", quote=QUOTE, start=START + 1, end=START + 1 + len(QUOTE))]
    )
    assert "does not match" in validate_offsets([bad], {"A": TEXT})[0]
    assert "unknown accession" in validate_offsets([q()], {"B": TEXT})[0]
    far = q(gold=[GoldSpan(accession="A", quote="x" * 10, start=900, end=910)])
    assert "past end" in validate_offsets([far], {"A": TEXT})[0]


def test_unanswerable_rules() -> None:
    with pytest.raises(ValueError):
        q(type="unanswerable")  # has gold
    with pytest.raises(ValueError):
        q(gold=[])  # answerable without gold
    assert q(type="unanswerable", gold=[]).gold == []


def test_extra_field_rejected() -> None:
    with pytest.raises(ValueError):
        Question.model_validate({**q().model_dump(), "chunk_ids": [1]})


def test_roundtrip_hash_and_approved_filter(tmp_path: Path) -> None:
    p = tmp_path / "v1.jsonl"
    a, b = q(id="a", status="approved"), q(id="b", split="test")
    write_dataset(p, [a, b])
    loaded = load_dataset(p)
    assert [x.id for x in loaded] == ["a", "b"]
    assert [x.id for x in approved(loaded)] == ["a"]
    assert [x.id for x in approved(loaded, "test")] == []
    h1 = dataset_hash(p, {"A": "h"})
    assert h1 == dataset_hash(p, {"A": "h"})
    assert h1 != dataset_hash(p, {"A": "other"})
    p.write_text(p.read_text() + "\n")
    assert h1 != dataset_hash(p, {"A": "h"})
    assert summarize(loaded)["status:approved"] == 1


def test_duplicate_ids_rejected(tmp_path: Path) -> None:
    p = tmp_path / "d.jsonl"
    line = json.dumps(q().model_dump(mode="json"))
    p.write_text(line + "\n" + line + "\n")
    with pytest.raises(ValueError):
        load_dataset(p)


def test_committed_golden_set_matches_frozen_text() -> None:
    """Every gold quote in eval/golden/v1.jsonl equals the filing text at its offsets. [R38]"""
    from pathlib import Path

    import pytest

    from filinglens.eval.frozen import all_frozen_texts
    from filinglens.eval.golden import load_dataset, summarize, validate_offsets

    raw = Path("data/raw")
    if not raw.exists() or not any(raw.glob("*.html.gz")):
        pytest.skip("raw filings not cached in data/raw")
    qs = load_dataset(Path("eval/golden/v1.jsonl"))
    texts = {a: t for a, (t, _) in all_frozen_texts().items()}
    assert validate_offsets(qs, texts) == []
    s = summarize(qs)
    assert s["total"] == 40 and s["split:dev"] == 10 and s["split:test"] == 30
    assert s["type:unanswerable"] >= 4


def test_dataset_hash_ignores_line_endings(tmp_path: Path) -> None:
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    a.write_bytes(b'{"x": 1}\n{"y": 2}\n')
    b.write_bytes(b'{"x": 1}\r\n{"y": 2}\r\n')
    assert dataset_hash(a, {"A": "h"}) == dataset_hash(b, {"A": "h"})
