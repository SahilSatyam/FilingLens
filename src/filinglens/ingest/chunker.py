"""Section-aware chunker: prose chunks, one chunk per table, never across an Item."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict

from filinglens.config import CHUNKER_VERSION
from filinglens.ingest.parser import ParsedItem
from filinglens.logging import get_logger

TokenCounter = Callable[[str], int]
log = get_logger(__name__)
EMBED_CAP = 512

PROSE_TARGET = 400  # tokens (R10); the embedder cap is 512 and the breadcrumb adds about 20
PROSE_MAX = 450
OVERLAP_TOKENS = 40
MIN_FLUSH = 200  # a heading closes the current chunk only when it already has this many tokens
TABLE_MAX = 430  # whole-table limit in tokens (caption + table + footnotes); breadcrumb adds ~30
PART_MAX = 430  # same limit for one row-group part, header and footnotes included
FOOTNOTE_MAX_TOKENS = 80

_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\u201c\"(])")
_UNITS = re.compile(
    r"\b(in|\$ in|dollars in|amounts in|expressed in|stated in)?\s*"
    r"(thousands|millions|billions)\b(?:[^|\n)]{0,60})?",
    re.IGNORECASE,
)
_FOOTNOTE = re.compile(r"^(\(\w{1,2}\)|\(\d\)|\*|\u2020|\u2021|note\b|source:)", re.IGNORECASE)
_MARKER = re.compile(r"^(\(\w{1,2}\)|\*|\u2020|\u2021)")
_SEPARATOR_CELL = re.compile(r"^:?-{3,}:?$")


class Chunk(BaseModel):
    model_config = ConfigDict(frozen=True)

    chunk_hash: str
    item: str
    ordinal: int
    kind: Literal["prose", "table", "table_part"]
    heading_path: list[str]
    text: str
    embed_text: str
    start_char: int
    end_char: int
    units: str | None
    is_toc: bool


class _Block(BaseModel):
    kind: Literal["heading", "para", "table"]
    start: int
    end: int
    lines: list[str]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def _blocks(text: str) -> list[_Block]:
    """Split Item text into heading, paragraph and table blocks with local offsets."""
    raw: list[tuple[str, int, str]] = []  # (kind, start, line)
    pos = 0
    for line in text.split("\n"):
        raw.append(("blank" if not line.strip() else "line", pos, line))
        pos += len(line) + 1
    blocks: list[_Block] = []
    i = 0
    while i < len(raw):
        kind, start, line = raw[i]
        if kind == "blank":
            i += 1
            continue
        if line.startswith("|"):
            j = i
            while j < len(raw) and raw[j][2].startswith("|"):
                j += 1
            blocks.append(
                _Block(
                    kind="table",
                    start=start,
                    end=raw[j - 1][1] + len(raw[j - 1][2]),
                    lines=[r[2] for r in raw[i:j]],
                )
            )
            i = j
            continue
        j = i
        while j < len(raw) and raw[j][0] == "line" and not raw[j][2].startswith("|"):
            j += 1
        lines = [r[2] for r in raw[i:j]]
        is_heading = (
            len(lines) == 1
            and len(line) <= 120
            and not line.endswith((".", ",", ";", ":"))
            and not line.startswith("(")
            and not line[:1].isdigit()
        )
        blocks.append(
            _Block(
                kind="heading" if is_heading else "para",
                start=start,
                end=raw[j - 1][1] + len(raw[j - 1][2]),
                lines=lines,
            )
        )
        i = j
    return blocks


def find_units(*texts: str) -> str | None:
    """Units phrase ('in millions' etc.) from table caption or header, else None."""
    for t in texts:
        m = _UNITS.search(t)
        if m:
            return " ".join(m.group(0).split()).strip(" ,;").lower()[:80]
    return None


def is_toc_chunk(text: str) -> bool:
    """Table-of-contents or cross-reference-only text (R26)."""
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    if not lines:
        return False
    refs = sum(
        1
        for ln in lines
        if re.match(
            r"^(part\s+[ivx]+|item\s+\d+[abc]?\b).{0,120}?\|?\s*\d{0,3}\s*\|?$", ln, re.IGNORECASE
        )
        and len(ln) < 160
    )
    if len(lines) >= 4 and refs / len(lines) >= 0.5:
        return True
    cross = re.search(
        r"(incorporated (herein )?by reference|see pages?\b|refer to|appears on page"
        r"|is included (in|on) )",
        text,
        re.IGNORECASE,
    )
    return bool(cross) and len(text) < 400 and not re.search(r"\d{1,3},\d{3}", text)


def _hash(accession: str, item: str, text: str, version: str) -> str:
    return hashlib.sha256(f"{accession}\x1f{item}\x1f{text}\x1f{version}".encode()).hexdigest()


class Chunker:
    def __init__(
        self,
        count_tokens: TokenCounter,
        version: str = CHUNKER_VERSION,
    ) -> None:
        self.count = count_tokens
        self.version = version

    # ---------------------------------------------------------------- public
    def chunk_item(
        self, item: ParsedItem, ticker: str, fiscal_year: int, accession: str
    ) -> list[Chunk]:
        base = item.start_char
        blocks = _blocks(item.text)
        out: list[Chunk] = []
        crumb_root = f"{ticker} 10-K FY{fiscal_year} > Item {item.item}"
        heading = ""
        pending: list[_Block] = []  # paragraphs of the current heading section

        def make(
            kind: Literal["prose", "table", "table_part"],
            text: str,
            start: int,
            end: int,
            units: str | None,
            head: str,
        ) -> None:
            path = [f"Item {item.item}"] + ([head] if head else [])
            crumb = crumb_root + (f" > {head}" if head else "")
            n_tok = self.count(f"{crumb}\n{text}")
            if n_tok > EMBED_CAP:
                log.warning(
                    "chunk over embedder cap, tail will be truncated when embedding",
                    extra={
                        "event": "chunk_over_limit",
                        "accession": accession,
                        "item": item.item,
                        "tokens": n_tok,
                        "kind": kind,
                    },
                )
            out.append(
                Chunk(
                    chunk_hash=_hash(accession, item.item, text, self.version),
                    item=item.item,
                    ordinal=len(out),
                    kind=kind,
                    heading_path=path,
                    text=text,
                    embed_text=f"{crumb}\n{text}",
                    start_char=base + start,
                    end_char=base + end,
                    units=units,
                    is_toc=is_toc_chunk(text),
                )
            )

        pending_head = [""]  # heading in force when the first pending paragraph began

        def flush_prose() -> None:
            for text, s, e in self._prose(item.text, pending):
                make("prose", text, s, e, None, pending_head[0])
            pending.clear()

        i = 0
        while i < len(blocks):
            b = blocks[i]
            if b.kind == "heading":
                # a small section is merged into the next one; a big one is closed here
                if (
                    pending
                    and self.count(item.text[pending[0].start : pending[-1].end]) >= MIN_FLUSH
                ):
                    flush_prose()
                heading = b.text if i > 0 else ""
                i += 1
            elif b.kind == "para":
                if not pending:
                    pending_head[0] = heading
                pending.append(b)
                i += 1
            else:
                # caption: short blocks right before the table (taken back from pending)
                cap: list[_Block] = []
                k = i - 1
                while k >= 0 and len(cap) < 3:
                    prev = blocks[k]
                    if prev.kind == "table" or len(prev.text) > 160:
                        break
                    cap.insert(0, prev)
                    k -= 1
                while pending and cap and pending[-1].start >= cap[0].start:
                    pending.pop()
                flush_prose()
                foot: list[_Block] = []
                j = i + 1
                while (
                    j < len(blocks)
                    and blocks[j].kind == "para"
                    and _FOOTNOTE.match(blocks[j].text)
                    and len(foot) < 6
                ):
                    foot.append(blocks[j])
                    j += 1
                for kind, text, s, e, units in self._table(item.text, cap, b, foot):
                    make(kind, text, s, e, units, heading)
                i = j
        flush_prose()
        return out

    # ----------------------------------------------------------------- prose
    def _prose(self, item_text: str, paras: list[_Block]) -> list[tuple[str, int, int]]:
        units: list[tuple[int, int, int]] = []  # (start, end, tokens)
        for p in paras:
            ptxt = item_text[p.start : p.end]
            if self.count(ptxt) <= PROSE_MAX:
                units.append((p.start, p.end, self.count(ptxt)))
                continue
            cursor = 0
            for m in list(_SENT_SPLIT.finditer(ptxt)) + [None]:
                s = cursor
                e = m.start() if m else len(ptxt)
                cursor = m.end() if m else len(ptxt)
                if e > s:
                    units.extend(self._fit(item_text, p.start + s, p.start + e))
        chunks: list[tuple[str, int, int]] = []
        i = 0
        while i < len(units):
            j, total = i, 0
            while j < len(units) and (total + units[j][2] <= PROSE_TARGET or j == i):
                total += units[j][2]
                j += 1
            chunks.append((item_text[units[i][0] : units[j - 1][1]], units[i][0], units[j - 1][1]))
            if j >= len(units):
                break
            back, ov = j, 0  # overlap: re-use trailing units up to OVERLAP_TOKENS
            while back - 1 > i and ov + units[back - 1][2] <= OVERLAP_TOKENS:
                back -= 1
                ov += units[back][2]
            i = back
        return chunks

    def _fit(self, text: str, start: int, end: int) -> list[tuple[int, int, int]]:
        """A sentence over PROSE_MAX tokens is cut at word boundaries."""
        seg = text[start:end]
        n = self.count(seg)
        if n <= PROSE_MAX:
            return [(start, end, n)]
        mid = len(seg) // 2
        cut = seg.rfind(" ", 0, mid + 1)
        cut = mid if cut <= 0 else cut
        return self._fit(text, start, start + cut) + self._fit(text, start + cut + 1, end)

    # ----------------------------------------------------------------- table
    def _table(
        self, item_text: str, cap: list[_Block], tbl: _Block, foot: list[_Block]
    ) -> list[tuple[Literal["table", "table_part"], str, int, int, str | None]]:
        start = cap[0].start if cap else tbl.start
        end = foot[-1].end if foot else tbl.end
        caption = "\n".join(c.text for c in cap)
        sep = next((k for k, ln in enumerate(tbl.lines[:6]) if _is_separator(ln)), None)
        header = tbl.lines[: sep + 1] if sep is not None else []
        rows = tbl.lines[len(header) :]
        units = find_units(caption, "\n".join(header), "\n".join(rows[:3]))
        whole = item_text[start:end]
        if self.count(whole) <= TABLE_MAX or not rows:
            return [("table", whole, start, end, units)]

        # Footnotes: each part gets the notes whose marker "(a)", "(1)", "*" it contains.
        notes: dict[str, str] = {}
        generic: list[str] = []
        for f in foot:
            m = _MARKER.match(f.text)
            if m:
                notes[m.group(1)] = f.text
            elif self.count(f.text) <= FOOTNOTE_MAX_TOKENS:
                generic.append(f.text)
        cost = {k: self.count(v) + 1 for k, v in notes.items()}
        prefix = "\n".join(x for x in [caption, "\n".join(header)] if x)
        base = self.count(prefix) + sum(self.count(g) + 1 for g in generic)
        parts: list[tuple[Literal["table", "table_part"], str, int, int, str | None]] = []
        group: list[str] = []
        need = {k for k in notes if k in prefix}
        used = base + sum(cost[k] for k in need)
        row_pos = tbl.start + sum(len(ln) + 1 for ln in header)
        g_start = row_pos

        def emit(last: bool, g_end: int) -> None:
            attached = [notes[k] for k in notes if k in need] + generic
            body = "\n".join([prefix, *group, *attached] if prefix else [*group, *attached])
            parts.append(("table_part", body, g_start, end if last else g_end, units))

        for ln in rows:
            keys = {k for k in notes if k in ln and k not in need}
            t = self.count(ln) + 1 + sum(cost[k] for k in keys)
            if group and used + t > PART_MAX:
                emit(False, row_pos - 1)
                group, used, g_start = [], base, row_pos
                need = {k for k in notes if k in prefix}
                used += sum(cost[k] for k in need)
                keys = {k for k in notes if k in ln and k not in need}
                t = self.count(ln) + 1 + sum(cost[k] for k in keys)
            group.append(ln)
            need |= keys
            used += t
            row_pos += len(ln) + 1
        if group:
            emit(True, end)
        return parts


def _is_separator(line: str) -> bool:
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    return bool(cells) and all(_SEPARATOR_CELL.match(c) for c in cells)
