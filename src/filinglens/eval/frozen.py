"""Frozen normalized filing text, rebuilt from the cached HTML in data/raw.

The text must hash to filings.text_sha256. Used by the golden-set tools. [R38]
"""

from __future__ import annotations

import gzip
from pathlib import Path

from filinglens.config import get_settings
from filinglens.corpus import CORPUS, by_accession
from filinglens.ingest.parser import parse_filing


def _ticker(accession: str) -> str:
    """The fixed corpus first, then a filing added by the refresh API (filings row)."""
    try:
        return by_accession(accession).ticker
    except KeyError:
        from filinglens.db import connect

        with connect(vector=False) as conn:
            row = conn.execute(
                "SELECT ticker FROM filings WHERE accession = %s", [accession]
            ).fetchone()
        if row is None:
            raise
        return str(row[0])


def load_frozen_text(accession: str, raw_dir: Path | None = None) -> tuple[str, str]:
    """Return (normalized text, sha256) for a corpus or refreshed accession."""
    raw = (raw_dir or get_settings().raw_dir) / f"{accession}.html.gz"
    html = gzip.decompress(raw.read_bytes()).decode("utf-8")
    parsed = parse_filing(html, _ticker(accession), 0)
    return parsed.text, parsed.text_sha256


def all_frozen_texts(raw_dir: Path | None = None) -> dict[str, tuple[str, str]]:
    return {f.accession: load_frozen_text(f.accession, raw_dir) for f in CORPUS}
