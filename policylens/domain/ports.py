"""Interfaces the services depend on. Concrete implementations live in adapters/ and repositories/."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Protocol

from policylens.domain.models import OAuthIdentity, ParsedDocument, Ranked, RunState, ScanResult
from policylens.domain.policy import RetryPolicy

ChatMessage = dict[str, str]


class JobQueue(Protocol):
    async def send(self, name: str, data: dict[str, Any]) -> str:
        """Queue a job and return its event id. Raises UpstreamUnavailable."""
        ...

    async def run_state(self, event_id: str) -> RunState:
        """Latest run state for an event. Raises UpstreamUnavailable."""
        ...


class UploadStore(Protocol):
    async def save(self, chunks: AsyncIterator[bytes], max_bytes: int) -> Path:
        """Persist the stream. Raises PayloadTooLarge (and leaves nothing behind) when over max_bytes."""
        ...

    def read_head(self, path: Path, size: int) -> bytes: ...

    def delete(self, path: Path) -> None: ...


class Chunker(Protocol):
    async def chunk(self, path: str) -> list[str]: ...


class VectorStore(Protocol):
    async def upsert(self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]]) -> None: ...

    async def search(self, vector: list[float], top_k: int) -> list[dict[str, Any]]:
        """Payloads of the nearest points, best first."""
        ...


# Provider adapters. Every implementation has a deterministic simulator (adapters/), carries its
# `provider` name, its RetryPolicy as `policy`, and whether it sits on the request path. Every
# method raises UpstreamUnavailable when the provider fails, times out or is unreachable.


class ProviderAdapter(Protocol):
    @property
    def provider(self) -> str:
        """The provider's name, or "simulator"."""
        ...

    @property
    def request_path(self) -> bool:
        """True when users wait on this call; its timeout is then at most 2 s."""
        ...

    @property
    def policy(self) -> RetryPolicy: ...


class LLM(ProviderAdapter, Protocol):
    async def complete(self, messages: list[ChatMessage], max_tokens: int = 1024, temperature: float = 0.2) -> str: ...

    def stream(
        self, messages: list[ChatMessage], max_tokens: int = 1024, temperature: float = 0.2
    ) -> AsyncIterator[str]:
        """Answer text in pieces as the provider produces them."""
        ...


class Embedder(ProviderAdapter, Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class Parser(ProviderAdapter, Protocol):
    async def parse(self, content: bytes, filename: str) -> ParsedDocument: ...


class Reranker(ProviderAdapter, Protocol):
    async def rerank(self, query: str, documents: list[str], top_n: int) -> list[Ranked]:
        """The top_n documents by relevance, best first, as indexes into `documents`."""
        ...


class ObjectStorage(ProviderAdapter, Protocol):
    async def put(self, key: str, content: bytes, content_type: str) -> None: ...

    async def get(self, key: str) -> bytes:
        """Raises NotFound when the key does not exist."""
        ...

    async def delete(self, key: str) -> None:
        """Idempotent: deleting a missing key succeeds."""
        ...

    def presign_put(self, key: str, content_type: str, expires_s: int) -> str: ...

    def presign_get(self, key: str, expires_s: int) -> str: ...


class EmailSender(ProviderAdapter, Protocol):
    async def send(self, to: str, subject: str, text: str, idempotency_key: str | None = None) -> str:
        """Send one transactional email and return the provider's message id."""
        ...


class MalwareScanner(ProviderAdapter, Protocol):
    async def scan(self, content: bytes, filename: str) -> ScanResult: ...


class OAuthProvider(ProviderAdapter, Protocol):
    def authorization_url(self, state: str, code_challenge: str, redirect_uri: str) -> str: ...

    async def exchange_code(self, code: str, code_verifier: str, redirect_uri: str) -> OAuthIdentity: ...


class Probe(Protocol):
    async def check(self) -> bool:
        """True when the dependency is reachable and healthy."""
        ...
