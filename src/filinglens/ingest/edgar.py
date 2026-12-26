"""EDGAR client: declared User-Agent, gzip, shared rate limit, disk cache by accession."""

from __future__ import annotations

import gzip
import json
import random
import threading
import time
from datetime import date
from pathlib import Path
from typing import Protocol

import httpx
from pydantic import BaseModel, ConfigDict

from filinglens.logging import get_logger

log = get_logger(__name__)

TRANSIENT_STATUS = {429, 500, 502, 503, 504}


class TransientEdgarError(Exception):
    """Network error, 429 or 5xx: safe to retry."""


class PermanentEdgarError(Exception):
    """403/404 and similar: retrying will not help."""


class FilingMeta(BaseModel):
    model_config = ConfigDict(frozen=True)

    accession: str
    cik: str
    primary_document: str
    period_end: date
    form: str


class RedisLike(Protocol):
    def incr(self, name: str) -> int: ...
    def expire(self, name: str, time: int) -> object: ...


class Throttle:
    """At most `rps` requests per wall-clock second.

    With a Redis client the counter is shared by every worker process; without one it is
    per process (used in unit tests). shortcut: fixed one-second windows allow a 2x burst
    across a window edge, still below the SEC limit of 10 rps at rps=5.
    """

    def __init__(self, rps: float, redis: RedisLike | None = None) -> None:
        self.limit = max(1, int(rps))
        self.redis = redis
        self._lock = threading.Lock()
        self._count: dict[int, int] = {}

    def _take(self, second: int) -> int:
        if self.redis is not None:
            key = f"edgar:rps:{second}"
            n = self.redis.incr(key)
            self.redis.expire(key, 5)
            return n
        with self._lock:
            self._count = {second: self._count.get(second, 0) + 1}
            return self._count[second]

    def wait(self) -> None:
        while True:
            now = time.time()
            if self._take(int(now)) <= self.limit:
                return
            time.sleep(int(now) + 1 - now + 0.01)


class EdgarClient:
    def __init__(
        self,
        user_agent: str,
        raw_dir: Path,
        throttle: Throttle,
        base_url: str = "https://www.sec.gov",
        data_url: str = "https://data.sec.gov",
        timeout: float = 60.0,
    ) -> None:
        if not user_agent.strip():
            raise ValueError("SEC_USER_AGENT is required by SEC")
        self.raw_dir = raw_dir
        self.throttle = throttle
        self.base_url = base_url.rstrip("/")
        self.data_url = data_url.rstrip("/")
        self.http = httpx.Client(
            headers={"User-Agent": user_agent, "Accept-Encoding": "gzip"},
            timeout=timeout,
            follow_redirects=True,
        )
        raw_dir.mkdir(parents=True, exist_ok=True)

    def _get(self, url: str) -> bytes:
        self.throttle.wait()
        try:
            r = self.http.get(url)
        except httpx.TransportError as e:
            raise TransientEdgarError(f"{type(e).__name__}: {url}") from e
        if r.status_code in TRANSIENT_STATUS:
            raise TransientEdgarError(f"HTTP {r.status_code}: {url}")
        if r.status_code != 200:
            raise PermanentEdgarError(f"HTTP {r.status_code}: {url}")
        return r.content

    def get_with_backoff(self, url: str, attempts: int = 5) -> bytes:
        for i in range(attempts):
            try:
                return self._get(url)
            except TransientEdgarError:
                if i == attempts - 1:
                    raise
                delay = min(60.0, 2.0**i) * (0.5 + random.random())
                log.warning(
                    "edgar transient error, backing off", extra={"url": url, "delay": delay}
                )
                time.sleep(delay)
        raise AssertionError("unreachable")

    # ---- cache layout: <raw_dir>/<accession>.meta.json and <accession>.html.gz
    def html_path(self, accession: str) -> Path:
        return self.raw_dir / f"{accession}.html.gz"

    def meta_path(self, accession: str) -> Path:
        return self.raw_dir / f"{accession}.meta.json"

    def lookup_meta(self, cik: str, accession: str) -> FilingMeta:
        """Find primary document and period in the submissions JSON (recent + older files)."""
        base = f"{self.data_url}/submissions"
        docs = [json.loads(self.get_with_backoff(f"{base}/CIK{cik}.json"))]
        for extra in docs[0].get("filings", {}).get("files", []):
            docs.append(json.loads(self.get_with_backoff(f"{base}/{extra['name']}")))
        for d in docs:
            rec = d["filings"]["recent"] if "filings" in d else d
            for i, acc in enumerate(rec["accessionNumber"]):
                if acc == accession:
                    return FilingMeta(
                        accession=accession,
                        cik=cik,
                        primary_document=rec["primaryDocument"][i],
                        period_end=date.fromisoformat(rec["reportDate"][i]),
                        form=rec["form"][i],
                    )
        raise PermanentEdgarError(f"accession {accession} not found for CIK {cik}")

    def latest_filings(self, cik: str, form: str = "10-K", count: int = 1) -> list[FilingMeta]:
        """The newest `count` filings of exactly `form` (amendments such as 10-K/A excluded).

        Reads only the `recent` block of the submissions JSON (about the last 1000 filings),
        which holds many years of 10-Ks. Newest first.
        """
        d = json.loads(self.get_with_backoff(f"{self.data_url}/submissions/CIK{cik}.json"))
        rec = d["filings"]["recent"]
        out: list[FilingMeta] = []
        for i, f in enumerate(rec["form"]):
            if f != form or not rec["reportDate"][i]:
                continue
            out.append(
                FilingMeta(
                    accession=rec["accessionNumber"][i],
                    cik=cik,
                    primary_document=rec["primaryDocument"][i],
                    period_end=date.fromisoformat(rec["reportDate"][i]),
                    form=f,
                )
            )
        out.sort(key=lambda m: (m.period_end, m.accession), reverse=True)
        return out[:count]

    def get_meta(self, cik: str, accession: str) -> FilingMeta:
        mp = self.meta_path(accession)
        if mp.exists():
            return FilingMeta.model_validate_json(mp.read_text())
        meta = self.lookup_meta(cik, accession)
        mp.write_text(meta.model_dump_json())
        return meta

    def get_html(self, meta: FilingMeta) -> str:
        """Return the filing HTML. Reads the disk cache first; SEC is not called on a hit."""
        hp = self.html_path(meta.accession)
        if hp.exists():
            return gzip.decompress(hp.read_bytes()).decode("utf-8")
        url = (
            f"{self.base_url}/Archives/edgar/data/{int(meta.cik)}/"
            f"{meta.accession.replace('-', '')}/{meta.primary_document}"
        )
        body = self.get_with_backoff(url)
        tmp = hp.with_suffix(".tmp")
        tmp.write_bytes(gzip.compress(body, mtime=0))
        tmp.replace(hp)
        log.info("filing downloaded", extra={"accession": meta.accession, "bytes": len(body)})
        return body.decode("utf-8")
