"""Fixed-window rate limit counters: Redis in the app, in memory for unit tests.

Redis is never allowed to take the app down: every call is bounded by a short timeout, and when Redis
is slow or unreachable the limiter lets the request through and logs a warning (fail open). The
per-session policy cap is enforced by the database and holds regardless.
"""

import asyncio
import logging
import math
import time
import uuid
from collections.abc import Callable, Sequence

import redis.asyncio as redis
from redis.exceptions import RedisError

from policylens.domain.models import RateDecision

log = logging.getLogger("policylens.ratelimit")

PREFIX = "pl:rl"


def session_pattern(session_id: uuid.UUID) -> str:
    return f"{PREFIX}:s:{session_id}:*"


class RedisRateLimiter:
    def __init__(self, url: str, timeout_s: float = 0.5) -> None:
        self._timeout_s = timeout_s
        self._redis = redis.from_url(url, socket_timeout=timeout_s, socket_connect_timeout=timeout_s)

    async def hit(self, key: str, limit: int, window_s: int) -> RateDecision:
        name = f"{PREFIX}:{key}"
        try:
            async with asyncio.timeout(self._timeout_s):
                # SET NX EX starts a window only when none is open; INCR keeps its expiry. One MULTI, and
                # no Redis 7-only flags, so any Redis-compatible store works.
                async with self._redis.pipeline(transaction=True) as pipe:
                    pipe.set(name, 0, ex=window_s, nx=True)
                    pipe.incr(name)
                    pipe.ttl(name)
                    _, count, ttl = await pipe.execute()
        except (RedisError, OSError, TimeoutError) as exc:
            log.warning("rate limiter unavailable; allowing the request", extra={"error_type": type(exc).__name__})
            return RateDecision(allowed=True)
        if int(count) <= limit:
            return RateDecision(allowed=True)
        ttl = int(ttl)
        return RateDecision(allowed=False, retry_after_s=ttl if 0 < ttl <= window_s else window_s)

    async def forget(self, session_ids: Sequence[uuid.UUID]) -> None:
        try:
            async with asyncio.timeout(max(self._timeout_s, 2.0)):
                for session_id in session_ids:
                    keys = [key async for key in self._redis.scan_iter(match=session_pattern(session_id))]
                    if keys:
                        await self._redis.delete(*keys)
        except (RedisError, OSError, TimeoutError) as exc:
            # Counters hold no personal data and expire with their window, so deletion goes on without them.
            log.warning("could not clear session counters", extra={"error_type": type(exc).__name__})

    async def close(self) -> None:
        await self._redis.aclose()


class InMemoryRateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._windows: dict[str, tuple[float, int]] = {}

    async def hit(self, key: str, limit: int, window_s: int) -> RateDecision:
        now = self._clock()
        name = f"{PREFIX}:{key}"
        started, count = self._windows.get(name, (now, 0))
        if now - started >= window_s:
            started, count = now, 0
        count += 1
        self._windows[name] = (started, count)
        if count <= limit:
            return RateDecision(allowed=True)
        return RateDecision(allowed=False, retry_after_s=max(1, math.ceil(started + window_s - now)))

    async def forget(self, session_ids: Sequence[uuid.UUID]) -> None:
        prefixes = tuple(session_pattern(s).removesuffix("*") for s in session_ids)
        for name in [n for n in self._windows if n.startswith(prefixes)]:
            del self._windows[name]

    def keys(self) -> list[str]:
        return list(self._windows)
