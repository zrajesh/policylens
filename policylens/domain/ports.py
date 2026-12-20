"""Interfaces the services depend on. Concrete implementations live in adapters/ and repositories/."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Protocol

from policylens.domain.models import RunState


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
    def chunk(self, path: str) -> list[str]: ...


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class VectorStore(Protocol):
    def upsert(self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]]) -> None: ...

    def search(self, vector: list[float], top_k: int) -> list[dict[str, Any]]:
        """Payloads of the nearest points, best first."""
        ...


class Probe(Protocol):
    async def check(self) -> bool:
        """True when the dependency is reachable and healthy."""
        ...
