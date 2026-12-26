"""Timeouts and retries for every outbound provider call.

Each attempt is cut off at `timeout_s`, and the whole call (attempts and waits) at `deadline_s` when
set. Transient failures (timeouts, connection errors, 408, 425, 429 and 5xx) are retried `retries`
times with exponential backoff and full jitter, honouring Retry-After; anything else fails at once.
Every failure reaches the caller as UpstreamUnavailable, never as a provider-specific exception.
"""

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TypeVar

import httpx

from policylens.domain.errors import UpstreamUnavailable
from policylens.domain.policy import REQUEST_PATH_MAX_TIMEOUT_S, RetryPolicy

__all__ = ["REQUEST_PATH_MAX_TIMEOUT_S", "PermanentError", "Retry", "RetryPolicy", "TransientError", "check_status"]

T = TypeVar("T")
log = logging.getLogger("policylens.providers")

_TRANSIENT_STATUS = frozenset({408, 425, 429})


class TransientError(Exception):
    """Raised inside an attempt to ask for a retry (for example, a 503 or a job that is not ready)."""

    def __init__(self, message: str, retry_after_s: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s


class PermanentError(Exception):
    """Raised inside an attempt for a failure that retrying cannot fix (for example, a 400)."""


def check_status(response: httpx.Response) -> httpx.Response:
    """Classify an HTTP response: transient statuses retry, other errors fail at once."""
    if response.status_code in _TRANSIENT_STATUS or response.status_code >= 500:
        raise TransientError(f"HTTP {response.status_code}", _retry_after(response))
    if response.status_code >= 400:
        raise PermanentError(f"HTTP {response.status_code}")
    return response


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after", "")
    try:
        seconds = float(value)
    except ValueError:
        return None  # an HTTP date or garbage: fall back to our own backoff
    return seconds if seconds >= 0 else None


@dataclass
class Retry:
    policy: RetryPolicy = field(default_factory=RetryPolicy)
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    # Jitter only spreads retries out; it is not a security control.
    rng: random.Random = field(default_factory=random.Random)

    def with_policy(self, policy: RetryPolicy) -> "Retry":
        return Retry(policy, self.sleep, self.rng)

    def deadline(self) -> float | None:
        """When a budget starting now ends (event-loop time). Several calls that make up one operation
        pass it to `call` as `deadline_at`, so together they stay within one policy deadline."""
        if self.policy.deadline_s is None:
            return None
        return asyncio.get_running_loop().time() + self.policy.deadline_s

    async def call(self, operation: str, attempt: Callable[[], Awaitable[T]], *, deadline_at: float | None = None) -> T:
        """Run `attempt` under the policy. `operation` names the call in logs and errors (no payloads).
        `deadline_at` (from `deadline()`) caps this call at a budget shared with other calls."""
        loop = asyncio.get_running_loop()
        own = self.deadline()
        deadline = min((d for d in (own, deadline_at) if d is not None), default=None)
        last = "unknown error"
        for n in range(self.policy.retries + 1):
            budget = self.policy.timeout_s if deadline is None else min(self.policy.timeout_s, deadline - loop.time())
            if budget <= 0:
                last = "ran out of time"
                break
            retry_after: float | None = None
            try:
                async with asyncio.timeout(budget):
                    return await attempt()
            except (PermanentError, httpx.DecodingError) as exc:
                log.warning("provider call failed", extra={"operation": operation, "reason": str(exc)})
                raise UpstreamUnavailable(f"{operation} failed") from exc
            except (TimeoutError, httpx.TimeoutException):
                last = "timed out"
            except TransientError as exc:
                last, retry_after = str(exc), exc.retry_after_s
            except httpx.TransportError as exc:
                last = str(exc) or type(exc).__name__
            if n == self.policy.retries:
                break
            delay = self.rng.uniform(0, self.policy.ceiling(n))
            if retry_after is not None:
                delay = max(delay, min(retry_after, self.policy.max_delay_s))
            if deadline is not None and loop.time() + delay >= deadline:
                last = f"{last}; no time left to retry"
                break
            await self.sleep(delay)
        log.warning("provider call gave up", extra={"operation": operation, "reason": last})
        raise UpstreamUnavailable(f"{operation} is unavailable ({last})")
