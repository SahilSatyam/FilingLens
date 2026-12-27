"""EMBED_DEVICE resolution. No GPU, no download: torch.cuda and SentenceTransformer are mocked."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import torch

import filinglens.embedding as emb
from filinglens.config import get_settings


@pytest.fixture(autouse=True)
def fake_model(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    devices: list[str] = []

    class FakeST:
        def __init__(self, path: str, device: str) -> None:
            devices.append(device)

    snap = tmp_path / "rev123"
    snap.mkdir()
    monkeypatch.setattr("huggingface_hub.snapshot_download", lambda name: str(snap))
    monkeypatch.setattr("sentence_transformers.SentenceTransformer", FakeST)
    emb._embedder.cache_clear()
    get_settings.cache_clear()
    return devices


def _cuda(monkeypatch: pytest.MonkeyPatch, available: bool) -> None:
    monkeypatch.setattr(torch.cuda, "is_available", lambda: available)


def test_auto_picks_cpu_without_gpu(monkeypatch: pytest.MonkeyPatch, fake_model: list[str]) -> None:
    _cuda(monkeypatch, False)
    monkeypatch.setenv("EMBED_DEVICE", "auto")
    get_settings.cache_clear()
    e: Any = emb.get_embedder()
    assert e.device == "cpu" and fake_model == ["cpu"]


def test_auto_picks_cuda_with_gpu(monkeypatch: pytest.MonkeyPatch, fake_model: list[str]) -> None:
    _cuda(monkeypatch, True)
    monkeypatch.setenv("EMBED_DEVICE", "auto")
    get_settings.cache_clear()
    e: Any = emb.get_embedder()
    assert e.device == "cuda" and fake_model == ["cuda"]
    assert e.model_id == "BAAI/bge-small-en-v1.5@rev123" or e.model_id.endswith("@rev123")


def test_query_embedder_is_cpu_even_if_cuda_forced(
    monkeypatch: pytest.MonkeyPatch, fake_model: list[str]
) -> None:
    _cuda(monkeypatch, True)
    monkeypatch.setenv("EMBED_DEVICE", "cuda")
    get_settings.cache_clear()
    assert emb.get_query_embedder().device == "cpu"
    assert fake_model == ["cpu"]


def test_forced_cuda_without_gpu_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _cuda(monkeypatch, False)
    monkeypatch.setenv("EMBED_DEVICE", "cuda")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="no CUDA device"):
        emb.get_embedder()
