"""LLM client: OpenAI SDK -> Portkey -> DeepSeek. Logs each call to `llm_calls`. [R28, R35, R36]

Modes:
  live    call the gateway every time
  record  read-through cache: reuse a cassette when it exists, else call live and write it
  replay  cassette only; a missing cassette raises CassetteMiss (Tier A, no network)

Cassettes hold the request hash, model, parameters and the response, never headers or keys.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Literal

import openai
from pydantic import BaseModel, ConfigDict

from filinglens.config import Settings, get_settings
from filinglens.db import connect
from filinglens.llmops.pricing import estimate_cost
from filinglens.logging import get_logger

log = get_logger(__name__)
Mode = Literal["live", "record", "replay"]
Purpose = Literal["generate", "judge", "draft_question"]
CASSETTE_DIR = Path(os.environ.get("FILINGLENS_CASSETTE_DIR", "eval/cassettes"))
PORTKEY_CONFIG = Path("config/portkey.json")


class CassetteMiss(RuntimeError):
    """Replay mode asked for a request that was never recorded."""


class GatewayDown(RuntimeError):
    """Portkey itself is unreachable (maps to HTTP 503)."""


class LLMUnavailable(RuntimeError):
    """The provider failed after the gateway's retries (maps to a `refused` answer)."""


class LLMResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    content: str
    model: str
    tokens_in: int | None
    tokens_out: int | None
    latency_ms: int
    status: str  # ok | cassette_hit
    cassette_key: str
    cache_hit_tokens: int | None = None
    cost_usd: float | None = None  # upper bound from config/prices.json; 0 for a cassette hit


def request_key(model: str, system: str, user: str, temperature: float, max_tokens: int) -> str:
    blob = json.dumps(
        [model, system, user, temperature, max_tokens, "json_object"], ensure_ascii=False
    )
    return hashlib.sha256(blob.encode()).hexdigest()


class LLMClient:
    def __init__(
        self,
        settings: Settings | None = None,
        mode: Mode = "live",
        cassette_dir: Path = CASSETTE_DIR,
        log_calls: bool = True,
    ) -> None:
        self.s = settings or get_settings()
        self.mode: Mode = mode
        self.cassette_dir = cassette_dir
        self.log_calls = log_calls
        # Calls made for an MLflow run (run_id set), for the run's llm_calls.json artifact. [R36]
        self.run_calls: list[dict[str, object]] = []
        cfg = (
            json.dumps(json.loads(PORTKEY_CONFIG.read_text()), separators=(",", ":"))
            if PORTKEY_CONFIG.exists()
            else "{}"
        )
        self._headers = {"x-portkey-provider": "deepseek", "x-portkey-config": cfg}
        self._sdk = openai.OpenAI(
            base_url=f"{self.s.portkey_url.rstrip('/')}/v1",
            api_key=self.s.deepseek_api_key.get_secret_value() or "unset",
            default_headers=self._headers,
            max_retries=0,  # retries live in the gateway config, not in code
            timeout=90.0,
        )

    def _path(self, key: str) -> Path:
        return self.cassette_dir / f"{key}.json"

    def chat_json(
        self,
        *,
        purpose: Purpose,
        model: str,
        system: str,
        user: str,
        prompt_version: str,
        trace_id: str,
        run_id: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1500,
    ) -> LLMResult:
        key = request_key(model, system, user, temperature, max_tokens)
        path = self._path(key)
        if self.mode in ("record", "replay") and path.exists():
            d = json.loads(path.read_text(encoding="utf-8"))
            res = LLMResult(
                **{**d["response"], "status": "cassette_hit", "latency_ms": 0, "cost_usd": 0.0}
            )
            self._log(purpose, res, key, prompt_version, trace_id, run_id)
            return res
        if self.mode == "replay":
            raise CassetteMiss(f"no cassette for request {key[:12]} (model {model})")
        t0 = time.perf_counter()
        try:
            r = self._sdk.chat.completions.create(
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                extra_headers={"x-portkey-trace-id": trace_id},
            )
        except openai.APIConnectionError as e:
            if isinstance(e.__cause__, TimeoutError) or "timed out" in str(e).lower():
                self._log_error(purpose, model, key, prompt_version, trace_id, run_id, t0)
                raise LLMUnavailable("timeout") from e
            self._log_error(purpose, model, key, prompt_version, trace_id, run_id, t0)
            raise GatewayDown(str(e)[:120]) from e
        except openai.APIStatusError as e:
            self._log_error(purpose, model, key, prompt_version, trace_id, run_id, t0)
            raise LLMUnavailable(f"http {e.status_code}") from e
        ms = int((time.perf_counter() - t0) * 1000)
        content = r.choices[0].message.content or ""
        tin = r.usage.prompt_tokens if r.usage else None
        tout = r.usage.completion_tokens if r.usage else None
        extra = (r.usage.model_extra or {}) if r.usage else {}
        hit = extra.get("prompt_cache_hit_tokens")
        hit = int(hit) if isinstance(hit, int) else None
        res = LLMResult(
            content=content,
            model=r.model,
            tokens_in=tin,
            tokens_out=tout,
            latency_ms=ms,
            status="ok",
            cassette_key=key,
            cache_hit_tokens=hit,
            cost_usd=estimate_cost(r.model, tin, tout, hit),
        )
        if self.mode == "record":
            self.cassette_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {
                        "request": {
                            "model": model,
                            "temperature": temperature,
                            "max_tokens": max_tokens,
                            "prompt_version": prompt_version,
                        },
                        "response": res.model_dump(exclude={"status", "latency_ms", "cost_usd"}),
                    },
                    ensure_ascii=False,
                    indent=1,
                ),
                encoding="utf-8",
            )
        self._log(purpose, res, key, prompt_version, trace_id, run_id)
        return res

    def mlflow_summary(self, run_id: str) -> tuple[dict[str, float], list[dict[str, object]]]:
        """Per-call rows and totals for one MLflow run (R36). The rows hold the same fields as
        the llm_calls table: hashes and counts only, never the key or the prompt text."""
        rows = [r for r in self.run_calls if r["run_id"] == run_id]

        def total(k: str) -> float:
            return float(sum(float(v) for r in rows if isinstance(v := r[k], int | float)))

        lat = sorted(float(r["latency_ms"]) for r in rows if isinstance(r["latency_ms"], int))
        return {
            "llm.calls": float(len(rows)),
            "llm.errors": float(sum(1 for r in rows if r["status"] == "error")),
            "llm.cassette_hits": float(sum(1 for r in rows if r["status"] == "cassette_hit")),
            "llm.tokens_in": total("tokens_in"),
            "llm.tokens_out": total("tokens_out"),
            "llm.cost_usd": round(total("cost_usd"), 6),
            "llm.latency_ms_p50": lat[len(lat) // 2] if lat else 0.0,
        }, rows

    # llm_calls never stores the key or the prompt text, only a hash. [R36]
    def _log(
        self,
        purpose: str,
        res: LLMResult,
        key: str,
        prompt_version: str,
        trace_id: str,
        run_id: str | None,
    ) -> None:
        self._insert(
            purpose, res.model, key, prompt_version, res.tokens_in, res.tokens_out,
            res.latency_ms, res.status, trace_id, run_id, res.cache_hit_tokens, res.cost_usd,
        )  # fmt: skip

    def _log_error(
        self,
        purpose: str,
        model: str,
        key: str,
        prompt_version: str,
        trace_id: str,
        run_id: str | None,
        t0: float,
    ) -> None:
        ms = int((time.perf_counter() - t0) * 1000)
        self._insert(
            purpose, model, key, prompt_version, None, None, ms, "error", trace_id, run_id,
            None, None,
        )  # fmt: skip

    def _insert(
        self,
        purpose: str,
        model: str,
        key: str,
        prompt_version: str,
        tin: int | None,
        tout: int | None,
        ms: int,
        status: str,
        trace_id: str,
        run_id: str | None,
        cache_hit_tokens: int | None,
        cost_usd: float | None,
    ) -> None:
        if run_id is not None:
            self.run_calls.append(
                {"purpose": purpose, "model": model, "prompt_hash": key,
                 "prompt_version": prompt_version, "tokens_in": tin, "tokens_out": tout,
                 "latency_ms": ms, "status": status, "cache_hit_tokens": cache_hit_tokens,
                 "cost_usd": cost_usd, "trace_id": trace_id, "run_id": run_id}
            )  # fmt: skip
        if not self.log_calls:
            return
        try:
            with connect(vector=False) as conn:
                conn.execute(
                    """INSERT INTO llm_calls (purpose, model, prompt_hash, prompt_version,
                           tokens_in, tokens_out, latency_ms, status, cost_usd, run_id, trace_id,
                           cache_hit_tokens)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    [purpose, model, key, prompt_version, tin, tout, ms, status, cost_usd, run_id,
                     trace_id, cache_hit_tokens],
                )  # fmt: skip
        except Exception as e:  # noqa: BLE001 - logging must not break an answer
            log.warning("llm_calls insert failed", extra={"error": type(e).__name__})
