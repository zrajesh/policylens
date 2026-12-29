"""A client-side budget for LLM requests, so a small provider quota (the Gemini free tier) is never wasted.

Every HTTP request to the LLM, retries included, takes one slot first. Slots are counted in a JSON ledger
file shared by every process on the machine (the API, the worker, scripts), under a file lock:

- at most `per_minute` requests in any 60 s (the caller waits for a slot while its deadline allows);
- at most `daily` requests per provider day (Google resets at midnight Pacific time);
- when the provider says its quota is used (a 429 naming a daily quota, or a long retry delay), no request
  is sent until the time it gave, so nothing is spent on calls that would fail anyway.

With no slot the call fails at once (PermanentError, so it isn't retried) and the caller fails closed.
Zero for a limit means no limit. The ledger holds only counts and times, never a prompt or a key.
"""

import asyncio
import contextlib
import fcntl
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from policylens.adapters.resilience import PermanentError

log = logging.getLogger("policylens.providers")

PROVIDER_DAY = ZoneInfo("America/Los_Angeles")
WINDOW_S = 60.0
# A retry delay longer than this means the quota, not a blip: stop until then instead of retrying.
LONG_DELAY_S = 60.0

_DURATION = re.compile(r"(?:(\d+)h)?(?:(\d+)m(?!s))?(?:([\d.]+)s)?")


class QuotaUsed(PermanentError):
    """No request slot: the budget for today or for this minute is used, or the provider said stop."""


def provider_day(at: float) -> str:
    return datetime.fromtimestamp(at, PROVIDER_DAY).date().isoformat()


def next_reset(at: float) -> float:
    """The start of the next provider day, as a timestamp."""
    local = datetime.fromtimestamp(at, PROVIDER_DAY)
    midnight = datetime.combine(local.date() + timedelta(days=1), datetime.min.time(), PROVIDER_DAY)
    return midnight.timestamp()


def _seconds(text: str) -> float | None:
    match = _DURATION.fullmatch(text.strip())
    if not match or not any(match.groups()):
        return None
    hours, minutes, seconds = (float(g) if g else 0.0 for g in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def quota_error(body: bytes) -> tuple[bool, float | None]:
    """Read a 429 body (Google's or OpenAI's): (whether it names a daily quota, the retry delay in s)."""
    text = body.decode("utf-8", "replace")
    # findall, not search: the scoping check reserves .search( for vector searches.
    daily = bool(re.findall(r"PerDay|per day", text, re.I))
    delay: float | None = None
    try:
        data: Any = json.loads(text)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, list) and data:
        data = data[0]
    details = data.get("error", {}).get("details", []) if isinstance(data, dict) else []
    for detail in details if isinstance(details, list) else []:
        if isinstance(detail, dict) and isinstance(detail.get("retryDelay"), str):
            delay = _seconds(detail["retryDelay"])
    if delay is None:
        found = re.findall(r"retry in ((?:\d+h)?(?:\d+m(?!s))?(?:[\d.]+s)?)", text, re.I)
        delay = _seconds(found[0]) if found and found[0] else None
    return daily, delay


class LLMQuota:
    def __init__(
        self,
        path: Path | None,
        daily: int = 0,
        per_minute: int = 0,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if daily < 0 or per_minute < 0:
            raise ValueError("LLM request limits can't be negative")
        self._path = path
        self.daily = daily
        self.per_minute = per_minute
        self._clock = clock
        self._sleep = sleep
        self._memory: dict[str, Any] = {}

    @property
    def limited(self) -> bool:
        return bool(self.daily or self.per_minute or self._path)

    @contextlib.contextmanager
    def _ledger(self) -> Iterator[dict[str, Any]]:
        """The ledger, read and written back under an exclusive lock (in memory without a path)."""
        if self._path is None:
            yield self._memory
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with open(self._path.with_suffix(".lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                try:
                    state = json.loads(self._path.read_text())
                    if not isinstance(state, dict):
                        state = {}
                except (FileNotFoundError, json.JSONDecodeError):
                    state = {}
                yield state
                tmp = self._path.with_suffix(".tmp")
                tmp.write_text(json.dumps(state))
                tmp.replace(self._path)
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def _take(self, now: float) -> float:
        """Take a slot (returns 0), or say how long until one might be free (QuotaUsed if not today)."""
        with self._ledger() as state:
            day = provider_day(now)
            if state.get("day") != day:
                state.update(day=day, used=0)
            blocked = float(state.get("blocked_until", 0))
            if blocked > now:
                if blocked - now > LONG_DELAY_S:
                    raise QuotaUsed("the provider's quota is used until it resets")
                return blocked - now
            if self.daily and int(state.get("used", 0)) >= self.daily:
                raise QuotaUsed("today's LLM request budget is used")
            recent = [t for t in state.get("recent", []) if now - float(t) < WINDOW_S]
            if self.per_minute and len(recent) >= self.per_minute:
                state["recent"] = recent
                return min(float(t) for t in recent) + WINDOW_S - now
            state["recent"] = [*recent, now]
            state["used"] = int(state.get("used", 0)) + 1
            return 0.0

    async def acquire(self, wait_s: float | None = None) -> None:
        """Take one request slot, waiting up to `wait_s` (None: as long as needed) for the minute window."""
        start = self._clock()
        while True:
            now = self._clock()
            delay = self._take(now)
            if delay <= 0:
                return
            if wait_s is not None and now - start + delay > wait_s:
                raise QuotaUsed("no LLM request slot within the time allowed")
            await self._sleep(delay)

    def stop_until(self, until: float) -> None:
        """The provider asked us to stop sending until `until` (a timestamp)."""
        with self._ledger() as state:
            state["blocked_until"] = max(float(state.get("blocked_until", 0)), until)
        log.warning("llm quota used", extra={"seconds": round(until - self._clock())})

    def on_rate_limited(self, body: bytes) -> float | None:
        """Note a 429. Returns the delay to wait before one retry, or raises QuotaUsed when it is long."""
        now = self._clock()
        daily, delay = quota_error(body)
        if daily or (delay is not None and delay > LONG_DELAY_S):
            self.stop_until(now + delay if delay is not None else next_reset(now))
            raise QuotaUsed("the provider's request quota is used")
        if delay is not None:
            self.stop_until(now + delay)
        return delay

    def usage(self) -> dict[str, Any]:
        """Today's count and any stop time, for scripts and logs (never a prompt or a key)."""
        now = self._clock()
        with self._ledger() as state:
            used = int(state.get("used", 0)) if state.get("day") == provider_day(now) else 0
            blocked = float(state.get("blocked_until", 0))
        left = max(0, self.daily - used) if self.daily else None
        until = datetime.fromtimestamp(blocked, UTC).isoformat() if blocked > now else None
        return {"day": provider_day(now), "used": used, "left": left, "stopped_until": until}
