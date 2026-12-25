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
    _alias_prompts(alias, _artifact_of(c, version))


def _artifact_of(c: MlflowClient, version: int) -> RetrieverArtifact | None:
    tagged = (c.get_model_version(MODEL, str(version)).tags or {}).get(CONFIG_TAG)
    return RetrieverArtifact.model_validate_json(tagged) if tagged else None


def retriever_version_of(art: RetrieverArtifact) -> str:
    """Same id the pipeline writes into eval metrics files (`retriever_version`)."""
    from filinglens.eval.retrieval_eval import _short_hash

    return "r-" + _short_hash(
        {**art.retrieval.model_dump(), "embedder": art.embedder, "reranker": art.reranker}
    )


def _alias_prompts(alias: str, art: RetrieverArtifact | None) -> None:
    """Prompts follow the same alias (R57): point it at the registry version whose text has the
    hash recorded in this retriever version's artifact, not simply the newest one."""
    if art is None:
        log.warning("prompt alias not set: version has no config tag")
        return
    try:
        import hashlib

        from mlflow.genai import load_prompt, set_prompt_alias

        for name, file_version in art.prompts.items():
            want = file_version.split("@", 1)[1]
            latest = int(load_prompt(f"prompts:/{name}@latest").version)
            for n in range(latest, 0, -1):
                text = load_prompt(f"prompts:/{name}/{n}").template
                if hashlib.sha256(str(text).encode()).hexdigest()[:8] == want:
                    set_prompt_alias(name, alias, n)
                    break
            else:
                log.warning("prompt version not in registry", extra={"prompt": file_version})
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
    _alias_prompts("production", _artifact_of(c, int(prev)))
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


class _State(BaseModel):
    """One immutable snapshot, swapped whole so a reader never mixes two refreshes."""

    model_config = ConfigDict(frozen=True)

    art: RetrieverArtifact | None
    version: int | None
    status: str


class ConfigProvider:
    """Serves the retrieval config by alias, refreshed at most every 60 s, with a cached copy.

    Status: `ok vN` (loaded from the alias), `degraded vN (cached)` (MLflow down, last good copy),
    `rejected vN (...)` (the alias names an embedder, reranker or chunker this process did not
    load, so the last good config stays), or `file-default` (nothing registered yet).
    """

    def __init__(
        self,
        alias: str = "production",
        cache: Path = CACHE,
        refresh_s: float = REFRESH_S,
        fetch: Callable[[str], tuple[int, RetrieverArtifact]] = fetch_alias,
        clock: Callable[[], float] = time.monotonic,
        background: bool = False,
        expect: dict[str, str] | None = None,
    ) -> None:
        # Short MLflow timeouts: a registry outage must not stall requests.
        os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "1")
        os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "5")
        self.alias, self.cache, self.refresh_s = alias, cache, refresh_s
        self._fetch, self._clock, self._background = fetch, clock, background
        self._expect = expect or {}  # embedder / reranker / chunker_version actually loaded
        self._lock = threading.Lock()
        self._state = _State(art=None, version=None, status="file-default")
        self._at = float("-inf")
        self._load_cache()

    @property
    def version(self) -> int | None:
        return self._state.version

    @property
    def status(self) -> str:
        return self._state.status

    def _mismatch(self, art: RetrieverArtifact) -> str | None:
        for k, want in self._expect.items():
            got = getattr(art, k)
            if got != want:
                return f"{k} {got} != loaded {want}"
        return None

    def _load_cache(self) -> None:
        try:
            d = json.loads(self.cache.read_text("utf-8"))
            art = RetrieverArtifact.model_validate(d["artifact"])
            v = int(d["version"])
        except (OSError, ValueError, KeyError):
            return
        if self._mismatch(art) is None:
            self._state = _State(art=art, version=v, status=f"degraded v{v} (cached)")

    def refresh_now(self) -> None:
        """Blocking refresh (used at startup and in tests)."""
        if self._lock.acquire(blocking=False):
            try:
                self._refresh()
            finally:
                self._lock.release()

    def _refresh(self) -> None:
        self._at = self._clock()
        cur = self._state
        try:
            v, art = self._fetch(self.alias)
        except Exception as e:  # noqa: BLE001 - MLflow down or alias unset: keep the last good one
            log.warning(
                "retriever alias fetch failed",
                extra={"error": type(e).__name__, "detail": str(e)[:160]},
            )
            if cur.art is not None:
                self._state = cur.model_copy(update={"status": f"degraded v{cur.version} (cached)"})
            return
        bad = self._mismatch(art)
        if bad:
            log.error("retriever alias rejected", extra={"version": v, "reason": bad})
            self._state = cur.model_copy(update={"status": f"rejected v{v} ({bad})"})
            return
        if v != cur.version or not cur.status.startswith("ok"):
            log.info("retriever config loaded", extra={"alias": self.alias, "version": v})
        self._state = _State(art=art, version=v, status=f"ok v{v}")
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.cache.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"version": v, "artifact": json.loads(art.model_dump_json())}), "utf-8"
        )
        os.replace(tmp, self.cache)  # atomic: a crash never leaves half a cache file

    def get(self) -> RetrievalConfig:
        if self._clock() - self._at >= self.refresh_s:
            if self._background:  # never block a request on MLflow
                self._at = self._clock()
                threading.Thread(target=self.refresh_now, daemon=True).start()
            else:
                self.refresh_now()
        st = self._state
        if st.art is not None:
            return st.art.retrieval
        return RetrievalConfig.model_validate_json(DEFAULT_CONFIG.read_text("utf-8"))

    def info(self) -> dict[str, Any]:
        self.get()
        st = self._state
        return {"status": st.status, "version": st.version}
