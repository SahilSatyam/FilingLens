"""Chunker unit tests on hand-built Item text (whitespace token counter)."""

from __future__ import annotations

from filinglens.ingest.chunker import Chunker, find_units, is_toc_chunk
from filinglens.ingest.parser import ParsedItem


def words(s: str) -> int:
    return len(s.split())


def item(text: str, item_no: str = "7", start: int = 100) -> ParsedItem:
    return ParsedItem(
        item=item_no, title="t", text=text, start_char=start, end_char=start + len(text)
    )


def chunks_of(text: str, item_no: str = "7") -> list:  # type: ignore[type-arg]
    return Chunker(words).chunk_item(item(text, item_no), "ACME", 2025, "0000000000-25-000001")


def test_table_with_units_is_one_chunk_with_caption_and_footnote() -> None:
    text = (
        "Item 7. MD&A\n\n"
        "Results\n\n"
        "Revenue grew because of volume.\n\n"
        "CONSOLIDATED STATEMENTS OF INCOME\n\n"
        "(In millions)\n\n"
        "| Line | 2025 | 2024 |\n| --- |\n| Revenue | 100 | 90 |\n| Net income | 10 | 8 |\n\n"
        "(1) Includes a one-time gain.\n\n"
        "After the table, prose continues here."
    )
    cs = chunks_of(text)
    tables = [c for c in cs if c.kind == "table"]
    assert len(tables) == 1
    t = tables[0]
    assert "CONSOLIDATED STATEMENTS OF INCOME" in t.text  # caption
    assert "(In millions)" in t.text and t.units == "in millions"
    assert "| Revenue | 100 | 90 |" in t.text
    assert "(1) Includes a one-time gain." in t.text  # footnote attached
    assert t.embed_text.startswith("ACME 10-K FY2025 > Item 7 > ")
    # offsets point into the normalized text (item start 100) and slice back to the text
    assert text[t.start_char - 100 : t.end_char - 100] == t.text


def test_table_over_limit_splits_by_rows_and_repeats_header_units_footnote() -> None:
    rows = "\n".join(f"| Row {i} (a) | {i} | {i * 2} |" for i in range(200))
    text = (
        "Item 8. Financial Statements\n\n(in thousands)\n\n"
        f"| Name | 2025 | 2024 |\n| --- |\n{rows}\n\n(a) Footnote about rows.\n"
    )
    cs = chunks_of(text, "8")
    parts = [c for c in cs if c.kind == "table_part"]
    assert len(parts) > 1
    for p in parts:
        assert "| Name | 2025 | 2024 |" in p.text  # header repeated
        assert "(in thousands)" in p.text
        assert p.units == "in thousands"
        assert "(a) Footnote about rows." in p.text
        assert words(p.text) <= 480
    # every row appears exactly once across parts
    body = "\n".join(p.text for p in parts)
    assert all(body.count(f"| Row {i} (a) |") == 1 for i in range(200))


def test_chunk_never_crosses_item_boundary() -> None:
    long_para = " ".join(f"Sentence number {i} says something useful." for i in range(300))
    a = item("Item 1. Business\n\n" + long_para, "1", start=0)
    b = item("Item 1A. Risk Factors\n\n" + long_para, "1A", start=a.end_char + 2)
    ch = Chunker(words)
    for it in (a, b):
        cs = ch.chunk_item(it, "ACME", 2025, "acc")
        assert len(cs) > 2
        assert all(it.start_char <= c.start_char < c.end_char <= it.end_char for c in cs)
        assert all(c.item == it.item for c in cs)


def test_prose_size_overlap_and_determinism() -> None:
    para = " ".join(f"Sentence number {i} says something useful." for i in range(400))
    cs = chunks_of("Item 1. Business\n\n" + para, "1")
    assert all(words(c.text) <= 450 for c in cs)
    assert cs[0].end_char > cs[1].start_char  # small overlap
    assert [c.chunk_hash for c in cs] == [
        c.chunk_hash for c in chunks_of("Item 1. Business\n\n" + para, "1")
    ]
    # hash depends on the chunker version
    v2 = Chunker(words, version="c2").chunk_item(
        item("Item 1. Business\n\n" + para, "1"), "A", 1, "x"
    )
    assert {c.chunk_hash for c in v2}.isdisjoint(c.chunk_hash for c in cs)


def test_units_detection() -> None:
    assert find_units("(In millions, except per share)") == "in millions, except per share"
    assert find_units("Amounts in thousands") == "amounts in thousands"
    assert find_units("no units here | 1 | 2") is None


def test_toc_detection() -> None:
    toc = (
        "Part I\nItem 1. Business 3\nItem 1A. Risk Factors 8\n"
        "Item 2. Properties 20\nItem 3. Legal 21"
    )
    assert is_toc_chunk(toc)
    assert is_toc_chunk("Information required by this Item is incorporated by reference.")
    assert not is_toc_chunk("Revenue was $1,234 million, an increase of 5% over the prior year.")
