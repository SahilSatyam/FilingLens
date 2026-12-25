"""Split a 10-K into Items. edgartools first, a regex-on-lxml-text fallback second.

The normalized filing text is the Item texts joined by a blank line. All offsets
(sections, chunks, later gold quotes) are character offsets into that text.
"""

from __future__ import annotations

import hashlib
import re
from typing import Literal

from lxml import html as lxml_html
from pydantic import BaseModel, ConfigDict

from filinglens.logging import get_logger

log = get_logger(__name__)

CORE_ITEMS = ("1", "1A", "7", "8")
CORE_MIN_CHARS = 1000  # an Item 1/1A/7/8 under this is treated as a parse failure
SHORT_ITEM_CHARS = 100  # other Items under this warn unless they say "none"/"not applicable"
_STUB_OK = re.compile(r"\b(none|not applicable|reserved|omitted|not required)\b", re.IGNORECASE)
_PAGE_FOOTER = re.compile(r"^.{0,80}\|\s*(\d{4}\s+)?(Form\s+)?10-?K\s*\|\s*\d{1,3}$", re.IGNORECASE)
_PAGE_ROW = re.compile(
    r"^\|[^|]{0,80}Form 10-?K[^|]{0,20}\|\s*\d{1,3}\s*\||^\|\s*\d{1,3}\s*\|[^|]{0,80}Form 10-?K",
    re.I,
)
_BARE_PAGE = re.compile(r"^(page\s+)?\d{1,3}$", re.IGNORECASE)
_ESCAPED = re.compile(r"\\([^\w\s])")


class ParsedItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    item: str
    title: str
    text: str
    start_char: int
    end_char: int


class ParsedFiling(BaseModel):
    model_config = ConfigDict(frozen=True)

    method: Literal["edgartools", "lxml_fallback"]
    text: str
    items: list[ParsedItem]
    warnings: list[str]
    needs_review: bool

    @property
    def text_sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


def _clean_row(line: str) -> str:
    """Drop empty and repeated (colspan) cells, glue a lone '$' to its number, and a lone
    ')' or '%' to the previous cell, so a table row reads as one value per column."""
    cells = [re.sub(r"\s+", " ", c).strip() for c in line.strip().strip("|").split("|")]
    if cells and all(re.fullmatch(r":?-{3,}:?", c) or not c for c in cells):
        return "| --- |"
    out: list[str] = []
    for c in cells:
        if not c:
            continue
        if out and c in (")", "%", ")%"):
            out[-1] += c
        elif out and out[-1] == "$":
            out[-1] = "$" + c
        elif out and c == out[-1] and len(c) > 3:
            continue
        else:
            out.append(c)
    row = "| " + " | ".join(out) + " |" if out else ""
    return "" if _PAGE_ROW.search(row) else row


def normalize_markdown(md: str) -> str:
    """Turn edgartools markdown into plain blocks: headings keep their words, tables keep pipes."""
    out: list[str] = []
    for raw in md.replace("\r", "").split("\n"):
        line = _ESCAPED.sub(r"\1", raw).replace("\xa0", " ")
        if line.lstrip().startswith("|"):
            row = _clean_row(line)
            if row:
                out.append(row)
            continue
        line = re.sub(r"[ \t]+", " ", line).strip()
        line = re.sub(r"^\*{1,3}(.+?)\*{1,3}$", r"\1", line)  # whole-line bold/italic
        line = line.replace("**", "")
        if not line:
            out.append("")
        elif _PAGE_FOOTER.match(line) or _BARE_PAGE.match(line):
            continue
        else:
            out.append(line)
    text = "\n".join(out)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _title_of(text: str) -> str:
    return text.split("\n", 1)[0].strip()[:200]


def _assemble(
    method: Literal["edgartools", "lxml_fallback"], pairs: list[tuple[str, str]]
) -> ParsedFiling:
    items: list[ParsedItem] = []
    pos = 0
    parts: list[str] = []
    for item, text in pairs:
        if parts:
            pos += 2  # the "\n\n" separator
        items.append(
            ParsedItem(
                item=item,
                title=_title_of(text),
                text=text,
                start_char=pos,
                end_char=pos + len(text),
            )
        )
        parts.append(text)
        pos += len(text)
    return ParsedFiling(
        method=method, text="\n\n".join(parts), items=items, warnings=[], needs_review=False
    )


def _item_sort_key(item: str) -> tuple[int, str]:
    m = re.match(r"(\d+)(.*)", item)
    assert m
    return int(m.group(1)), m.group(2)


def parse_with_edgartools(html: str) -> list[tuple[str, str]]:
    from edgar.documents import ParserConfig, parse_html

    doc = parse_html(html, ParserConfig(form="10-K"))
    best: dict[str, str] = {}
    for sec in doc.sections.values():
        if not sec.item:
            continue
        text = normalize_markdown(sec.markdown())
        if len(text) > len(best.get(str(sec.item), "")):
            best[str(sec.item)] = text
    return sorted(best.items(), key=lambda kv: _item_sort_key(kv[0]))


_BLOCK = {"p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "br", "table"}


def html_to_text_lxml(html: str) -> str:
    """Plain text with one line per block element and one `| a | b |` line per table row."""
    root = lxml_html.fromstring(html.encode("utf-8"))
    for bad in list(root.iter("script", "style")):
        parent = bad.getparent()
        if parent is not None:
            parent.remove(bad)
    lines: list[str] = []
    cur: list[str] = []

    def flush() -> None:
        line = " ".join("".join(cur).split())
        cur.clear()
        if line:
            lines.append(line)

    def walk(el: lxml_html.HtmlElement) -> None:
        tag = el.tag if isinstance(el.tag, str) else ""
        if tag == "tr":
            flush()
            cells = [" ".join(c.text_content().split()) for c in el if c.tag in ("td", "th")]
            cells = [c for c in cells if c]
            if cells:
                lines.append("| " + " | ".join(cells) + " |")
            return
        block = tag in _BLOCK
        if block:
            flush()
        cur.append(el.text or "")
        for child in el:
            walk(child)
            cur.append(child.tail or "")
        if block:
            flush()

    walk(root)
    return "\n\n".join(lines).replace("\xa0", " ")


_ITEM_HEAD = re.compile(
    r"^\s*item\s+(\d{1,2}[ABC]?)\s*[.:\-\u2013\u2014]", re.IGNORECASE | re.MULTILINE
)


def split_items_fallback(text: str) -> list[tuple[str, str]]:
    """Items by heading regex. A table-of-contents hit is a short span before the next
    heading, so for each Item the longest span wins (the last real heading)."""
    heads = [(m.start(), m.group(1).upper()) for m in _ITEM_HEAD.finditer(text)]
    best: dict[str, str] = {}
    for i, (start, item) in enumerate(heads):
        end = heads[i + 1][0] if i + 1 < len(heads) else len(text)
        body = text[start:end].strip()
        if len(body) > len(best.get(item, "")):
            best[item] = body
    return sorted(best.items(), key=lambda kv: _item_sort_key(kv[0]))


def check_items(pairs: list[tuple[str, str]]) -> tuple[list[str], bool]:
    """Return (warnings, needs_review). Core Items missing or tiny mean needs_review."""
    warnings: list[str] = []
    review = False
    by = dict(pairs)
    for core in CORE_ITEMS:
        n = len(by.get(core, ""))
        if n < CORE_MIN_CHARS:
            warnings.append(f"core Item {core} missing or short ({n} chars)")
            review = True
    for item, text in pairs:
        if item in CORE_ITEMS:
            continue
        if len(text) < SHORT_ITEM_CHARS and not _STUB_OK.search(text):
            warnings.append(f"Item {item} short ({len(text)} chars) without a none/not-applicable")
    return warnings, review


def parse_filing(html: str, ticker: str = "", fiscal_year: int = 0) -> ParsedFiling:
    method: Literal["edgartools", "lxml_fallback"] = "edgartools"
    pairs: list[tuple[str, str]] = []
    try:
        pairs = parse_with_edgartools(html)
    except Exception as e:  # noqa: BLE001 - any edgartools failure triggers the fallback
        log.warning("edgartools failed", extra={"ticker": ticker, "error": str(e)})
    warnings, review = check_items(pairs) if pairs else (["edgartools returned no Items"], True)
    if review:
        fb = split_items_fallback(html_to_text_lxml(html))
        fb_warn, fb_review = check_items(fb)
        if fb and len(fb_warn) < len(warnings):
            pairs, warnings, review, method = fb, fb_warn, fb_review, "lxml_fallback"
    parsed = _assemble(method, pairs)
    for w in warnings:
        log.warning(
            w, extra={"ticker": ticker, "fiscal_year": fiscal_year, "event": "item_warning"}
        )
    return parsed.model_copy(update={"warnings": warnings, "needs_review": review})
