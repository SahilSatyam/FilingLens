"""The fixed 6-filing corpus (accessions from docs/research/market_and_stack.md)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class CorpusFiling(BaseModel):
    model_config = ConfigDict(frozen=True)

    ticker: str
    company: str
    cik: str
    accession: str


CORPUS: tuple[CorpusFiling, ...] = (
    CorpusFiling(
        ticker="AAPL", company="Apple Inc.", cik="0000320193", accession="0000320193-26-000026"
    ),
    CorpusFiling(
        ticker="JNJ",
        company="Johnson & Johnson",
        cik="0000200406",
        accession="0000200406-26-000016",
    ),
    CorpusFiling(
        ticker="XOM",
        company="Exxon Mobil Corporation",
        cik="0000034088",
        accession="0000034088-26-000045",
    ),
    CorpusFiling(
        ticker="JPM",
        company="JPMorgan Chase & Co.",
        cik="0000019617",
        accession="0001628280-26-008131",
    ),
    CorpusFiling(
        ticker="WEYS",
        company="Weyco Group, Inc.",
        cik="0000106532",
        accession="0001104659-26-027690",
    ),
    CorpusFiling(
        ticker="WEYS",
        company="Weyco Group, Inc.",
        cik="0000106532",
        accession="0001558370-25-002984",
    ),
)


def by_accession(accession: str) -> CorpusFiling:
    for f in CORPUS:
        if f.accession == accession:
            return f
    raise KeyError(f"accession not in corpus: {accession}")
