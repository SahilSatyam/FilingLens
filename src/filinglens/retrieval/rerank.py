"""Cross-encoder reranker (MiniLM-L6) over the fused candidates. [R21]"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"


class Reranker:
    def __init__(self, model_name: str = RERANK_MODEL) -> None:
        from huggingface_hub import snapshot_download
        from sentence_transformers import CrossEncoder

        path = Path(snapshot_download(model_name))
        self.model_id = f"{model_name}@{path.name}"
        self._model: Any = CrossEncoder(str(path), device="cpu", max_length=512)

    def score(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        scores = self._model.predict(
            [(query, t) for t in texts], batch_size=16, show_progress_bar=False
        )
        return [float(s) for s in scores]


@lru_cache
def get_reranker() -> Reranker:
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    return Reranker()
