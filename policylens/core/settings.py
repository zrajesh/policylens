"""Settings read from the environment, in one place, typed. Nothing else reads os.environ."""

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv


class ConfigError(RuntimeError):
    pass


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


def _secret(name: str) -> str | None:
    """A key that is unset, empty or only whitespace counts as missing."""
    return (os.getenv(name) or "").strip() or None


GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


def _llm_base_url() -> str:
    """OPENAI_BASE_URL wins; with only a Gemini key, Google's OpenAI-compatible endpoint is used."""
    explicit = _secret("OPENAI_BASE_URL")
    if explicit:
        return explicit
    return GEMINI_BASE_URL if _secret("GEMINI_API_KEY") else "https://api.openai.com/v1"


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number of seconds, not {raw!r}") from exc


def _env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


ENVIRONMENTS = frozenset({"development", "test", "staging", "production"})
JOBS_PROVIDERS = frozenset({"inngest", "simulator"})
SIMULATOR_ENVIRONMENTS = frozenset({"development", "test"})


@dataclass(frozen=True)
class RateLimits:
    """Requests allowed per window (feature 1.0). Counted per session and per IP."""

    window_s: int = field(default_factory=lambda: _env_int("RATE_WINDOW_S", 3600))
    uploads_per_session: int = field(default_factory=lambda: _env_int("RATE_UPLOADS_PER_SESSION", 10))
    uploads_per_ip: int = field(default_factory=lambda: _env_int("RATE_UPLOADS_PER_IP", 30))
    questions_per_session: int = field(default_factory=lambda: _env_int("RATE_QUESTIONS_PER_SESSION", 60))
    questions_per_ip: int = field(default_factory=lambda: _env_int("RATE_QUESTIONS_PER_IP", 200))
    sessions_per_ip: int = field(default_factory=lambda: _env_int("RATE_SESSIONS_PER_IP", 20))


@dataclass(frozen=True)
class Settings:
    service_name: str = "policylens"
    # No default: a deployment that forgets APP_ENV must not quietly run as development (simulated
    # sign-in and malware scan). Local scripts and the test suite set it explicitly.
    environment: str = field(default_factory=lambda: _env("APP_ENV", "").strip().lower())
    log_level: str = field(default_factory=lambda: _env("LOG_LEVEL", "INFO"))
    max_upload_bytes: int = field(default_factory=lambda: _env_int("MAX_UPLOAD_BYTES", 25 * 1024 * 1024))
    # Local default: trust auth on localhost, so the URL carries no password (see scripts/services.sh).
    database_url: str = field(
        default_factory=lambda: _env("DATABASE_URL", "postgresql+asyncpg://policylens@localhost:5432/policylens"),
        repr=False,
    )
    db_pool_size: int = field(default_factory=lambda: _env_int("DB_POOL_SIZE", 5))
    db_statement_timeout_ms: int = field(default_factory=lambda: _env_int("DB_STATEMENT_TIMEOUT_MS", 5000))
    redis_url: str = field(default_factory=lambda: _env("REDIS_URL", "redis://localhost:6379/0"), repr=False)
    # Rate limiting must never hold a request up: past this, Redis counts as down and limits fail open.
    redis_timeout_s: float = field(default_factory=lambda: _env_float("REDIS_TIMEOUT_S", 0.5))
    rate_limits: RateLimits = field(default_factory=RateLimits)
    # Policies one anonymous session may keep (feature 1.0).
    session_policy_limit: int = field(default_factory=lambda: _env_int("SESSION_POLICY_LIMIT", 3))
    # Behind a reverse proxy the client address is the last X-Forwarded-For entry. Off by default, so a
    # client can't pick its own address to dodge per-IP limits.
    trust_proxy: bool = field(default_factory=lambda: _env("TRUST_PROXY", "0") == "1")
    # Where jobs run: "inngest", or "simulator" (in-process, development and test only).
    jobs_provider: str = field(default_factory=lambda: _env("JOBS_PROVIDER", "inngest").strip().lower())
    s3_endpoint_url: str = field(default_factory=lambda: _env("S3_ENDPOINT_URL", "http://localhost:9000"))
    qdrant_url: str = field(default_factory=lambda: _env("QDRANT_URL", "http://localhost:6333"))
    qdrant_collection: str = field(default_factory=lambda: _env("QDRANT_COLLECTION", "docs"))
    inngest_api_base: str = field(default_factory=lambda: _env("INNGEST_API_BASE", "http://127.0.0.1:8288/v1"))
    # Production mode (signed requests) unless dev mode is asked for explicitly.
    inngest_dev: bool = field(default_factory=lambda: _env("INNGEST_DEV", "0") == "1")
    inngest_base_url: str | None = field(default_factory=lambda: _secret("INNGEST_BASE_URL"))
    # Processing status stream (1.11): how often it checks the session's documents, and how long one
    # stream lasts before the browser reconnects.
    status_poll_s: float = field(default_factory=lambda: _env_float("STATUS_POLL_S", 1.0))
    status_stream_max_s: float = field(default_factory=lambda: _env_float("STATUS_STREAM_MAX_S", 300.0))
    health_timeout_s: float = field(default_factory=lambda: float(_env("HEALTH_TIMEOUT_S", "1.0")))
    embed_model: str = field(default_factory=lambda: _env("EMBED_MODEL", "text-embedding-3-small"))
    embed_dim: int = field(default_factory=lambda: _env_int("EMBED_DIM", 1536))
    llm_model: str = field(default_factory=lambda: _secret("LLM_MODEL") or _secret("GEMINI_MODEL") or "gpt-4o-mini")
    # Longest a collected (not streamed) answer may take before the fallback reply is sent.
    llm_complete_timeout_s: float = field(default_factory=lambda: _env_float("LLM_COMPLETE_TIMEOUT_S", 20.0))
    openai_base_url: str = field(default_factory=_llm_base_url)
    rerank_model: str = field(default_factory=lambda: _env("RERANK_MODEL", "rerank-v3.5"))
    s3_bucket: str = field(default_factory=lambda: _env("S3_BUCKET", "policylens"))
    s3_region: str = field(default_factory=lambda: _env("S3_REGION", "auto"))
    email_from: str = field(default_factory=lambda: _env("EMAIL_FROM", "PolicyLens <no-reply@policylens.local>"))
    # Where simulators keep their state (stored objects, sent emails) so tests and the app can read it.
    sim_dir: Path = field(default_factory=lambda: Path(_env("SIM_DIR", ".local/sim")).resolve())
    sim_storage_url: str = field(default_factory=lambda: _env("SIM_STORAGE_URL", "/_sim/storage"))
    # Which implementation each capability uses: "auto" (the real provider when its key is set,
    # otherwise the simulator), "simulator", or a provider name. See adapters/registry.py.
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "auto"))
    embeddings_provider: str = field(default_factory=lambda: _env("EMBEDDINGS_PROVIDER", "auto"))
    parser_provider: str = field(default_factory=lambda: _env("PARSER_PROVIDER", "auto"))
    reranker_provider: str = field(default_factory=lambda: _env("RERANKER_PROVIDER", "auto"))
    storage_provider: str = field(default_factory=lambda: _env("STORAGE_PROVIDER", "auto"))
    email_provider: str = field(default_factory=lambda: _env("EMAIL_PROVIDER", "auto"))
    malware_provider: str = field(default_factory=lambda: _env("MALWARE_PROVIDER", "auto"))
    oauth_provider: str = field(default_factory=lambda: _env("OAUTH_PROVIDER", "auto"))
    # Secrets: never logged, never part of repr.
    # The LLM key: GEMINI_API_KEY (Google AI Studio) or OPENAI_API_KEY, both through the OpenAI-compatible API.
    openai_api_key: str | None = field(
        default_factory=lambda: _secret("GEMINI_API_KEY") or _secret("OPENAI_API_KEY"), repr=False
    )
    llama_cloud_api_key: str | None = field(default_factory=lambda: _secret("LLAMA_CLOUD_API_KEY"), repr=False)
    cohere_api_key: str | None = field(default_factory=lambda: _secret("COHERE_API_KEY"), repr=False)
    s3_access_key_id: str | None = field(default_factory=lambda: _secret("S3_ACCESS_KEY_ID"), repr=False)
    s3_secret_access_key: str | None = field(default_factory=lambda: _secret("S3_SECRET_ACCESS_KEY"), repr=False)
    resend_api_key: str | None = field(default_factory=lambda: _secret("RESEND_API_KEY"), repr=False)
    cloudmersive_api_key: str | None = field(default_factory=lambda: _secret("CLOUDMERSIVE_API_KEY"), repr=False)
    google_client_id: str | None = field(default_factory=lambda: _secret("GOOGLE_CLIENT_ID"), repr=False)
    google_client_secret: str | None = field(default_factory=lambda: _secret("GOOGLE_CLIENT_SECRET"), repr=False)
    inngest_signing_key: str | None = field(default_factory=lambda: _secret("INNGEST_SIGNING_KEY"), repr=False)
    inngest_event_key: str | None = field(default_factory=lambda: _secret("INNGEST_EVENT_KEY"), repr=False)

    def validate(self) -> None:
        """Fail fast at startup on unsafe or incomplete configuration."""
        if not self.environment:
            raise ConfigError(
                "APP_ENV is not set. Deployments set production or staging; use APP_ENV=development locally."
            )
        if not 1 <= self.llm_complete_timeout_s <= 300:
            raise ConfigError("LLM_COMPLETE_TIMEOUT_S must be between 1 and 300 seconds")
        if self.environment not in ENVIRONMENTS:
            raise ConfigError(f"APP_ENV must be one of {', '.join(sorted(ENVIRONMENTS))}, not {self.environment!r}")
        if self.jobs_provider not in JOBS_PROVIDERS:
            raise ConfigError(f"JOBS_PROVIDER must be inngest or simulator, not {self.jobs_provider!r}")
        if self.jobs_provider == "simulator" and self.environment not in SIMULATOR_ENVIRONMENTS:
            raise ConfigError("JOBS_PROVIDER=simulator runs jobs in-process and is only for development and test")
        if self.session_policy_limit < 1:
            raise ConfigError("SESSION_POLICY_LIMIT must be at least 1")
        if min(vars(self.rate_limits).values()) < 1:
            raise ConfigError("Every RATE_* limit and RATE_WINDOW_S must be at least 1")
        if not self.inngest_dev:
            missing = [
                name
                for name, value in (
                    ("INNGEST_SIGNING_KEY", self.inngest_signing_key),
                    ("INNGEST_EVENT_KEY", self.inngest_event_key),
                )
                if not value
            ]
            if missing:
                raise ConfigError(
                    f"Inngest production mode needs {', '.join(missing)}. Set them, or set INNGEST_DEV=1 for local dev."
                )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    load_dotenv()
    return Settings()
