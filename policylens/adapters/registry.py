"""Chooses each provider adapter from configuration. The only place that decides real vs. simulator.

For every capability, `<CAPABILITY>_PROVIDER` is "auto" (default: the real provider when its keys are
set, otherwise the simulator), "simulator", or the real provider's name. Production refuses simulators.
"""

import secrets
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

import httpx

from policylens.adapters.providers.email import ResendEmail, SimulatedEmail
from policylens.adapters.providers.embeddings import OpenAIEmbedder, SimulatedEmbedder
from policylens.adapters.providers.llm import OpenAICompatibleLLM, SimulatedLLM
from policylens.adapters.providers.llm_quota import LLMQuota
from policylens.adapters.providers.malware import CloudmersiveScanner, SimulatedScanner
from policylens.adapters.providers.oauth import GoogleOAuth, SimulatedOAuth
from policylens.adapters.providers.parser import LlamaParseParser, SimulatedParser
from policylens.adapters.providers.reranker import CohereReranker, SimulatedReranker
from policylens.adapters.providers.storage import S3Storage, SimulatedStorage
from policylens.adapters.resilience import Retry, RetryPolicy
from policylens.core.settings import ConfigError, Settings
from policylens.domain.ports import (
    LLM,
    EmailSender,
    Embedder,
    MalwareScanner,
    OAuthProvider,
    ObjectStorage,
    Parser,
    Reranker,
)

CAPABILITIES = ("llm", "embeddings", "parser", "reranker", "storage", "email", "malware", "oauth")

# On the request path the whole call, retries included, takes at most 2 s (PRD section 12); each
# attempt gets up to 1.5 s of that. Background jobs move whole files, so they get more.
REQUEST_PATH = RetryPolicy(timeout_s=1.5, retries=3, base_delay_s=0.05, max_delay_s=0.4, deadline_s=2.0)
BACKGROUND = RetryPolicy(timeout_s=30.0, retries=3, base_delay_s=0.5, max_delay_s=8.0, deadline_s=180.0)

# Simulators are only for local development and tests. Every other environment needs real providers.
SIMULATOR_ENVIRONMENTS = frozenset({"development", "test"})


@dataclass(frozen=True)
class _Spec:
    real: str
    keys: tuple[tuple[str, str], ...]  # (env name, Settings attribute)
    policy: RetryPolicy


_SPECS: dict[str, _Spec] = {
    "llm": _Spec("openai", (("OPENAI_API_KEY", "openai_api_key"),), REQUEST_PATH),
    "embeddings": _Spec("openai", (("OPENAI_API_KEY", "openai_api_key"),), REQUEST_PATH),
    "parser": _Spec("llamaparse", (("LLAMA_CLOUD_API_KEY", "llama_cloud_api_key"),), BACKGROUND),
    "reranker": _Spec("cohere", (("COHERE_API_KEY", "cohere_api_key"),), REQUEST_PATH),
    "storage": _Spec(
        "s3",
        (("S3_ACCESS_KEY_ID", "s3_access_key_id"), ("S3_SECRET_ACCESS_KEY", "s3_secret_access_key")),
        BACKGROUND,
    ),
    "email": _Spec("resend", (("RESEND_API_KEY", "resend_api_key"),), REQUEST_PATH),
    "malware": _Spec("cloudmersive", (("CLOUDMERSIVE_API_KEY", "cloudmersive_api_key"),), BACKGROUND),
    "oauth": _Spec(
        "google",
        (("GOOGLE_CLIENT_ID", "google_client_id"), ("GOOGLE_CLIENT_SECRET", "google_client_secret")),
        REQUEST_PATH,
    ),
}

# GEMINI_API_KEY is another name for the LLM and embeddings key (see Settings.openai_api_key).
PROVIDER_KEYS = tuple(sorted({env for spec in _SPECS.values() for env, _ in spec.keys} | {"GEMINI_API_KEY"}))


@dataclass(frozen=True)
class Providers:
    llm: LLM
    embeddings: Embedder
    parser: Parser
    reranker: Reranker
    storage: ObjectStorage
    email: EmailSender
    malware: MalwareScanner
    oauth: OAuthProvider
    # The same embeddings provider under the background policy, for indexing whole documents in
    # ingestion steps: a 100-chunk batch must not be cut off at the 2 s request-path budget.
    bulk_embeddings: Embedder

    def describe(self) -> dict[str, str]:
        """Which provider each capability uses. Names only, never keys."""
        return {cap: str(getattr(getattr(self, cap), "provider", "unknown")) for cap in CAPABILITIES}


def resolve(capability: str, settings: Settings) -> str:
    """The provider name a capability will use: the real provider's name or "simulator"."""
    spec = _SPECS[capability]
    choice = str(getattr(settings, f"{capability}_provider")).strip().lower()
    missing = [env for env, attr in spec.keys if not getattr(settings, attr)]
    if choice == "auto":
        if 0 < len(missing) < len(spec.keys):
            raise ConfigError(f"{capability} has only some of its keys set; also set {', '.join(missing)}")
        return "simulator" if missing else spec.real
    if choice == "simulator":
        return "simulator"
    if choice == spec.real:
        if missing:
            raise ConfigError(f"{capability.upper()}_PROVIDER={spec.real} needs {', '.join(missing)}")
        return spec.real
    raise ConfigError(f"{capability.upper()}_PROVIDER must be auto, simulator or {spec.real}, not {choice!r}")


def build_providers(
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None = None,
    retry_override: Retry | None = None,
) -> Providers:
    """Build every adapter. `transport` and `retry_override` exist for tests (fake network, fake clock)."""
    chosen = {cap: resolve(cap, settings) for cap in CAPABILITIES}
    if settings.environment not in SIMULATOR_ENVIRONMENTS:
        simulated = [cap for cap, name in chosen.items() if name == "simulator"]
        if simulated:
            raise ConfigError(
                f"Simulators are not allowed in {settings.environment}: {', '.join(simulated)}. "
                "Set their provider keys, or APP_ENV=development for local use."
            )

    def retry(cap: str) -> Retry:
        return retry_override or Retry(_SPECS[cap].policy)

    s = settings

    def llm_retry() -> Retry:
        """The LLM's budget (ADR 0018): each attempt waits LLM_ATTEMPT_TIMEOUT_S for the response to start
        (1.5 s by default, as for every request-path adapter), and the first token may take up to
        LLM_FIRST_TOKEN_S in all, because a thinking model thinks before it streams."""
        if retry_override:
            return retry_override
        return Retry(
            replace(
                REQUEST_PATH,
                timeout_s=s.llm_attempt_timeout_s,
                retries=s.llm_retries,
                deadline_s=max(REQUEST_PATH.deadline_s or 0, s.llm_first_token_s),
            )
        )

    # Shared through a file by every process only when a limit is set; otherwise in memory.
    limited = bool(s.llm_daily_requests or s.llm_requests_per_minute)
    quota = LLMQuota(s.llm_budget_file if limited else None, s.llm_daily_requests, s.llm_requests_per_minute)
    sim_secret = secrets.token_bytes(32)  # per process: simulated links can't be forged from outside
    real: dict[str, Callable[[], Any]] = {
        "llm": lambda: OpenAICompatibleLLM(
            _key(s.openai_api_key),
            s.llm_model,
            s.openai_base_url,
            llm_retry(),
            transport,
            complete_s=s.llm_complete_timeout_s,
            quota=quota,
            reasoning_effort=s.llm_reasoning_effort or None,
            thinking_tokens=s.llm_thinking_tokens,
        ),
        "embeddings": lambda: OpenAIEmbedder(
            _key(s.openai_api_key), s.embed_model, s.openai_base_url, s.embed_dim, retry("embeddings"), transport
        ),
        "parser": lambda: LlamaParseParser(_key(s.llama_cloud_api_key), retry("parser"), transport),
        "reranker": lambda: CohereReranker(_key(s.cohere_api_key), s.rerank_model, retry("reranker"), transport),
        "storage": lambda: S3Storage(
            s.s3_endpoint_url,
            s.s3_bucket,
            s.s3_region,
            _key(s.s3_access_key_id),
            _key(s.s3_secret_access_key),
            retry("storage"),
            transport,
        ),
        "email": lambda: ResendEmail(_key(s.resend_api_key), s.email_from, retry("email"), transport),
        "malware": lambda: CloudmersiveScanner(_key(s.cloudmersive_api_key), retry("malware"), transport),
        "oauth": lambda: GoogleOAuth(_key(s.google_client_id), _key(s.google_client_secret), retry("oauth"), transport),
    }
    simulators: dict[str, Callable[[], Any]] = {
        "llm": lambda: SimulatedLLM(retry("llm")),
        "embeddings": lambda: SimulatedEmbedder(s.embed_dim, retry("embeddings")),
        "parser": lambda: SimulatedParser(retry("parser")),
        "reranker": lambda: SimulatedReranker(retry("reranker")),
        "storage": lambda: SimulatedStorage(s.sim_dir, s.s3_bucket, s.sim_storage_url, sim_secret, retry("storage")),
        "email": lambda: SimulatedEmail(s.sim_dir, s.email_from, retry("email")),
        "malware": lambda: SimulatedScanner(retry("malware")),
        "oauth": lambda: SimulatedOAuth(retry("oauth")),
    }
    built = {cap: (simulators if name == "simulator" else real)[cap]() for cap, name in chosen.items()}
    if chosen["embeddings"] == "simulator":
        bulk = built["embeddings"]
    else:
        bulk = OpenAIEmbedder(
            _key(s.openai_api_key),
            s.embed_model,
            s.openai_base_url,
            s.embed_dim,
            retry_override or Retry(BACKGROUND),
            transport,
            request_path=False,
        )
    return Providers(**built, bulk_embeddings=bulk)


def _key(value: str | None) -> str:
    if not value:  # resolve() already guarantees this; kept so a key can never be silently empty
        raise ConfigError("A provider key is missing")
    return value
