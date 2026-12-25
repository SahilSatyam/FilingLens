"""Citation verifier: pure code, no LLM. [R31-R33]

A claim survives only if every citation passes: chunk was retrieved, quote is a verbatim
substring of the chunk (after whitespace and quote-mark normalization), ticker and year match,
and every figure in the claim text (other than a year) appears as a whole number in a quote.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict

from filinglens.retrieval.service import RetrievedChunk
from filinglens.schemas import Citation, Claim, ModelOutput

_TRANS = str.maketrans(
    {
        "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
        "\u2013": "-", "\u2014": "-", "\u00a0": " ", "\u2009": " ", "\u202f": " ",
    }
)  # fmt: skip
_WS = re.compile(r"\s+")


def normalize(text: str) -> str:
    return _WS.sub(" ", text.translate(_TRANS)).strip()


class Verified(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: str  # answered | not_disclosed | refused
    summary: str | None
    claims: list[Claim]
    dropped: list[str]  # reasons, for logs and tests
    reason: str | None


def check_citation(
    chunk_id: int, ticker: str, year: int, quote: str, chunks: Mapping[int, RetrievedChunk]
) -> str | None:
    """Return a failure reason, or None when the citation is valid."""
    c = chunks.get(chunk_id)
    if c is None:
        return f"chunk {chunk_id} not in retrieved set"
    if len(quote) < 10:
        return f"quote too short for chunk {chunk_id}"
    if normalize(quote) not in normalize(c.text):
        return f"quote not verbatim in chunk {chunk_id}"
    if ticker.upper() != c.ticker.upper() or year != c.fiscal_year:
        return (
            f"ticker/year mismatch for chunk {chunk_id}: {ticker} {year} "
            f"vs {c.ticker} {c.fiscal_year}"
        )
    return None


def _section(c: RetrievedChunk) -> str:
    path = list(c.heading_path)
    if path and path[0].lower().startswith("item"):
        return " > ".join(path)
    return " > ".join([f"Item {c.item}", *path])


_NUM = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w])")
_YEAR = re.compile(r"(19|20)\d\d")
_ITEM_NO = re.compile(r"\b(?:Item|Note|Part)\s+\d+[A-Z]?\b", re.IGNORECASE)


def numbers(text: str, keep_years: bool = True) -> set[str]:
    """Whole number tokens, commas removed ("1,234.50" -> "1234.50"). Item/Note/Part labels are
    not figures. Years are dropped when keep_years is False (they come from the citation's
    filing year, which is checked separately)."""
    found = {n.replace(",", "") for n in _NUM.findall(_ITEM_NO.sub(" ", normalize(text)))}
    return found if keep_years else {n for n in found if not _YEAR.fullmatch(n)}


def unsupported_figures(claim_text: str, quotes: list[str]) -> set[str]:
    """Figures in a claim that no cited quote contains as a whole number token. [R31, R34]"""
    support: set[str] = set()
    for q in quotes:
        support |= numbers(q)
    return numbers(claim_text, keep_years=False) - support


def _clean_summary(summary: str | None, claims: list[Claim]) -> str | None:
    """Keep the model summary only if every figure in it is a whole token of a verified claim
    or quote. Otherwise build the summary from the verified claim texts."""
    support: set[str] = set()
    for c in claims:
        support |= numbers(c.text)
        for x in c.citations:
            support |= numbers(x.quote)
    if summary and numbers(summary) <= support:
        return summary
    return " ".join(c.text for c in claims)


def verify(out: ModelOutput, chunks: Mapping[int, RetrievedChunk]) -> Verified:
    if not chunks:
        return Verified(
            status="not_disclosed", summary=None, claims=[], dropped=[], reason="empty_retrieval"
        )
    if out.status == "not_disclosed":
        return Verified(
            status="not_disclosed",
            summary=None,
            claims=[],
            dropped=[],
            reason="model_not_disclosed",
        )
    kept: list[Claim] = []
    dropped: list[str] = []
    for cl in out.claims:
        if not cl.citations:
            dropped.append(f"claim without citations: {cl.text[:40]}")
            continue
        fails = [
            f
            for ct in cl.citations
            if (f := check_citation(ct.chunk_id, ct.ticker, ct.filing_year, ct.quote, chunks))
        ]
        if fails:
            dropped.extend(fails)
            continue
        missing = unsupported_figures(cl.text, [ct.quote for ct in cl.citations])
        if missing:  # a figure the quotes do not state: treat as unsupported
            dropped.append(f"figures not in the quotes: {sorted(missing)}")
            continue
        kept.append(
            Claim(
                text=cl.text,
                citations=[
                    Citation(
                        ticker=chunks[ct.chunk_id].ticker,
                        filing_year=chunks[ct.chunk_id].fiscal_year,
                        section=_section(chunks[ct.chunk_id]),
                        chunk_id=ct.chunk_id,
                        quote=ct.quote,
                    )
                    for ct in cl.citations
                ],
            )
        )
    if not kept:
        return Verified(
            status="refused", summary=None, claims=[], dropped=dropped, reason="no_verified_claims"
        )
    return Verified(
        status="answered",
        summary=_clean_summary(out.summary, kept),
        claims=kept,
        dropped=dropped,
        reason=None,
    )
