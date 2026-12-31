"""The LLM request budget (ADR 0018): a small provider quota is never spent on calls that can't succeed."""

import json
import random
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from policylens.adapters.providers.llm import OpenAICompatibleLLM
from policylens.adapters.providers.llm_quota import (
    PROVIDER_DAY,
    LLMQuota,
    QuotaUsed,
    next_reset,
    provider_day,
    quota_error,
)
from policylens.adapters.registry import CAPABILITIES, PROVIDER_KEYS, build_providers
from policylens.adapters.resilience import Retry, RetryPolicy
from policylens.core.settings import ConfigError, Settings
from policylens.domain.errors import UpstreamUnavailable

# 2026-12-29 10:00 Pacific
NOON = datetime(2026, 12, 29, 10, 0, tzinfo=PROVIDER_DAY).timestamp()

GOOGLE_DAILY = json.dumps(
    [
        {
            "error": {
                "code": 429,
                "message": "You exceeded your current quota.\n* Quota exceeded for metric: "
                "generate_content_free_tier_requests, limit: 20, description: Generate content requests per day "
                "limit exceeded on Free Tier.\nPlease retry in 15h14m30.913970035s.",
                "status": "RESOURCE_EXHAUSTED",
                "details": [
                    {
                        "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                        "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}],
                    },
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "54870s"},
                ],
            }
        }
    ]
).encode()

GOOGLE_MINUTE = json.dumps(
    [
        {
            "error": {
                "code": 429,
                "message": "Quota exceeded: Generate content requests per minute limit exceeded on Free Tier. "
                "Please retry in 4.127809448s.",
                "details": [
                    {"violations": [{"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}]},
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "4s"},
                ],
            }
        }
    ]
).encode()


class Clock:
    def __init__(self, at: float = NOON) -> None:
        self.at = at
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.at

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.at += seconds


def quota(tmp_path: Path, clock: Clock, daily: int = 0, per_minute: int = 0) -> LLMQuota:
    return LLMQuota(tmp_path / "budget.json", daily, per_minute, clock, clock.sleep)


# Reading 429 bodies ------------------------------------------------------------------------------


def test_a_google_daily_quota_error_is_read_as_daily_with_its_delay() -> None:
    assert quota_error(GOOGLE_DAILY) == (True, 54870.0)


def test_a_google_per_minute_error_is_not_daily() -> None:
    assert quota_error(GOOGLE_MINUTE) == (False, 4.0)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (b'{"error": {"message": "Rate limit reached. Please retry in 1m30s."}}', (False, 90.0)),
        (b'{"error": {"message": "Rate limit reached for requests"}}', (False, None)),
        (b"<html>too many</html>", (False, None)),
        (b"", (False, None)),
        (b'{"error": {"details": [{"retryDelay": "soon"}]}}', (False, None)),
    ],
)
def test_other_429_bodies(body: bytes, expected: tuple[bool, float | None]) -> None:
    assert quota_error(body) == expected


def test_the_provider_day_turns_at_midnight_pacific() -> None:
    assert provider_day(NOON) == "2026-12-29"
    reset = next_reset(NOON)
    assert reset - NOON == 14 * 3600
    assert provider_day(reset) == "2026-12-30"
    assert provider_day(reset - 1) == "2026-12-29"


# The ledger --------------------------------------------------------------------------------------


async def test_the_daily_budget_stops_requests_and_resets_the_next_provider_day(tmp_path: Path) -> None:
    clock = Clock()
    q = quota(tmp_path, clock, daily=3)
    for _ in range(3):
        await q.acquire()
    with pytest.raises(QuotaUsed):
        await q.acquire()
    assert q.usage()["used"] == 3 and q.usage()["left"] == 0
    clock.at = next_reset(NOON) + 1
    await q.acquire()
    assert q.usage() == {"day": "2026-12-30", "used": 1, "left": 2, "stopped_until": None}


async def test_the_ledger_is_shared_by_every_process_using_the_file(tmp_path: Path) -> None:
    clock = Clock()
    api, worker = quota(tmp_path, clock, daily=2), quota(tmp_path, clock, daily=2)
    await api.acquire()
    await worker.acquire()
    with pytest.raises(QuotaUsed):
        await api.acquire()
    stored = json.loads((tmp_path / "budget.json").read_text())
    assert stored["used"] == 2 and set(stored) <= {"day", "used", "recent", "blocked_until"}


async def test_the_minute_window_waits_for_a_free_slot(tmp_path: Path) -> None:
    clock = Clock()
    q = quota(tmp_path, clock, per_minute=2)
    await q.acquire()
    clock.at += 10
    await q.acquire()
    await q.acquire()  # waits until the first request is a minute old
    assert clock.slept == [50.0]
    assert q.usage()["used"] == 3


async def test_no_slot_within_the_time_allowed_fails_without_waiting(tmp_path: Path) -> None:
    clock = Clock()
    q = quota(tmp_path, clock, per_minute=1)
    await q.acquire()
    with pytest.raises(QuotaUsed):
        await q.acquire(wait_s=5)
    assert clock.slept == []


async def test_a_long_stop_from_the_provider_refuses_at_once_and_a_short_one_waits(tmp_path: Path) -> None:
    clock = Clock()
    q = quota(tmp_path, clock)
    q.stop_until(NOON + 3600)
    with pytest.raises(QuotaUsed):
        await q.acquire()
    assert q.usage()["stopped_until"] is not None
    clock.at = NOON + 3600 - 5
    await q.acquire()
    assert clock.slept == [5.0]


async def test_a_damaged_ledger_counts_as_empty(tmp_path: Path) -> None:
    (tmp_path / "budget.json").write_text("[not json")
    q = quota(tmp_path, Clock(), daily=1)
    await q.acquire()
    assert q.usage()["used"] == 1
    (tmp_path / "budget.json").write_text("[1, 2]")
    assert q.usage()["used"] == 0


def test_negative_limits_are_refused() -> None:
    with pytest.raises(ValueError):
        LLMQuota(None, daily=-1)


async def test_no_limits_and_no_file_never_refuse() -> None:
    q = LLMQuota(None)
    for _ in range(100):
        await q.acquire()
    assert not q.limited


def test_a_daily_429_stops_until_its_delay_and_raises(tmp_path: Path) -> None:
    clock = Clock()
    q = quota(tmp_path, clock)
    with pytest.raises(QuotaUsed):
        q.on_rate_limited(GOOGLE_DAILY)
    assert json.loads((tmp_path / "budget.json").read_text())["blocked_until"] == NOON + 54870


def test_a_daily_429_without_a_delay_stops_until_the_reset(tmp_path: Path) -> None:
    clock = Clock()
    q = quota(tmp_path, clock)
    with pytest.raises(QuotaUsed):
        q.on_rate_limited(b'{"error": {"message": "requests per day limit exceeded"}}')
    assert json.loads((tmp_path / "budget.json").read_text())["blocked_until"] == next_reset(NOON)


def test_a_short_429_gives_the_delay_to_wait(tmp_path: Path) -> None:
    q = quota(tmp_path, Clock())
    assert q.on_rate_limited(GOOGLE_MINUTE) == 4.0
    assert q.on_rate_limited(b"{}") is None


# The adapter -------------------------------------------------------------------------------------


def sse(text: str) -> httpx.Response:
    chunk = json.dumps({"choices": [{"delta": {"content": text}}]})
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=f"data: {chunk}\n\ndata: [DONE]\n\n")


class Server:
    def __init__(self, *responses: httpx.Response) -> None:
        self.responses = list(responses)
        self.bodies: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.bodies.append(json.loads(request.content))
        return self.responses.pop(0) if self.responses else sse("ok")


class NoSleep:
    async def __call__(self, seconds: float) -> None:
        return None


def llm(server: Server, q: LLMQuota, **kwargs: Any) -> OpenAICompatibleLLM:
    retry = Retry(RetryPolicy(timeout_s=10.0, retries=3, max_delay_s=5.0), sleep=NoSleep(), rng=random.Random(1))
    return OpenAICompatibleLLM("k", "m", "http://llm.test/v1", retry, httpx.MockTransport(server), quota=q, **kwargs)


async def test_a_daily_quota_429_is_not_retried_and_later_calls_send_nothing(tmp_path: Path) -> None:
    server = Server(httpx.Response(429, content=GOOGLE_DAILY))
    model = llm(server, quota(tmp_path, Clock()))
    for _ in range(3):
        with pytest.raises(UpstreamUnavailable):
            await model.complete([{"role": "user", "content": "hi"}])
    assert len(server.bodies) == 1


async def test_a_per_minute_429_is_retried_once_after_its_delay(tmp_path: Path) -> None:
    clock = Clock()
    server = Server(httpx.Response(429, content=GOOGLE_MINUTE))
    model = llm(server, quota(tmp_path, clock))
    assert await model.complete([{"role": "user", "content": "hi"}]) == "ok"
    assert len(server.bodies) == 2


async def test_the_budget_counts_retries_and_stops_requests(tmp_path: Path) -> None:
    server = Server(httpx.Response(503), httpx.Response(503))
    model = llm(server, quota(tmp_path, Clock(), daily=2))
    with pytest.raises(UpstreamUnavailable):
        await model.complete([{"role": "user", "content": "hi"}])
    with pytest.raises(UpstreamUnavailable):
        await model.complete([{"role": "user", "content": "hi"}])
    assert len(server.bodies) == 2


async def test_reasoning_effort_and_thinking_room_are_sent_when_set(tmp_path: Path) -> None:
    server = Server()
    await llm(server, LLMQuota(None), reasoning_effort="low", thinking_tokens=2048).complete(
        [{"role": "user", "content": "hi"}], max_tokens=120
    )
    await llm(server, LLMQuota(None)).complete([{"role": "user", "content": "hi"}], max_tokens=120)
    assert server.bodies[0]["reasoning_effort"] == "low" and server.bodies[0]["max_tokens"] == 2168
    assert "reasoning_effort" not in server.bodies[1] and server.bodies[1]["max_tokens"] == 120


# Settings and wiring -----------------------------------------------------------------------------

LLM_ENV = (
    "LLM_DAILY_REQUESTS",
    "LLM_REQUESTS_PER_MINUTE",
    "LLM_FIRST_TOKEN_S",
    "LLM_RETRIES",
    "LLM_REASONING_EFFORT",
    "LLM_THINKING_TOKENS",
    "SAFETY_TIMEOUT_S",
    "OPENAI_BASE_URL",
    "LLM_BUDGET_FILE",
)


@pytest.fixture()
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> pytest.MonkeyPatch:
    for name in (*PROVIDER_KEYS, *LLM_ENV, *(f"{c.upper()}_PROVIDER" for c in CAPABILITIES)):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("SIM_DIR", str(tmp_path))
    monkeypatch.setenv("LLM_BUDGET_FILE", str(tmp_path / "budget.json"))
    return monkeypatch


def test_gemini_defaults_fit_its_free_tier(env: pytest.MonkeyPatch) -> None:
    env.setenv("GEMINI_API_KEY", "placeholder")
    s = Settings()
    assert (s.llm_daily_requests, s.llm_requests_per_minute, s.llm_retries) == (18, 4, 3)
    assert (s.llm_first_token_s, s.safety_timeout_s) == (25.0, 40.0)
    assert (s.llm_reasoning_effort, s.llm_thinking_tokens) == ("low", 2048)


def test_gemini_waits_10_s_per_attempt_and_openai_keeps_the_2_s_rule(env: pytest.MonkeyPatch) -> None:
    env.setenv("GEMINI_API_KEY", "placeholder")
    gemini = Settings()
    assert gemini.llm_attempt_timeout_s == 10.0
    assert gemini.llm_attempt_timeout_s <= gemini.llm_first_token_s
    env.delenv("GEMINI_API_KEY")
    env.setenv("OPENAI_API_KEY", "placeholder")
    assert Settings().llm_attempt_timeout_s == 1.5


def test_openai_defaults_are_unchanged(env: pytest.MonkeyPatch) -> None:
    env.setenv("OPENAI_API_KEY", "placeholder")
    s = Settings()
    assert (s.llm_daily_requests, s.llm_requests_per_minute, s.llm_retries) == (0, 0, 3)
    assert (s.llm_first_token_s, s.safety_timeout_s) == (2.0, 8.0)
    assert (s.llm_reasoning_effort, s.llm_thinking_tokens) == ("", 0)


def test_every_llm_limit_can_be_set(env: pytest.MonkeyPatch) -> None:
    env.setenv("GEMINI_API_KEY", "placeholder")
    env.setenv("LLM_DAILY_REQUESTS", "0")
    env.setenv("LLM_REASONING_EFFORT", "minimal")
    env.setenv("LLM_FIRST_TOKEN_S", "10")
    s = Settings()
    assert (s.llm_daily_requests, s.llm_reasoning_effort, s.llm_first_token_s) == (0, "minimal", 10.0)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("LLM_DAILY_REQUESTS", "-1"),
        ("LLM_RETRIES", "9"),
        ("LLM_FIRST_TOKEN_S", "0.1"),
        ("SAFETY_TIMEOUT_S", "0"),
        ("LLM_REASONING_EFFORT", "max"),
        ("LLM_THINKING_TOKENS", "-5"),
    ],
)
def test_bad_llm_limits_fail_at_startup(env: pytest.MonkeyPatch, name: str, value: str) -> None:
    env.setenv(name, value)
    with pytest.raises(ConfigError):
        Settings().validate()


@pytest.mark.parametrize("name", ["LLM_DAILY_REQUESTS", "LLM_FIRST_TOKEN_S"])
def test_a_limit_that_is_not_a_number_fails(env: pytest.MonkeyPatch, name: str) -> None:
    env.setenv(name, "lots")
    with pytest.raises(ConfigError):
        Settings()


async def test_the_gemini_llm_uses_the_budget_and_a_longer_first_token_wait(env: pytest.MonkeyPatch) -> None:
    env.setenv("GEMINI_API_KEY", "placeholder")
    env.setenv("LLM_DAILY_REQUESTS", "1")
    server = Server()
    providers = build_providers(Settings(), transport=httpx.MockTransport(server))
    llm_policy = providers.llm.policy
    assert (llm_policy.deadline_s, llm_policy.timeout_s, llm_policy.retries) == (25.0, 10.0, 3)
    assert await providers.llm.complete([{"role": "user", "content": "hi"}]) == "ok"
    with pytest.raises(UpstreamUnavailable):
        await providers.llm.complete([{"role": "user", "content": "hi"}])
    assert len(server.bodies) == 1 and server.bodies[0]["reasoning_effort"] == "low"
