from __future__ import annotations

from filinglens.ingest.parser import (
    check_items,
    html_to_text_lxml,
    normalize_markdown,
    split_items_fallback,
)


def test_normalize_markdown_unescapes_cleans_tables_and_drops_page_noise() -> None:
    md = (
        "**Item 7\\. Management’s Discussion**\n\n"
        "Net sales rose 5\\.0\\% to \\$1\\.2 billion\\.\n\n"
        "Apple Inc\\. | 2026 Form 10\\-K | 24\n\n"
        "|  | 2026 | 2026 | 2025 |\n| --- | --- | --- | --- |\n"
        "| Sales | $ | 100 | 90 |\n| Change | (5 | ) |  |\n"
    )
    out = normalize_markdown(md)
    assert out.startswith("Item 7. Management’s Discussion")
    assert "Net sales rose 5.0% to $1.2 billion." in out
    assert "Form 10-K | 24" not in out
    assert "| 2026 | 2025 |" in out  # empty and repeated cells dropped
    assert "| Sales | $100 | 90 |" in out  # lone $ glued to its number
    assert "| Change | (5) |" in out


def test_fallback_skips_toc_and_takes_real_heading() -> None:
    body = "Real business text. " * 80
    text = (
        "TABLE OF CONTENTS\nItem 1. Business 3\nItem 1A. Risk Factors 8\n"
        f"Item 1. Business\n{body}\nItem 1A. Risk Factors\n{body}\nItem 2. Properties\nNone."
    )
    items = dict(split_items_fallback(text))
    assert set(items) == {"1", "1A", "2"}
    assert len(items["1"]) > 1000 and len(items["1A"]) > 1000


def test_html_to_text_lxml_rows_and_blocks() -> None:
    html = (
        "<html><body><p>Item 7. MD&amp;A</p><script>x=1</script>"
        "<table><tr><td>Revenue</td><td>100</td></tr><tr><td></td></tr></table></body></html>"
    )
    t = html_to_text_lxml(html)
    assert "Item 7. MD&A" in t and "x=1" not in t
    assert "| Revenue | 100 |" in t


def test_check_items_flags_core_and_stub_items() -> None:
    big = "x" * 1500
    ok = [
        ("1", big),
        ("1A", big),
        ("7", big),
        ("8", big),
        ("1B", "Item 1B. None"),
        ("4", "Item 4. Not applicable"),
    ]
    assert check_items(ok) == ([], False)
    warnings, review = check_items([("1", big), ("1A", "short"), ("7", big), ("2", "Item 2")])
    assert review
    assert any("core Item 1A" in w for w in warnings)
    assert any("core Item 8" in w for w in warnings)
    assert any("Item 2 short" in w for w in warnings)


def test_page_footer_table_rows_are_dropped() -> None:
    md = (
        "| JPMorgan Chase & Co./2025 Form 10-K | 137 |\n"
        "| 282 | JPMorgan Chase & Co./2025 Form 10-K |\n"
    )
    assert normalize_markdown(md) == ""
