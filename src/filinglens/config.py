"""Settings loaded from environment variables (and .env for local runs)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

CHUNKER_VERSION = "c1"
EMBED_MODEL_NAME = "BAAI/bge-small-en-v1.5"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://filinglens:filinglens@127.0.0.1:5432/filinglens"
    redis_url: str = "redis://127.0.0.1:6379/0"
    sec_user_agent: str = ""
    edgar_rps: float = 5.0
    data_dir: Path = Path("data")
    embed_model: str = EMBED_MODEL_NAME
    embed_batch: int = 8
    # auto = cuda for ingest embedding when an NVIDIA GPU exists, else cpu. Query embedding,
    # rerank, cassettes and CI stay on CPU (R66).
    embed_device: Literal["auto", "cpu", "cuda"] = "auto"
    seed: int = 1234
    log_level: str = "INFO"
    deepseek_api_key: SecretStr = SecretStr("")
    generator_model: str = "deepseek-chat"
    judge_model: str = "deepseek-reasoner"
    portkey_url: str = "http://localhost:8787"
    mlflow_tracking_uri: str = "http://localhost:5000"

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"


@lru_cache
def get_settings() -> Settings:
    return Settings()
