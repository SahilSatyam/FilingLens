"""Companies the refresh API can fetch filings for. The API shows `Ticker` as a dropdown.

To add a company, add one line to COMPANIES and one member to Ticker.
CIKs come from SEC `company_tickers.json`.
XOM keeps CIK 0000034088 (Exxon Mobil Corporation, the filer of the corpus 10-K); SEC now
also maps the ticker to the new holding company 0002115436.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class Company(BaseModel):
    model_config = ConfigDict(frozen=True)

    ticker: str
    company: str
    cik: str


COMPANIES: dict[str, Company] = {
    c.ticker: c
    for c in (
        Company(ticker="AAPL", company="Apple Inc.", cik="0000320193"),
        Company(ticker="JNJ", company="Johnson & Johnson", cik="0000200406"),
        Company(ticker="XOM", company="Exxon Mobil Corporation", cik="0000034088"),
        Company(ticker="JPM", company="JPMorgan Chase & Co.", cik="0000019617"),
        Company(ticker="WEYS", company="Weyco Group, Inc.", cik="0000106532"),
        Company(ticker="MSFT", company="Microsoft Corporation", cik="0000789019"),
        Company(ticker="NVDA", company="NVIDIA Corporation", cik="0001045810"),
        Company(ticker="AMZN", company="Amazon.com, Inc.", cik="0001018724"),
        Company(ticker="GOOGL", company="Alphabet Inc.", cik="0001652044"),
        Company(ticker="META", company="Meta Platforms, Inc.", cik="0001326801"),
    )
}


class Ticker(StrEnum):
    """Dropdown values. Keep in step with COMPANIES (a test checks this)."""

    AAPL = "AAPL"
    JNJ = "JNJ"
    XOM = "XOM"
    JPM = "JPM"
    WEYS = "WEYS"
    MSFT = "MSFT"
    NVDA = "NVDA"
    AMZN = "AMZN"
    GOOGL = "GOOGL"
    META = "META"
