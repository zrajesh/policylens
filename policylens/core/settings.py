"""Settings read from the environment, in one place, typed. Nothing else reads os.environ."""

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


def _env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


@dataclass(frozen=True)
class Settings:
    service_name: str = "policylens"
    environment: str = field(default_factory=lambda: _env("APP_ENV", "development"))
    log_level: str = field(default_factory=lambda: _env("LOG_LEVEL", "INFO"))
    upload_dir: Path = field(default_factory=lambda: Path(_env("UPLOAD_DIR", "uploads")).resolve())
    max_upload_bytes: int = field(default_factory=lambda: _env_int("MAX_UPLOAD_BYTES", 25 * 1024 * 1024))
    qdrant_url: str = field(default_factory=lambda: _env("QDRANT_URL", "http://localhost:6333"))
    qdrant_collection: str = field(default_factory=lambda: _env("QDRANT_COLLECTION", "docs"))
    inngest_api_base: str = field(default_factory=lambda: _env("INNGEST_API_BASE", "http://127.0.0.1:8288/v1"))
    inngest_dev: bool = field(default_factory=lambda: _env("INNGEST_DEV", "1") == "1")
    health_timeout_s: float = field(default_factory=lambda: float(_env("HEALTH_TIMEOUT_S", "1.0")))
    embed_model: str = field(default_factory=lambda: _env("EMBED_MODEL", "text-embedding-3-small"))
    embed_dim: int = field(default_factory=lambda: _env_int("EMBED_DIM", 1536))
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL", "gpt-4o-mini"))
    # Secret: never logged, never part of repr.
    openai_api_key: str | None = field(default_factory=lambda: os.getenv("OPENAI_API_KEY") or None, repr=False)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    load_dotenv()
    return Settings()
