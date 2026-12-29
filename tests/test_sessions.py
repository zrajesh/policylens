"""SessionService against in-memory fakes: tokens, authentication, starting, purging and sweeping."""

import hashlib
import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from policylens.adapters.ratelimit import InMemoryRateLimiter
from policylens.domain.errors import RateLimited, Unauthenticated, UpstreamUnavailable
from policylens.services.limits import Limits, UsageLimits
from policylens.services.sessions import RETENTION_DAYS, SESSION_TTL, SessionService, SweepResult, hash_token, new_token
from tests.fakes import FakeCache, FakeSessionStore, FakeStorage, FakeVectors

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def service(
    store: FakeSessionStore | None = None,
    *,
    uploads: FakeStorage | None = None,
    vectors: FakeVectors | None = None,
    cache: FakeCache | None = None,
    clock: Clock | None = None,
    sessions_per_ip: int = 100,
) -> SessionService:
    limits = UsageLimits(
        InMemoryRateLimiter(),
        Limits(
            window_s=3600,
            uploads_per_session=10,
            uploads_per_ip=10,
            questions_per_session=10,
            questions_per_ip=10,
            sessions_per_ip=sessions_per_ip,
        ),
    )
    return SessionService(
        store or FakeSessionStore(),
        uploads or FakeStorage(),
        vectors or FakeVectors(),
        cache or FakeCache(),
        limits,
        policy_limit=3,
        clock=clock or Clock(),
    )


def test_tokens_are_256_random_bits_and_stored_as_sha256() -> None:
    tokens = {new_token() for _ in range(200)}
    assert len(tokens) == 200
    for token in tokens:
        assert re.fullmatch(r"[A-Za-z0-9_-]{43}", token)
    token = next(iter(tokens))
    assert hash_token(token) == hashlib.sha256(token.encode()).hexdigest()
    assert re.fullmatch(r"[0-9a-f]{64}", hash_token(token))


async def test_start_without_a_cookie_creates_a_session_valid_for_7_days() -> None:
    store = FakeSessionStore()
    started = await service(store).start(None, "198.18.0.1")
    assert started.token is not None
    assert started.session.expires_at == NOW + timedelta(days=7)
    assert store.created_hashes == [hash_token(started.token)]
    assert started.token not in str(store.sessions)


async def test_start_with_a_live_cookie_keeps_the_session_and_returns_no_token() -> None:
    store = FakeSessionStore()
    sessions = service(store)
    first = await sessions.start(None, "198.18.0.1")
    again = await sessions.start(first.token, "198.18.0.1")
    assert again.token is None
    assert again.session == first.session
    assert len(store.created_hashes) == 1
    # Use is recorded but never extends the 7 days.
    assert store.touched == [(first.session.id, NOW)]
    assert again.session.expires_at == NOW + SESSION_TTL


@pytest.mark.parametrize("cookie", ["", "not-a-session", "x" * 43, "y" * 500])
async def test_start_with_an_invalid_cookie_creates_a_new_session(cookie: str) -> None:
    store = FakeSessionStore()
    started = await service(store).start(cookie, None)
    assert started.token and started.token != cookie
    assert len(store.created_hashes) == 1


async def test_start_with_an_expired_cookie_creates_a_new_session() -> None:
    clock = Clock()
    store = FakeSessionStore()
    sessions = service(store, clock=clock)
    old = await sessions.start(None, None)
    clock.now = NOW + SESSION_TTL
    fresh = await sessions.start(old.token, None)
    assert fresh.token and fresh.session.id != old.session.id


async def test_starting_sessions_is_rate_limited_per_ip() -> None:
    sessions = service(sessions_per_ip=2)
    for _ in range(2):
        await sessions.start(None, "198.18.0.9")
    with pytest.raises(RateLimited) as caught:
        await sessions.start(None, "198.18.0.9")
    assert 0 < caught.value.retry_after_s <= 3600
    await sessions.start(None, "198.18.0.10")
    # A returning visitor is never limited: no new session is created.
    existing = await sessions.start(None, "198.18.0.11")
    for _ in range(5):
        await sessions.start(existing.token, "198.18.0.9")


@pytest.mark.parametrize("token", [None, "", "unknown-token", "z" * 129])
async def test_authenticate_refuses_missing_unknown_and_oversized_tokens(token: str | None) -> None:
    with pytest.raises(Unauthenticated):
        await service().authenticate(token)


async def test_authenticate_accepts_a_live_session_until_it_expires() -> None:
    clock = Clock()
    sessions = service(clock=clock)
    started = await sessions.start(None, None)
    clock.now = NOW + SESSION_TTL - timedelta(seconds=1)
    assert (await sessions.authenticate(started.token)).id == started.session.id
    clock.now = NOW + SESSION_TTL
    with pytest.raises(Unauthenticated):
        await sessions.authenticate(started.token)


async def test_summary_reports_retention_count_and_limit() -> None:
    store = FakeSessionStore()
    sessions = service(store)
    started = await sessions.start(None, None)
    store.policies[started.session.user_id] = 2
    summary = await sessions.summary(started.session)
    assert (summary.retention_days, summary.policy_count, summary.policy_limit) == (RETENTION_DAYS, 2, 3)
    assert summary.expires_at == started.session.expires_at


async def test_purge_removes_files_vectors_counters_then_rows() -> None:
    store, uploads, vectors, cache = FakeSessionStore(), FakeStorage(), FakeVectors(), FakeCache()
    sessions = service(store, uploads=uploads, vectors=vectors, cache=cache)
    started = await sessions.start(None, None)
    user_id = started.session.user_id
    store.keys[user_id] = ["a" * 32 + ".pdf", "b" * 32 + ".pdf"]

    await sessions.purge(user_id)

    assert uploads.deleted == ["a" * 32 + ".pdf", "b" * 32 + ".pdf"]
    assert vectors.deleted_for == [user_id]
    assert cache.forgotten == [started.session.id]
    assert store.calls == ["storage_keys", "session_ids", "delete_user"]
    assert not await sessions.is_live_owner(user_id)
    with pytest.raises(Unauthenticated):
        await sessions.authenticate(started.token)


async def test_purge_is_idempotent() -> None:
    store = FakeSessionStore()
    sessions = service(store)
    started = await sessions.start(None, None)
    await sessions.purge(started.session.user_id)
    await sessions.purge(started.session.user_id)
    await sessions.purge(uuid.uuid4())


@pytest.mark.parametrize("broken", ["files", "vectors"])
async def test_a_failed_purge_keeps_the_rows_so_it_is_retried(broken: str) -> None:
    store = FakeSessionStore()
    uploads = FakeStorage(fail=broken == "files")
    vectors = FakeVectors(fail=broken == "vectors")
    sessions = service(store, uploads=uploads, vectors=vectors)
    started = await sessions.start(None, None)
    store.keys[started.session.user_id] = ["c" * 32 + ".pdf"]
    with pytest.raises((OSError, UpstreamUnavailable)):
        await sessions.purge(started.session.user_id)
    assert await sessions.is_live_owner(started.session.user_id)
    uploads.fail = vectors.fail = False
    await sessions.purge(started.session.user_id)
    assert not await sessions.is_live_owner(started.session.user_id)


async def test_end_purges_the_sessions_own_user_only() -> None:
    store = FakeSessionStore()
    sessions = service(store)
    mine, theirs = await sessions.start(None, None), await sessions.start(None, None)
    await sessions.end(mine.session)
    assert not await sessions.is_live_owner(mine.session.user_id)
    assert await sessions.is_live_owner(theirs.session.user_id)


async def test_sweep_purges_sessions_older_than_7_days_and_keeps_younger_ones() -> None:
    clock = Clock()
    store = FakeSessionStore()
    sessions = service(store, clock=clock)
    ages = {"8d": timedelta(days=8), "7d+1s": SESSION_TTL + timedelta(seconds=1), "6d": timedelta(days=6)}
    started = {}
    for name, age in ages.items():
        clock.now = NOW - age
        started[name] = await sessions.start(None, None)
    clock.now = NOW

    result = await sessions.sweep()

    assert (result.purged, result.failed) == (2, 0)
    assert not await sessions.is_live_owner(started["8d"].session.user_id)
    assert not await sessions.is_live_owner(started["7d+1s"].session.user_id)
    assert await sessions.is_live_owner(started["6d"].session.user_id)


async def test_sweep_uses_the_time_it_is_given() -> None:
    store = FakeSessionStore()
    sessions = service(store)
    started = await sessions.start(None, None)
    assert (await sessions.sweep(NOW + timedelta(days=6))).purged == 0
    assert (await sessions.sweep(NOW + timedelta(days=7, seconds=1))).purged == 1
    assert not await sessions.is_live_owner(started.session.user_id)


async def test_sweep_goes_on_past_a_failure_and_reports_it() -> None:
    class FlakyUploads(FakeStorage):
        async def delete(self, key: str) -> None:
            if key.startswith("f"):
                raise UpstreamUnavailable("storage unavailable")
            await super().delete(key)

    clock = Clock(NOW - timedelta(days=10))
    store = FakeSessionStore()
    sessions = service(store, uploads=FlakyUploads(), clock=clock)
    broken = await sessions.start(None, None)
    fine = await sessions.start(None, None)
    store.keys[broken.session.user_id] = ["f" * 32 + ".pdf"]
    clock.now = NOW
    result = await sessions.sweep()
    assert (result.purged, result.failed) == (1, 1)
    assert await sessions.is_live_owner(broken.session.user_id)
    assert not await sessions.is_live_owner(fine.session.user_id)


async def test_sweep_works_through_more_than_one_batch() -> None:
    clock = Clock(NOW - timedelta(days=9))
    store = FakeSessionStore()
    sessions = service(store, clock=clock, sessions_per_ip=1000)
    for _ in range(250):
        await sessions.start(None, None)
    clock.now = NOW
    assert (await sessions.sweep()).purged == 250
    assert store.users == {}


async def test_sweep_reads_stale_users_in_bounded_batches() -> None:
    clock = Clock(NOW - timedelta(days=9))
    store = FakeSessionStore()
    asked: list[int] = []
    read = store.stale_users

    async def spy(created_before: datetime, now: datetime, limit: int) -> list[uuid.UUID]:
        asked.append(limit)
        return await read(created_before, now, limit)

    store.stale_users = spy  # type: ignore[method-assign]
    sessions = service(store, clock=clock, sessions_per_ip=1000)
    for _ in range(150):
        await sessions.start(None, None)
    clock.now = NOW
    assert (await sessions.sweep()).purged == 150
    assert asked and set(asked) == {100}


async def test_sweep_counts_every_failure_and_logs_only_the_user_and_error_type(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class BrokenUploads(FakeStorage):
        async def delete(self, key: str) -> None:
            raise UpstreamUnavailable("storage said: secret-bucket-detail")

    clock = Clock(NOW - timedelta(days=10))
    store = FakeSessionStore()
    sessions = service(store, uploads=BrokenUploads(), clock=clock)
    users = [await sessions.start(None, None) for _ in range(3)]
    for started in users:
        store.keys[started.session.user_id] = ["k" * 32 + ".pdf"]
    clock.now = NOW
    caplog.set_level("WARNING")
    assert await sessions.sweep() == SweepResult(purged=0, failed=3)
    failures = [r for r in caplog.records if r.getMessage() == "session purge failed"]
    assert {r.user_id for r in failures} == {str(u.session.user_id) for u in users}  # type: ignore[attr-defined]
    assert {r.error_type for r in failures} == {"UpstreamUnavailable"}  # type: ignore[attr-defined]
    assert "secret-bucket-detail" not in caplog.text
