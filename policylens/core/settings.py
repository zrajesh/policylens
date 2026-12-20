"""Settings read from the environment (one place, typed)."""

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


@dataclass(frozen=True)
class Settings:
    service_name: str = "policylens"
    environment: str = field(default_factory=lambda: os.getenv("APP_ENV", "development"))
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    upload_dir: Path = field(default_factory=lambda: Path(os.getenv("UPLOAD_DIR", "uploads")).resolve())
    max_upload_bytes: int = field(default_factory=lambda: _env_int("MAX_UPLOAD_BYTES", 25 * 1024 * 1024))
    qdrant_url: str = field(default_factory=lambda: os.getenv("QDRANT_URL", "http://localhost:6333"))
    inngest_api_base: str = field(default_factory=lambda: os.getenv("INNGEST_API_BASE", "http://127.0.0.1:8288/v1"))
    health_timeout_s: float = field(default_factory=lambda: float(os.getenv("HEALTH_TIMEOUT_S", "1.0")))


def get_settings() -> Settings:
    return Settings()
