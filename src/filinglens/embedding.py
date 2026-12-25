"""bge-small embeddings on CPU. Model loads once per process."""

from __future__ import annotations

import os
import random
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from filinglens.config import get_settings

QUERY_PREFIX = "Represent this sentence for searching relevant passages: "  # queries only
DIM = 384


class Embedder:
    def __init__(self, model_name: str, batch_size: int, seed: int) -> None:
        import torch
        from huggingface_hub import snapshot_download
        from sentence_transformers import SentenceTransformer

        random.seed(seed)
        np.random.seed(seed)
        torch.manual_seed(seed)
        path = Path(snapshot_download(model_name))
        self.revision = path.name  # snapshot dir is named by the commit hash
        self.model_id = f"{model_name}@{self.revision}"
        self.batch_size = batch_size
        self._model: Any = SentenceTransformer(str(path), device="cpu")
        self._model.max_seq_length = 512
        self._model.tokenizer.model_max_length = 1_000_000  # counting only, silences the warning

    def token_count(self, text: str) -> int:
        tok = self._model.tokenizer
        return len(tok.encode(text, add_special_tokens=False))

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        """Documents get no prefix."""
        return self._encode(texts)

    def embed_queries(self, queries: list[str]) -> np.ndarray:
        return self._encode([QUERY_PREFIX + q for q in queries])

    def _encode(self, texts: list[str]) -> np.ndarray:
        vecs = self._model.encode(
            texts,
            batch_size=self.batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return np.asarray(vecs, dtype=np.float32)


@lru_cache
def get_embedder() -> Embedder:
    s = get_settings()
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    return Embedder(s.embed_model, s.embed_batch, s.seed)
