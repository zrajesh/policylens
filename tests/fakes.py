"""In-memory fakes for the service ports. Synthetic data only."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from policylens.domain.errors import UpstreamUnavailable
from policylens.domain.models import RunState


class FakeQueue:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self.fail = fail
        self.state = RunState(status="Pending")

    async def send(self, name: str, data: dict[str, Any]) -> str:
        if self.fail:
            raise UpstreamUnavailable("Could not reach the job queue")
        self.sent.append((name, data))
        return "01JABCDEFGHJKMNPQRSTVWXYZ0"

    async def run_state(self, event_id: str) -> RunState:
        if self.fail:
            raise UpstreamUnavailable("Could not reach the job queue")
        return self.state


async def stream(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


class FakeChunker:
    def __init__(self, chunks: list[str]) -> None:
        self.chunks = chunks

    def chunk(self, path: str) -> list[str]:
        return list(self.chunks)


class FakeEmbedder:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(texts)
        return [[float(len(t)), 1.0] for t in texts]


class FakeStore:
    def __init__(self, results: list[dict[str, Any]] | None = None) -> None:
        self.upserts: list[tuple[list[str], list[list[float]], list[dict[str, Any]]]] = []
        self.results = results or []
        self.searches: list[tuple[list[float], int]] = []

    def upsert(self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]]) -> None:
        self.upserts.append((ids, vectors, payloads))

    def search(self, vector: list[float], top_k: int) -> list[dict[str, Any]]:
        self.searches.append((vector, top_k))
        return self.results[:top_k]


def files_in(path: Path) -> list[Path]:
    return sorted(path.iterdir()) if path.exists() else []
