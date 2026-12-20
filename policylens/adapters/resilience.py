"""Timeouts and retries for every outbound provider call.

Each attempt is cut off at `timeout_s`. Transient failures (timeouts, connection errors, 408, 429 and
5xx) are retried `retries` times with exponential backoff and full jitter; anything else fails at once.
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

_TRANSIENT_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})


class TransientError(Exception):
    """Raised inside an attempt to ask for a retry (for example, a 503 or a job that is not ready)."""


class PermanentError(Exception):
    """Raised inside an attempt for a failure that retrying cannot fix (for example, a 400)."""


def check_status(response: httpx.Response) -> httpx.Response:
    """Classify an HTTP response: transient statuses retry, other errors fail at once."""
    if response.status_code in _TRANSIENT_STATUS:
        raise TransientError(f"HTTP {response.status_code}")
    if response.status_code >= 400:
        raise PermanentError(f"HTTP {response.status_code}")
    return response


@dataclass
class Retry:
    policy: RetryPolicy = field(default_factory=RetryPolicy)
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    # Jitter only spreads retries out; it is not a security control.
    rng: random.Random = field(default_factory=random.Random)

    def with_policy(self, policy: RetryPolicy) -> "Retry":
        return Retry(policy, self.sleep, self.rng)

    async def call(self, operation: str, attempt: Callable[[], Awaitable[T]]) -> T:
        """Run `attempt` under the policy. `operation` names the call in logs and errors (no payloads)."""
        last = "unknown error"
        for n in range(self.policy.retries + 1):
            try:
                async with asyncio.timeout(self.policy.timeout_s):
                    return await attempt()
            except PermanentError as exc:
                log.warning("provider call failed", extra={"operation": operation, "reason": str(exc)})
                raise UpstreamUnavailable(f"{operation} failed") from exc
            except (TimeoutError, httpx.TimeoutException):
                last = "timed out"
            except (TransientError, httpx.TransportError) as exc:
                last = str(exc) or type(exc).__name__
            if n < self.policy.retries:
                await self.sleep(self.rng.uniform(0, self.policy.ceiling(n)))
        log.warning(
            "provider call gave up",
            extra={"operation": operation, "reason": last, "attempts": self.policy.retries + 1},
        )
        raise UpstreamUnavailable(f"{operation} is unavailable ({last})")
