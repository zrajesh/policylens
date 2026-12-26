"""In-memory fakes for the service ports. Synthetic data only."""

import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from policylens.domain.errors import NotFound, PolicyLimitReached, Unauthenticated, UpstreamUnavailable
from policylens.domain.models import AnonymousSession, NewUpload, RunState
from policylens.domain.policy import RetryPolicy

USER_A = uuid.UUID("00000000-0000-4000-8000-0000000000a1")
USER_B = uuid.UUID("00000000-0000-4000-8000-0000000000b2")


def anon_session(user_id: uuid.UUID = USER_A) -> AnonymousSession:
    now = datetime.now(UTC)
    return AnonymousSession(id=uuid.uuid4(), user_id=user_id, created_at=now, expires_at=now + timedelta(days=7))


class FakeQueue:
    """Records sent events; a run is visible only to the user named in its event."""

    def __init__(self, fail: bool = False) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self.fail = fail
        self.state = RunState(status="Pending")
        self.lookups: list[tuple[str, uuid.UUID]] = []

    async def send(self, name: str, data: dict[str, Any]) -> str:
        if self.fail:
            raise UpstreamUnavailable("Could not reach the job queue")
        self.sent.append((name, data))
        return "01JABCDEFGHJKMNPQRSTVWXYZ0"

    async def run_state(self, event_id: str, *, user_id: uuid.UUID) -> RunState:
        self.lookups.append((event_id, user_id))
        if self.fail:
            raise UpstreamUnavailable("Could not reach the job queue")
        if not any(data.get("user_id") == str(user_id) for _, data in self.sent):
            raise NotFound("We couldn't find that run.")
        return self.state


async def stream(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


class FakeProvider:
    """What every provider adapter exposes besides its calls."""

    provider = "fake"
    request_path = True
    policy = RetryPolicy()


class FakeChunker:
    def __init__(self, chunks: list[str]) -> None:
        self.chunks = chunks

    async def chunk(self, path: str) -> list[str]:
        return list(self.chunks)


class FakeEmbedder(FakeProvider):
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(texts)
        return [[float(len(t)), 1.0] for t in texts]


class FakeStore:
    """Returns `results` for any search, and records the owner filter every search used."""

    def __init__(self, results: list[dict[str, Any]] | None = None) -> None:
        self.upserts: list[tuple[list[str], list[list[float]], list[dict[str, Any]]]] = []
        self.results = results or []
        self.searches: list[tuple[list[float], int]] = []
        self.filters: list[tuple[uuid.UUID, uuid.UUID | None]] = []
        self.deleted_for: list[uuid.UUID] = []

    async def upsert(self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]]) -> None:
        self.upserts.append((ids, vectors, payloads))

    async def search(
        self, vector: list[float], top_k: int, *, user_id: uuid.UUID, policy_id: uuid.UUID | None = None
    ) -> list[dict[str, Any]]:
        self.searches.append((vector, top_k))
        self.filters.append((user_id, policy_id))
        return self.results[:top_k]

    async def delete_for_user(self, user_id: uuid.UUID) -> None:
        self.deleted_for.append(user_id)


class OwnedMemoryStore:
    """Keeps points in memory and filters searches by owner, like the Qdrant store."""

    def __init__(self) -> None:
        self.points: dict[str, tuple[list[float], dict[str, Any]]] = {}
        self.filters: list[tuple[uuid.UUID, uuid.UUID | None]] = []

    async def upsert(self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]]) -> None:
        for i, v, p in zip(ids, vectors, payloads, strict=True):
            self.points[i] = (v, p)

    async def search(
        self, vector: list[float], top_k: int, *, user_id: uuid.UUID, policy_id: uuid.UUID | None = None
    ) -> list[dict[str, Any]]:
        self.filters.append((user_id, policy_id))

        def score(v: list[float]) -> float:
            return sum(a * b for a, b in zip(vector, v, strict=False))

        mine = [
            (score(v), p)
            for v, p in self.points.values()
            if p.get("user_id") == str(user_id) and (policy_id is None or p.get("policy_id") == str(policy_id))
        ]
        return [p for _, p in sorted(mine, key=lambda sp: -sp[0])[:top_k]]

    async def delete_for_user(self, user_id: uuid.UUID) -> None:
        self.points = {i: vp for i, vp in self.points.items() if vp[1].get("user_id") != str(user_id)}


class FakePolicies:
    """The policy store's unit of work in memory: rows exist only once the block exits cleanly."""

    def __init__(self, existing: int = 0, known_users: Sequence[uuid.UUID] = (USER_A, USER_B)) -> None:
        self.rows: list[tuple[uuid.UUID, NewUpload, str, str]] = []
        self.existing = existing
        self.known_users = set(known_users)
        self.rolled_back = 0

    def count(self, user_id: uuid.UUID) -> int:
        return self.existing + sum(1 for owner, *_ in self.rows if owner == user_id)

    @asynccontextmanager
    async def add_policy_with_document(
        self, user_id: uuid.UUID, *, storage_key: str, sha256: str, limit: int
    ) -> AsyncIterator[NewUpload]:
        if user_id not in self.known_users:
            raise Unauthenticated()
        if self.count(user_id) >= limit:
            raise PolicyLimitReached(f"You can keep up to {limit} policies at a time.")
        created = NewUpload(policy_id=uuid.uuid4(), document_id=uuid.uuid4())
        try:
            yield created
        except BaseException:
            self.rolled_back += 1
            raise
        self.rows.append((user_id, created, storage_key, sha256))


def files_in(path: Path) -> list[Path]:
    return sorted(path.iterdir()) if path.exists() else []


class FakeLLM(FakeProvider):
    def __init__(self, reply: str = "Fake answer") -> None:
        self.reply = reply
        self.calls: list[list[dict[str, str]]] = []

    async def complete(self, messages: list[dict[str, str]], max_tokens: int = 1024, temperature: float = 0.2) -> str:
        self.calls.append(messages)
        return self.reply

    async def stream(
        self, messages: list[dict[str, str]], max_tokens: int = 1024, temperature: float = 0.2
    ) -> AsyncIterator[str]:
        yield self.reply


class FakeSessionStore:
    """Sessions in memory. `calls` records the order of purge steps; `fail_on` makes one step fail."""

    def __init__(self) -> None:
        self.sessions: dict[str, AnonymousSession] = {}
        self.users: dict[uuid.UUID, datetime] = {}
        self.policies: dict[uuid.UUID, int] = {}
        self.keys: dict[uuid.UUID, list[str]] = {}
        self.calls: list[str] = []
        self.created_hashes: list[str] = []
        self.touched: list[tuple[uuid.UUID, datetime]] = []

    async def create(self, token_hash: str, expires_at: datetime) -> AnonymousSession:
        now = expires_at - timedelta(days=7)
        session = AnonymousSession(id=uuid.uuid4(), user_id=uuid.uuid4(), created_at=now, expires_at=expires_at)
        self.sessions[token_hash] = session
        self.users[session.user_id] = now
        self.created_hashes.append(token_hash)
        return session

    async def find_live(self, token_hash: str, now: datetime) -> AnonymousSession | None:
        found = self.sessions.get(token_hash)
        return found if found and found.expires_at > now and found.user_id in self.users else None

    async def touch(self, session_id: uuid.UUID, now: datetime) -> None:
        self.touched.append((session_id, now))

    async def policy_count(self, user_id: uuid.UUID) -> int:
        return self.policies.get(user_id, 0)

    async def user_exists(self, user_id: uuid.UUID) -> bool:
        return user_id in self.users

    async def session_ids(self, user_id: uuid.UUID) -> list[uuid.UUID]:
        self.calls.append("session_ids")
        return [s.id for s in self.sessions.values() if s.user_id == user_id]

    async def storage_keys(self, user_id: uuid.UUID) -> list[str]:
        self.calls.append("storage_keys")
        return list(self.keys.get(user_id, []))

    async def stale_users(self, created_before: datetime, now: datetime, limit: int) -> list[uuid.UUID]:
        expired = {s.user_id for s in self.sessions.values() if s.expires_at <= now}
        stale = [u for u, created in self.users.items() if created < created_before or u in expired]
        return sorted(stale, key=lambda u: self.users[u])[:limit]

    async def delete_user(self, user_id: uuid.UUID) -> None:
        self.calls.append("delete_user")
        self.users.pop(user_id, None)
        self.keys.pop(user_id, None)
        self.sessions = {h: s for h, s in self.sessions.items() if s.user_id != user_id}


class FakeUploads:
    def __init__(self, fail: bool = False) -> None:
        self.deleted: list[str] = []
        self.fail = fail

    async def save(self, chunks: AsyncIterator[bytes], max_bytes: int) -> Path:
        raise NotImplementedError

    def read_head(self, path: Path, size: int) -> bytes:
        raise NotImplementedError

    def delete(self, path: Path) -> None:
        raise NotImplementedError

    def delete_key(self, storage_key: str) -> None:
        if self.fail:
            raise OSError("disk unavailable")
        self.deleted.append(storage_key)


class FakeVectors(FakeStore):
    def __init__(self, fail: bool = False) -> None:
        super().__init__()
        self.fail = fail

    async def delete_for_user(self, user_id: uuid.UUID) -> None:
        if self.fail:
            raise UpstreamUnavailable("vector store down")
        await super().delete_for_user(user_id)


class FakeCache:
    def __init__(self) -> None:
        self.forgotten: list[uuid.UUID] = []

    async def forget(self, session_ids: Sequence[uuid.UUID]) -> None:
        self.forgotten.extend(session_ids)
