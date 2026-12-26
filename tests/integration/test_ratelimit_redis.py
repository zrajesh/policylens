"""The Redis rate limiter on a real Redis: fixed windows, Retry-After, cleanup, and failing open."""

import asyncio
import logging
import os
import time
import uuid
from collections.abc import AsyncIterator

import pytest
import redis.asyncio as redis

from policylens.adapters.ratelimit import PREFIX, RedisRateLimiter

pytestmark = pytest.mark.integration

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")


@pytest.fixture()
async def limiter() -> AsyncIterator[RedisRateLimiter]:
    limiter = RedisRateLimiter(REDIS_URL, 0.5)
    yield limiter
    await limiter.close()


async def keys(pattern: str) -> list[bytes]:
    client = redis.from_url(REDIS_URL)
    try:
        return [k async for k in client.scan_iter(match=pattern)]
    finally:
        await client.aclose()


async def test_counts_within_a_window_and_reports_the_time_left(limiter: RedisRateLimiter) -> None:
    key = f"test:{uuid.uuid4()}"
    assert (await limiter.hit(key, 2, 60)).allowed
    assert (await limiter.hit(key, 2, 60)).allowed
    denied = await limiter.hit(key, 2, 60)
    assert not denied.allowed
    assert 0 < denied.retry_after_s <= 60
    [stored] = await keys(f"{PREFIX}:{key}")
    client = redis.from_url(REDIS_URL)
    try:
        assert 0 < await client.ttl(stored) <= 60
    finally:
        await client.aclose()


async def test_a_new_window_starts_after_the_old_one_expires(limiter: RedisRateLimiter) -> None:
    key = f"test:{uuid.uuid4()}"
    assert (await limiter.hit(key, 1, 1)).allowed
    assert not (await limiter.hit(key, 1, 1)).allowed
    await asyncio.sleep(1.2)
    assert (await limiter.hit(key, 1, 1)).allowed


async def test_forget_deletes_only_the_given_sessions_counters(limiter: RedisRateLimiter) -> None:
    mine, theirs = uuid.uuid4(), uuid.uuid4()
    for sid in (mine, theirs):
        await limiter.hit(f"s:{sid}:uploads", 5, 60)
        await limiter.hit(f"s:{sid}:questions", 5, 60)
    await limiter.forget([mine])
    assert await keys(f"*{mine}*") == []
    assert len(await keys(f"*{theirs}*")) == 2
    await limiter.forget([theirs])


async def test_an_unreachable_redis_fails_open_quickly(caplog: pytest.LogCaptureFixture) -> None:
    down = RedisRateLimiter("redis://127.0.0.1:1/0", 0.3)
    caplog.set_level(logging.WARNING, logger="policylens.ratelimit")
    started = time.monotonic()
    decision = await down.hit("s:x:uploads", 1, 60)
    await down.forget([uuid.uuid4()])
    assert decision.allowed
    assert time.monotonic() - started < 2
    assert any("allowing the request" in r.getMessage() for r in caplog.records)
    await down.close()
