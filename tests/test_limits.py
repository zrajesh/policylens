"""Rate limit rules and the in-memory limiter: keys, windows and Retry-After."""

import uuid

import pytest

from policylens.adapters.ratelimit import InMemoryRateLimiter, session_pattern
from policylens.domain.errors import RateLimited
from policylens.services.limits import Limits, UsageLimits, ip_key, session_key, wait_message


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def usage(clock: Clock, **overrides: int) -> tuple[UsageLimits, InMemoryRateLimiter]:
    values = {
        "window_s": 3600,
        "uploads_per_session": 2,
        "uploads_per_ip": 3,
        "questions_per_session": 2,
        "questions_per_ip": 3,
        "sessions_per_ip": 2,
    } | overrides
    limiter = InMemoryRateLimiter(clock)
    return UsageLimits(limiter, Limits(**values)), limiter


def test_keys_never_hold_a_raw_ip() -> None:
    key = ip_key("203.0.113.7")
    assert "203.0.113.7" not in key
    assert key == ip_key("203.0.113.7") != ip_key("203.0.113.8")
    assert ip_key(None) == ip_key("unknown")
    sid = uuid.uuid4()
    assert session_key(sid) == f"s:{sid}"


async def test_in_memory_window_counts_resets_and_reports_seconds_left() -> None:
    clock = Clock()
    limiter = InMemoryRateLimiter(clock)
    assert (await limiter.hit("k", 2, 60)).allowed
    assert (await limiter.hit("k", 2, 60)).allowed
    clock.now += 15
    denied = await limiter.hit("k", 2, 60)
    assert not denied.allowed and denied.retry_after_s == 45
    clock.now += 45
    assert (await limiter.hit("k", 2, 60)).allowed


async def test_uploads_are_limited_per_session_and_per_ip() -> None:
    clock = Clock()
    limits, _ = usage(clock)
    a, b = uuid.uuid4(), uuid.uuid4()
    await limits.check_upload(a, "198.18.0.1")
    await limits.check_upload(a, "198.18.0.2")
    with pytest.raises(RateLimited):
        await limits.check_upload(a, "198.18.0.3")  # session a used its 2
    await limits.check_upload(b, "198.18.0.1")
    await limits.check_upload(b, "198.18.0.1")
    with pytest.raises(RateLimited) as caught:
        await limits.check_upload(uuid.uuid4(), "198.18.0.1")  # 198.18.0.1 used its 3
    assert caught.value.retry_after_s == 3600
    assert "Try again in 60 minutes" in caught.value.message


async def test_questions_and_uploads_count_separately() -> None:
    limits, _ = usage(Clock())
    sid = uuid.uuid4()
    for _ in range(2):
        await limits.check_upload(sid, None)
    await limits.check_question(sid, None)
    await limits.check_question(sid, None)
    with pytest.raises(RateLimited):
        await limits.check_question(sid, None)


async def test_session_starts_are_limited_per_ip() -> None:
    limits, _ = usage(Clock())
    await limits.check_session_start("198.18.1.1")
    await limits.check_session_start("198.18.1.1")
    with pytest.raises(RateLimited):
        await limits.check_session_start("198.18.1.1")
    await limits.check_session_start("198.18.1.2")


async def test_forget_removes_only_that_sessions_counters() -> None:
    limits, limiter = usage(Clock())
    mine, theirs = uuid.uuid4(), uuid.uuid4()
    await limits.check_upload(mine, "198.18.2.1")
    await limits.check_question(mine, "198.18.2.1")
    await limits.check_upload(theirs, "198.18.2.2")
    await limiter.forget([mine])
    assert not [k for k in limiter.keys() if str(mine) in k]
    assert [k for k in limiter.keys() if str(theirs) in k]
    assert session_pattern(mine).endswith(f"{mine}:*")


@pytest.mark.parametrize(
    ("seconds", "text"), [(1, "1 minute"), (60, "1 minute"), (61, "2 minutes"), (3600, "60 minutes")]
)
def test_wait_message_rounds_up_to_whole_minutes(seconds: int, text: str) -> None:
    assert wait_message("Too many.", seconds) == f"Too many. Try again in {text}."
