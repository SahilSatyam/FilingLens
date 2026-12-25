"""Retriever config lifecycle in the MLflow registry. [R53-R57]

Model `filinglens-retriever`: each version's artifact is `config.json` (embedder, reranker,
chunker version, RRF and search parameters, top-k, prompt versions). Flow:

  register -> tag-eval (eval_status=passed|failed) -> promote staging -> smoke -> promote production
  rollback moves `production` back to the version it replaced. No data migration is involved.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mlflow import MlflowClient
from pydantic import BaseModel, ConfigDict

from filinglens.config import CHUNKER_VERSION, get_settings
from filinglens.eval.retrieval_eval import DEFAULT_CONFIG, RetrievalConfig
from filinglens.logging import get_logger
from filinglens.retrieval.search import RRF_K

log = get_logger(__name__)
MODEL = "filinglens-retriever"
CACHE = Path("data/cache/retriever_config.json")
CONFIG_TAG = "config_json"
REFRESH_S = 60.0


class RegistryError(RuntimeError):
    """A promotion rule was not met."""


class RetrieverArtifact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    retrieval: RetrievalConfig
    embedder: str
    reranker: str
    chunker_version: str
    rrf_k: int
    prompts: dict[str, str]


def client() -> MlflowClient:
    return MlflowClient(tracking_uri=get_settings().mlflow_tracking_uri)


def build_artifact(
    cfg: RetrievalConfig, embedder: str, reranker: str, prompts: dict[str, str]
) -> RetrieverArtifact:
    return RetrieverArtifact(
        retrieval=cfg, embedder=embedder, reranker=reranker, chunker_version=CHUNKER_VERSION,
        rrf_k=RRF_K, prompts=prompts,
    )  # fmt: skip


def register(art: RetrieverArtifact, c: MlflowClient | None = None) -> int:
    """Log the config as an artifact and create a new model version. Returns the version."""
    import mlflow

    c = c or client()
    mlflow.set_tracking_uri(get_settings().mlflow_tracking_uri)
    mlflow.set_experiment("filinglens-registry")
    with mlflow.start_run(run_name="register-retriever-config") as run:
        mlflow.log_dict(json.loads(art.model_dump_json()), "config/config.json")
        run_id = run.info.run_id
        src = f"{run.info.artifact_uri}/config"
    try:
        c.create_registered_model(MODEL)
    except Exception:  # noqa: BLE001 - already exists
        pass
    mv = c.create_model_version(MODEL, source=src, run_id=run_id)
    # Same config as a tag: the serving API reads it with one bounded HTTP call.
    c.set_model_version_tag(MODEL, str(mv.version), CONFIG_TAG, art.model_dump_json())
    return int(mv.version)


def tag_eval(
    version: int, passed: bool, eval_run_id: str, dataset_hash: str, c: MlflowClient | None = None
) -> None:
    c = c or client()
    c.set_model_version_tag(MODEL, str(version), "eval_status", "passed" if passed else "failed")
    c.set_model_version_tag(MODEL, str(version), "eval_run_id", eval_run_id)
    c.set_model_version_tag(MODEL, str(version), "dataset_hash", dataset_hash)


def _alias_version(c: MlflowClient, alias: str) -> int | None:
    try:
        return int(c.get_model_version_by_alias(MODEL, alias).version)
    except Exception:  # noqa: BLE001 - alias not set
        return None


def promote(
    version: int, alias: str, current_dataset_hash: str, c: MlflowClient | None = None
) -> None:
    """staging needs eval_status=passed on the current dataset; production needs staging plus a
    passed smoke test. Raises RegistryError otherwise."""
    c = c or client()
    mv = c.get_model_version(MODEL, str(version))
    tags = mv.tags or {}
    if alias == "staging":
        if tags.get("eval_status") != "passed":
            raise RegistryError(f"version {version} has eval_status={tags.get('eval_status')}")
        if tags.get("dataset_hash") != current_dataset_hash:
            raise RegistryError("the tagged eval run used a different dataset hash")
    elif alias == "production":
        if _alias_version(c, "staging") != version:
            raise RegistryError(f"version {version} is not in staging")
        if tags.get("smoke_status") != "passed":
            raise RegistryError(f"version {version} has no passed smoke test")
        prev = _alias_version(c, "production")
        if prev is not None and prev != version:
            c.set_model_version_tag(MODEL, str(version), "prev_production", str(prev))
    else:
        raise RegistryError("alias must be staging or production")
    c.set_registered_model_alias(MODEL, alias, str(version))
    _alias_prompts(alias)


def _alias_prompts(alias: str) -> None:
    """Prompts use the same alias flow (R57). Best effort: aliases the latest prompt versions."""
    try:
        from mlflow.genai import load_prompt, set_prompt_alias

        for name in ("filinglens-answer", "filinglens-judge"):
            set_prompt_alias(name, alias, load_prompt(f"prompts:/{name}@latest").version)
    except Exception as e:  # noqa: BLE001
        log.warning("prompt alias not set", extra={"error": type(e).__name__})


def rollback(c: MlflowClient | None = None) -> int:
    """Move `production` to the version it replaced. Returns the version now in production."""
    c = c or client()
    cur = _alias_version(c, "production")
    if cur is None:
        raise RegistryError("no production version")
    prev = (c.get_model_version(MODEL, str(cur)).tags or {}).get("prev_production")
    if not prev:
        raise RegistryError(f"version {cur} has no previous production version")
    c.set_registered_model_alias(MODEL, "production", prev)
    return int(prev)


def fetch_alias(
    alias: str = "production", c: MlflowClient | None = None
) -> tuple[int, RetrieverArtifact]:
    import mlflow

    c = c or client()
    mv = c.get_model_version_by_alias(MODEL, alias)
    tagged = (mv.tags or {}).get(CONFIG_TAG)
    if tagged:
        return int(mv.version), RetrieverArtifact.model_validate_json(tagged)
    local = mlflow.artifacts.download_artifacts(
        artifact_uri=f"{mv.source}/config.json", tracking_uri=get_settings().mlflow_tracking_uri
    )
    return int(mv.version), RetrieverArtifact.model_validate_json(Path(local).read_text("utf-8"))


class ConfigProvider:
    """Serves the retrieval config by alias, refreshed at most every 60 s, with a cached copy.

    Status: `ok vN` (loaded from the alias), `degraded vN (cached)` (MLflow down, last good copy),
    or `file-default` (nothing registered yet: eval/retrieval_config.json).
    """

    def __init__(
        self,
        alias: str = "production",
        cache: Path = CACHE,
        refresh_s: float = REFRESH_S,
        fetch: Callable[[str], tuple[int, RetrieverArtifact]] = fetch_alias,
        clock: Callable[[], float] = time.monotonic,
        background: bool = False,
    ) -> None:
        # Short MLflow timeouts: a registry outage must not stall requests.
        os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "1")
        os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "5")
        self.alias, self.cache, self.refresh_s = alias, cache, refresh_s
        self._fetch, self._clock, self._background = fetch, clock, background
        self._lock = threading.Lock()
        self._art: RetrieverArtifact | None = None
        self.version: int | None = None
        self.status = "file-default"
        self._at = float("-inf")
        self._load_cache()

    def _load_cache(self) -> None:
        try:
            d = json.loads(self.cache.read_text("utf-8"))
            self._art = RetrieverArtifact.model_validate(d["artifact"])
            self.version = int(d["version"])
            self.status = f"degraded v{self.version} (cached)"
        except (OSError, ValueError, KeyError):
            pass

    def refresh_now(self) -> None:
        """Blocking refresh (used at startup and in tests)."""
        if self._lock.acquire(blocking=False):
            try:
                self._refresh()
            finally:
                self._lock.release()

    def _refresh(self) -> None:
        self._at = self._clock()
        try:
            v, art = self._fetch(self.alias)
        except Exception as e:  # noqa: BLE001 - MLflow down or alias unset: keep the last good one
            log.warning(
                "retriever alias fetch failed",
                extra={"error": type(e).__name__, "detail": str(e)[:160]},
            )
            if self._art is not None:
                self.status = f"degraded v{self.version} (cached)"
            return
        if v != self.version or not self.status.startswith("ok"):
            log.info("retriever config loaded", extra={"alias": self.alias, "version": v})
        self._art, self.version, self.status = art, v, f"ok v{v}"
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        self.cache.write_text(
            json.dumps({"version": v, "artifact": json.loads(art.model_dump_json())}), "utf-8"
        )

    def get(self) -> RetrievalConfig:
        if self._clock() - self._at >= self.refresh_s:
            if self._background:  # never block a request on MLflow
                self._at = self._clock()
                threading.Thread(target=self.refresh_now, daemon=True).start()
            else:
                self.refresh_now()
        if self._art is not None:
            return self._art.retrieval
        return RetrievalConfig.model_validate_json(DEFAULT_CONFIG.read_text("utf-8"))

    def info(self) -> dict[str, Any]:
        self.get()
        return {"status": self.status, "version": self.version}
