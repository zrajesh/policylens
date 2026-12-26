"""Anonymous sessions (feature 1.0): start, authenticate, describe, and purge everything they own.

A session token is 256 random bits handed to the browser once, in an httpOnly cookie; only its sha256
is stored. A session lasts 7 days from creation; then the sweep deletes its files, vectors, cached
counters and rows. "Delete my data" runs the same purge at once.
"""

import hashlib
import logging
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel

from policylens.domain.errors import Unauthenticated
from policylens.domain.models import AnonymousSession, SessionSummary
from policylens.domain.ports import ObjectStorage, SessionCache, SessionStore, VectorStore
from policylens.services.limits import UsageLimits
from policylens.services.uploads import user_prefixes

log = logging.getLogger("policylens.sessions")

RETENTION_DAYS = 7
SESSION_TTL = timedelta(days=RETENTION_DAYS)
# token_urlsafe(32) is 43 characters; anything far longer is not one of ours and isn't hashed.
_MAX_TOKEN_LENGTH = 128
_SWEEP_BATCH = 100


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class StartedSession:
    session: AnonymousSession
    # Set only when a new session was created: the one time the token leaves the server.
    token: str | None


class SweepResult(BaseModel):
    purged: int
    failed: int


class SessionService:
    def __init__(
        self,
        store: SessionStore,
        storage: ObjectStorage,
        vectors: VectorStore,
        cache: SessionCache,
        limits: UsageLimits,
        policy_limit: int,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._store = store
        self._storage = storage
        self._vectors = vectors
        self._cache = cache
        self._limits = limits
        self._policy_limit = policy_limit
        self._clock = clock

    async def authenticate(self, token: str | None) -> AnonymousSession:
        """The live session for this token. Raises Unauthenticated for a missing, unknown or expired one."""
        if not token or len(token) > _MAX_TOKEN_LENGTH:
            raise Unauthenticated()
        found = await self._store.find_live(hash_token(token), self._clock())
        if found is None:
            raise Unauthenticated()
        return found

    async def start(self, token: str | None, ip: str | None) -> StartedSession:
        """Keep a live session, or create one (rate limited per IP)."""
        if token:
            try:
                session = await self.authenticate(token)
            except Unauthenticated:
                pass
            else:
                await self._store.touch(session.id, self._clock())
                return StartedSession(session=session, token=None)
        await self._limits.check_session_start(ip)
        token = new_token()
        session = await self._store.create(hash_token(token), self._clock() + SESSION_TTL)
        log.info("session started", extra={"session_id": str(session.id)})
        return StartedSession(session=session, token=token)

    async def summary(self, session: AnonymousSession) -> SessionSummary:
        return SessionSummary(
            expires_at=session.expires_at,
            retention_days=RETENTION_DAYS,
            policy_count=await self._store.policy_count(session.user_id),
            policy_limit=self._policy_limit,
        )

    async def is_live_owner(self, user_id: uuid.UUID) -> bool:
        """False once the user's data has been purged; ingestion checks this before keeping chunks."""
        return await self._store.user_exists(user_id)

    async def purge(self, user_id: uuid.UUID) -> None:
        """Delete everything the user owns: stored files, vectors, cached counters, then the rows.

        Idempotent. The rows go last, so if a step fails the user is still found and purged on retry."""
        for key in await self._store.storage_keys(user_id):
            await self._storage.delete(key)
        # And anything under the user's prefixes no row points at (an upload object left behind).
        for prefix in user_prefixes(user_id):
            await self._storage.delete_prefix(prefix)
        await self._vectors.delete_for_user(user_id)
        await self._cache.forget(await self._store.session_ids(user_id))
        await self._store.delete_user(user_id)
        log.info("session data purged", extra={"user_id": str(user_id)})

    async def end(self, session: AnonymousSession) -> None:
        """ "Delete my data": purge the session's data now."""
        await self.purge(session.user_id)

    async def sweep(self, now: datetime | None = None) -> SweepResult:
        """Purge every anonymous user older than the retention period, or whose session has expired."""
        now = now or self._clock()
        cutoff = now - SESSION_TTL
        tried: set[uuid.UUID] = set()
        purged = failed = 0
        while batch := [u for u in await self._store.stale_users(cutoff, now, _SWEEP_BATCH) if u not in tried]:
            for user_id in batch:
                tried.add(user_id)
                try:
                    await self.purge(user_id)
                    purged += 1
                except Exception as exc:  # one failure must not stop the sweep; the next run retries it
                    failed += 1
                    log.warning(
                        "session purge failed", extra={"user_id": str(user_id), "error_type": type(exc).__name__}
                    )
        log.info("session sweep finished", extra={"purged": purged, "failed": failed})
        return SweepResult(purged=purged, failed=failed)
