"""Registry rules with a fake MLflow client, and the alias config provider. [R53-R56]"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from filinglens.eval.retrieval_eval import RetrievalConfig
from filinglens.llmops import registry as reg


class FakeClient:
    def __init__(self, n: int = 3) -> None:
        self.tags: dict[int, dict[str, str]] = {i: {} for i in range(1, n + 1)}
        self.aliases: dict[str, int] = {}

    def get_model_version(self, name: str, v: str) -> Any:
        return SimpleNamespace(version=v, tags=self.tags[int(v)])

    def get_model_version_by_alias(self, name: str, alias: str) -> Any:
        if alias not in self.aliases:
            raise KeyError(alias)
        return SimpleNamespace(version=str(self.aliases[alias]))

    def set_model_version_tag(self, name: str, v: str, k: str, val: str) -> None:
        self.tags[int(v)][k] = val

    def set_registered_model_alias(self, name: str, alias: str, v: str) -> None:
        self.aliases[alias] = int(v)


def art(rerank_n: int = 30) -> reg.RetrieverArtifact:
    return reg.build_artifact(RetrievalConfig(rerank_n=rerank_n), "emb@1", "rr@1", {"a": "a@1"})


def make_ready(c: FakeClient, v: int, h: str = "H") -> None:
    reg.tag_eval(v, True, f"run{v}", h, c)  # type: ignore[arg-type]
    reg.promote(v, "staging", h, c)  # type: ignore[arg-type]
    c.tags[v]["smoke_status"] = "passed"
    reg.promote(v, "production", h, c)  # type: ignore[arg-type]


def test_staging_refused_without_passed_eval_or_with_other_dataset() -> None:
    c = FakeClient()
    with pytest.raises(reg.RegistryError):
        reg.promote(1, "staging", "H", c)  # type: ignore[arg-type]
    reg.tag_eval(1, False, "r", "H", c)  # type: ignore[arg-type]
    with pytest.raises(reg.RegistryError, match="failed"):
        reg.promote(1, "staging", "H", c)  # type: ignore[arg-type]
    reg.tag_eval(2, True, "r", "OLD", c)  # type: ignore[arg-type]
    with pytest.raises(reg.RegistryError, match="dataset"):
        reg.promote(2, "staging", "NEW", c)  # type: ignore[arg-type]
    assert "staging" not in c.aliases


def test_production_needs_staging_and_smoke() -> None:
    c = FakeClient()
    reg.tag_eval(1, True, "r", "H", c)  # type: ignore[arg-type]
    with pytest.raises(reg.RegistryError, match="not in staging"):
        reg.promote(1, "production", "H", c)  # type: ignore[arg-type]
    reg.promote(1, "staging", "H", c)  # type: ignore[arg-type]
    with pytest.raises(reg.RegistryError, match="smoke"):
        reg.promote(1, "production", "H", c)  # type: ignore[arg-type]
    c.tags[1]["smoke_status"] = "passed"
    reg.promote(1, "production", "H", c)  # type: ignore[arg-type]
    assert c.aliases["production"] == 1


def test_rollback_moves_production_to_the_previous_version() -> None:
    c = FakeClient()
    make_ready(c, 1)
    make_ready(c, 2)
    assert c.aliases["production"] == 2 and c.tags[2]["prev_production"] == "1"
    assert reg.rollback(c) == 1  # type: ignore[arg-type]
    assert c.aliases["production"] == 1
    with pytest.raises(reg.RegistryError):
        reg.rollback(c)  # type: ignore[arg-type]  # version 1 replaced nothing


def test_provider_uses_alias_then_cache_when_mlflow_is_down(tmp_path: Path) -> None:
    now = [0.0]
    calls: list[str] = []
    state = {"down": False}

    def fetch(alias: str) -> tuple[int, reg.RetrieverArtifact]:
        calls.append(alias)
        if state["down"]:
            raise ConnectionError("mlflow down")
        return 4, art(rerank_n=15)

    p = reg.ConfigProvider(
        cache=tmp_path / "c.json", refresh_s=60, fetch=fetch, clock=lambda: now[0]
    )
    assert p.get().rerank_n == 15 and p.status == "ok v4" and len(calls) == 1
    p.get()
    assert len(calls) == 1  # inside the 60 s window, no second fetch
    now[0] = 61.0
    state["down"] = True
    assert p.get().rerank_n == 15 and p.status == "degraded v4 (cached)"  # keeps last good
    # a fresh process with MLflow down starts from the cached file
    p2 = reg.ConfigProvider(cache=tmp_path / "c.json", refresh_s=60, fetch=fetch, clock=lambda: 0.0)
    assert p2.get().rerank_n == 15 and p2.version == 4 and p2.status.startswith("degraded")


def test_provider_falls_back_to_file_default_when_nothing_is_registered(tmp_path: Path) -> None:
    def fetch(alias: str) -> tuple[int, reg.RetrieverArtifact]:
        raise KeyError(alias)

    p = reg.ConfigProvider(cache=tmp_path / "none.json", fetch=fetch, clock=lambda: 0.0)
    assert p.get().rerank_n == 30 and p.status == "file-default" and p.version is None


def test_background_refresh_never_blocks_a_request(tmp_path: Path) -> None:
    import threading

    gate = threading.Event()
    started = threading.Event()

    def slow_fetch(alias: str) -> tuple[int, reg.RetrieverArtifact]:
        started.set()
        gate.wait(5)  # MLflow hangs
        return 9, art(rerank_n=11)

    now = [0.0]
    p = reg.ConfigProvider(
        cache=tmp_path / "bg.json", refresh_s=60, fetch=slow_fetch, clock=lambda: now[0],
        background=True,
    )  # fmt: skip
    assert p.get().rerank_n == 30  # answered at once from the file default, fetch still running
    assert started.wait(2)
    gate.set()
    for _ in range(50):  # the refresh lands without a request waiting for it
        if p.version == 9:
            break
        threading.Event().wait(0.05)
    assert p.version == 9 and p.get().rerank_n == 11 and p.status == "ok v9"


def test_provider_rejects_an_artifact_for_another_embedder(tmp_path: Path) -> None:
    p = reg.ConfigProvider(
        cache=tmp_path / "x.json", fetch=lambda alias: (5, art(rerank_n=12)), clock=lambda: 0.0,
        expect={"embedder": "other-model@2"},
    )  # fmt: skip
    assert p.get().rerank_n == 30  # keeps the file default, does not serve the mismatched config
    assert p.status.startswith("rejected v5") and p.version is None
    assert not (tmp_path / "x.json").exists()
