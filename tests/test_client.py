"""LLM client modes, cassettes and key handling, with a fake SDK (no network). [R36, R45, R46]"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from filinglens.llmops.client import CassetteMiss, LLMClient, request_key


def fake_sdk(calls: list[dict[str, Any]]) -> Any:
    def create(**kw: Any) -> Any:
        calls.append(kw)
        msg = SimpleNamespace(content='{"ok": true}')
        return SimpleNamespace(
            model="deepseek-flash",
            choices=[SimpleNamespace(message=msg)],
            usage=SimpleNamespace(
                prompt_tokens=10, completion_tokens=3, model_extra={"prompt_cache_hit_tokens": 4}
            ),
        )

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def make(mode: str, tmp: Path, calls: list[dict[str, Any]]) -> LLMClient:
    c = LLMClient(mode=mode, cassette_dir=tmp, log_calls=False)  # type: ignore[arg-type]
    c._sdk = fake_sdk(calls)
    return c


KW: dict[str, Any] = dict(
    purpose="generate",
    model="deepseek-chat",
    system="s",
    user="u",
    prompt_version="v",
    trace_id="t",
)


def test_record_writes_cassette_and_second_call_hits_it(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    c = make("record", tmp_path, calls)
    a = c.chat_json(**KW)
    b = c.chat_json(**KW)
    assert a.status == "ok" and b.status == "cassette_hit" and len(calls) == 1
    assert a.content == b.content and a.model == "deepseek-flash"
    assert len(list(tmp_path.glob("*.json"))) == 1


def test_cost_and_cache_tokens_recorded_and_replay_costs_nothing(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    c = make("record", tmp_path, calls)
    a = c.chat_json(**KW)
    # 4 cache-hit tokens at 0.006, 6 miss at 0.30, 3 output at 1.20 (USD per 1M, peak)
    assert a.cache_hit_tokens == 4
    assert a.cost_usd == pytest.approx((4 * 0.006 + 6 * 0.30 + 3 * 1.20) / 1e6)
    b = c.chat_json(**KW)
    assert b.status == "cassette_hit" and b.cost_usd == 0.0 and b.cache_hit_tokens == 4


def test_calls_for_a_run_are_kept_for_mlflow(tmp_path: Path) -> None:
    """R36: calls made with a run_id are kept for that run's MLflow artifact and metrics."""
    calls: list[dict[str, Any]] = []
    c = make("record", tmp_path, calls)
    c.chat_json(**KW, run_id="r1")
    c.chat_json(**KW, run_id="r1")  # cassette hit
    c.chat_json(**{**KW, "user": "other"}, run_id="r2")
    c.chat_json(**{**KW, "user": "no run"})  # API-style call: not kept
    m, rows = c.mlflow_summary("r1")
    assert m["llm.calls"] == 2 and m["llm.cassette_hits"] == 1 and m["llm.errors"] == 0
    assert m["llm.tokens_in"] == 20 and m["llm.tokens_out"] == 6
    assert {r["status"] for r in rows} == {"ok", "cassette_hit"}
    assert set(rows[0]) >= {"model", "prompt_hash", "tokens_in", "tokens_out", "latency_ms",
                            "status", "cache_hit_tokens", "cost_usd"}  # fmt: skip
    assert "u" not in {str(v) for r in rows for v in r.values()}  # no prompt text
    assert c.mlflow_summary("r2")[0]["llm.calls"] == 1 and len(c.run_calls) == 3


def test_replay_never_calls_network_and_misses_raise(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    make("record", tmp_path, calls).chat_json(**KW)
    rep = make("replay", tmp_path, calls)
    assert rep.chat_json(**KW).status == "cassette_hit" and len(calls) == 1
    with pytest.raises(CassetteMiss):
        rep.chat_json(**{**KW, "user": "different"})
    assert len(calls) == 1


def test_request_key_depends_on_every_input() -> None:
    base = request_key("m", "s", "u", 0.0, 10)
    assert base == request_key("m", "s", "u", 0.0, 10)
    for other in (("m2", "s", "u", 0.0, 10), ("m", "s2", "u", 0.0, 10), ("m", "s", "u2", 0.0, 10),
                  ("m", "s", "u", 0.5, 10), ("m", "s", "u", 0.0, 11)):  # fmt: skip
        assert request_key(*other) != base


def test_cassette_and_headers_hold_no_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-" + "0123456789abcdef" * 2)
    from filinglens.config import get_settings

    get_settings.cache_clear()
    try:
        calls: list[dict[str, Any]] = []
        c = make("record", tmp_path, calls)
        c.chat_json(**KW)
        blob = "".join(p.read_text() for p in tmp_path.glob("*.json"))
        assert "sk-0123" not in blob
        assert "sk-0123" not in str(c._headers)
    finally:
        get_settings.cache_clear()
