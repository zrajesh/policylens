"""Per-session and per-IP limits on starting sessions, uploading and asking (feature 1.0).

Counter keys hold a session id or the sha256 of an IP address, never a raw address or a token.
"""

import hashlib
import math
import uuid
from dataclasses import dataclass

from policylens.domain.errors import RateLimited
from policylens.domain.ports import RateLimiter


@dataclass(frozen=True)
class Limits:
    window_s: int
    uploads_per_session: int
    uploads_per_ip: int
    questions_per_session: int
    questions_per_ip: int
    sessions_per_ip: int


def ip_key(ip: str | None) -> str:
    return "ip:" + hashlib.sha256((ip or "unknown").encode()).hexdigest()


def session_key(session_id: uuid.UUID) -> str:
    return f"s:{session_id}"


def wait_message(reason: str, seconds: int) -> str:
    minutes = max(1, math.ceil(seconds / 60))
    unit = "minute" if minutes == 1 else "minutes"
    return f"{reason} Try again in {minutes} {unit}."


class UsageLimits:
    def __init__(self, limiter: RateLimiter, limits: Limits) -> None:
        self._limiter = limiter
        self._limits = limits

    async def _check(self, reason: str, bucket: str, counters: list[tuple[str, int]]) -> None:
        """Count against each window in turn, stopping at the first that refuses: a refusal never charges
        the windows after it, and Retry-After is the time left in the window that refused."""
        for subject, limit in counters:
            decision = await self._limiter.hit(f"{subject}:{bucket}", limit, self._limits.window_s)
            if not decision.allowed:
                seconds = max(1, decision.retry_after_s)
                raise RateLimited(wait_message(reason, seconds), retry_after_s=seconds)

    async def check_session_start(self, ip: str | None) -> None:
        await self._check(
            "Too many new sessions from this network.", "sessions", [(ip_key(ip), self._limits.sessions_per_ip)]
        )

    async def check_upload(self, session_id: uuid.UUID, ip: str | None) -> None:
        await self._check(
            "You've uploaded a lot in a short time.",
            "uploads",
            [(ip_key(ip), self._limits.uploads_per_ip), (session_key(session_id), self._limits.uploads_per_session)],
        )

    async def check_question(self, session_id: uuid.UUID, ip: str | None) -> None:
        await self._check(
            "You've asked a lot of questions in a short time.",
            "questions",
            [
                (ip_key(ip), self._limits.questions_per_ip),
                (session_key(session_id), self._limits.questions_per_session),
            ],
        )
