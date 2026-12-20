"""Provider adapters and their selection: the edges the acceptance tests don't reach."""

import json
import random
from pathlib import Path
from typing import Any

import httpx
import pytest

from policylens.adapters.providers.email import ResendEmail, SimulatedEmail
from policylens.adapters.providers.llm import OpenAICompatibleLLM, SimulatedLLM
from policylens.adapters.providers.malware import CloudmersiveScanner
from policylens.adapters.providers.oauth import GoogleOAuth, SimulatedOAuth
from policylens.adapters.providers.parser import LlamaParseParser, SimulatedParser
from policylens.adapters.providers.reranker import CohereReranker, SimulatedReranker
from policylens.adapters.providers.storage import S3Storage, SimulatedStorage, validate_key
from policylens.adapters.registry import CAPABILITIES, PROVIDER_KEYS, build_providers, resolve
from policylens.adapters.resilience import Retry, RetryPolicy
from policylens.core.settings import ConfigError, Settings
from policylens.domain.errors import InvalidInput, NotFound, UpstreamUnavailable


class NoSleep:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


def fast_retry(timeout_s: float = 1.0) -> Retry:
    return Retry(RetryPolicy(timeout_s=timeout_s, retries=3), sleep=NoSleep(), rng=random.Random(1))


def mock(handler: Any) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


@pytest.fixture()
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> pytest.MonkeyPatch:
    for name in PROVIDER_KEYS:
        monkeypatch.delenv(name, raising=False)
    for cap in CAPABILITIES:
        monkeypatch.delenv(f"{cap.upper()}_PROVIDER", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("SIM_DIR", str(tmp_path))
    return monkeypatch


# Retry policy ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [{"timeout_s": 0}, {"retries": -1}, {"base_delay_s": 0}, {"base_delay_s": 2.0, "max_delay_s": 1.0}],
)
def test_invalid_retry_policies_are_rejected(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="invalid retry policy"):
        RetryPolicy(**kwargs)  # type: ignore[arg-type]


def test_backoff_ceiling_doubles_and_is_capped() -> None:
    policy = RetryPolicy(base_delay_s=0.1, max_delay_s=0.5)
    assert [policy.ceiling(n) for n in range(5)] == [0.1, 0.2, 0.4, 0.5, 0.5]


async def test_connection_errors_are_retried() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectError("refused", request=request)

    llm = OpenAICompatibleLLM("k", "m", "http://llm.test/v1", fast_retry(), mock(handler))
    with pytest.raises(UpstreamUnavailable, match="unavailable"):
        await llm.complete([{"role": "user", "content": "hi"}])
    assert calls["n"] == 4


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"<html>not json</html>"),
        httpx.Response(200, json={"unexpected": True}),
        httpx.Response(401, json={"error": "bad key"}),
    ],
)
async def test_malformed_or_rejected_responses_fail_without_retry(response: httpx.Response) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return response

    llm = OpenAICompatibleLLM("k", "m", "http://llm.test/v1", fast_retry(), mock(handler))
    with pytest.raises(UpstreamUnavailable):
        await llm.complete([{"role": "user", "content": "hi"}])
    assert calls["n"] == 1


async def test_errors_never_carry_the_key_or_the_payload(caplog: pytest.LogCaptureFixture) -> None:
    llm = OpenAICompatibleLLM(
        "secret-key-123", "m", "http://llm.test/v1", fast_retry(), mock(lambda r: httpx.Response(503))
    )
    with pytest.raises(UpstreamUnavailable) as err:
        await llm.complete([{"role": "user", "content": "my private question"}])
    text = str(err.value) + caplog.text
    assert "secret-key-123" not in text and "my private question" not in text


# Selection -----------------------------------------------------------------------------------------


def test_naming_a_provider_without_its_key_fails_fast(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("RERANKER_PROVIDER", "cohere")
    with pytest.raises(ConfigError, match="RERANKER_PROVIDER=cohere needs COHERE_API_KEY"):
        build_providers(Settings())


def test_a_provider_needing_two_keys_stays_simulated_with_one(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("GOOGLE_CLIENT_ID", "client-id")
    assert resolve("oauth", Settings()) == "simulator"
    clean_env.setenv("GOOGLE_CLIENT_SECRET", "client-secret")
    assert resolve("oauth", Settings()) == "google"


def test_an_unknown_provider_name_fails_fast(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("LLM_PROVIDER", "mystery")
    with pytest.raises(ConfigError, match="LLM_PROVIDER must be auto, simulator or openai"):
        build_providers(Settings())


def test_production_refuses_simulators(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("APP_ENV", "production")
    clean_env.setenv("OPENAI_API_KEY", "k")
    with pytest.raises(
        ConfigError, match="not allowed in production: parser, reranker, storage, email, malware, oauth"
    ):
        build_providers(Settings())


def test_production_with_every_key_builds(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("APP_ENV", "production")
    for name in PROVIDER_KEYS:
        clean_env.setenv(name, f"key-{name}")
    providers = build_providers(Settings())
    described = providers.describe()
    assert "simulator" not in described.values()
    assert not any("key-" in value for value in described.values())


def test_keys_never_appear_in_settings_repr(clean_env: pytest.MonkeyPatch) -> None:
    for name in PROVIDER_KEYS:
        clean_env.setenv(name, f"key-{name}")
    assert "key-" not in repr(Settings())


# LLM ---------------------------------------------------------------------------------------------------


def sse(*chunks: str) -> bytes:
    lines = [f"data: {json.dumps({'choices': [{'delta': {'content': c}}]})}\n\n" for c in chunks]
    return ("".join(lines) + "data: [DONE]\n\n").encode()


async def test_llm_stream_yields_pieces_and_retries_until_it_starts() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        assert json.loads(request.content)["stream"] is True
        if calls["n"] == 1:
            return httpx.Response(503)
        return httpx.Response(200, content=sse("Room ", "rent ", "", "is capped."))

    llm = OpenAICompatibleLLM("k", "m", "http://llm.test/v1", fast_retry(), mock(handler))
    assert [p async for p in llm.stream([{"role": "user", "content": "rent?"}])] == ["Room ", "rent ", "is capped."]
    assert calls["n"] == 2


async def test_llm_stream_with_a_garbled_chunk_fails() -> None:
    llm = OpenAICompatibleLLM(
        "k", "m", "http://llm.test/v1", fast_retry(), mock(lambda r: httpx.Response(200, content=b"data: {oops\n\n"))
    )
    with pytest.raises(UpstreamUnavailable, match="unexpected chunk"):
        _ = [p async for p in llm.stream([{"role": "user", "content": "x"}])]


async def test_simulated_llm_without_context_gives_a_fixed_reply() -> None:
    llm = SimulatedLLM(fast_retry())
    assert "simulated answer" in await llm.complete([{"role": "user", "content": "hello"}])
    assert "".join([p async for p in llm.stream([{"role": "user", "content": "hello"}])]) == await llm.complete(
        [{"role": "user", "content": "hello"}]
    )


# Parser ----------------------------------------------------------------------------------------------


async def test_llamaparse_polls_until_the_job_succeeds() -> None:
    states = iter(["PENDING", "PENDING", "SUCCESS"])
    sleep = NoSleep()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer parse-key"
        if request.url.path.endswith("/upload"):
            return httpx.Response(200, json={"id": "job-9"})
        if request.url.path.endswith("/job/job-9"):
            return httpx.Response(200, json={"status": next(states)})
        return httpx.Response(200, json={"pages": [{"md": "Page 1"}, {"text": "Page 2"}, {}]})

    retry = Retry(RetryPolicy(timeout_s=1.0), sleep=sleep, rng=random.Random(1))
    parser = LlamaParseParser("parse-key", retry, mock(handler), poll_interval_s=0.5)
    parsed = await parser.parse(b"%PDF-1.7", "p.pdf")
    assert parsed.pages == ["Page 1", "Page 2", ""]
    assert sleep.delays == [0.5, 0.5]


async def test_llamaparse_job_error_is_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/upload"):
            return httpx.Response(200, json={"id": "job-9"})
        return httpx.Response(200, json={"status": "ERROR"})

    with pytest.raises(UpstreamUnavailable, match="could not read"):
        await LlamaParseParser("k", fast_retry(), mock(handler)).parse(b"%PDF", "p.pdf")


async def test_llamaparse_gives_up_at_its_deadline() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/upload"):
            return httpx.Response(200, json={"id": "job-9"})
        return httpx.Response(200, json={"status": "PENDING"})

    retry = Retry(RetryPolicy(timeout_s=1.0), rng=random.Random(1))
    parser = LlamaParseParser("k", retry, mock(handler), poll_interval_s=0.01, deadline_s=0.05)
    with pytest.raises(UpstreamUnavailable, match="did not finish"):
        await parser.parse(b"%PDF", "p.pdf")


async def test_simulated_parser_rejects_a_file_that_is_not_a_pdf() -> None:
    with pytest.raises(InvalidInput):
        await SimulatedParser(fast_retry()).parse(b"%PDF-1.7 this is not really a pdf", "x.pdf")


# Reranker ------------------------------------------------------------------------------------------


async def test_cohere_rerank_rejects_out_of_range_indexes() -> None:
    reranker = CohereReranker(
        "k",
        "m",
        fast_retry(),
        mock(lambda r: httpx.Response(200, json={"results": [{"index": 5, "relevance_score": 1}]})),
    )
    with pytest.raises(UpstreamUnavailable):
        await reranker.rerank("q", ["a", "b"], 2)


async def test_rerank_of_nothing_makes_no_call() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no call expected")

    assert await CohereReranker("k", "m", fast_retry(), mock(handler)).rerank("q", [], 3) == []


async def test_simulated_rerank_orders_by_overlap_and_keeps_ties_in_order() -> None:
    ranked = await SimulatedReranker(fast_retry()).rerank("day care", ["nothing", "care", "day care", "care"], 3)
    assert [(r.index, r.score) for r in ranked] == [(2, 1.0), (1, 0.5), (3, 0.5)]


# Storage -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "key",
    ["", "../etc/passwd", "users/../../x", "/abs/key", "users//x", "users/./x", "a\\b", "users/x\x00", "x" * 1025],
)
def test_unsafe_storage_keys_are_rejected(key: str) -> None:
    with pytest.raises(InvalidInput):
        validate_key(key)


async def test_simulated_storage_round_trip_and_idempotent_delete(tmp_path: Path) -> None:
    store = SimulatedStorage(tmp_path, "bucket", "http://localhost:8000/sim", b"secret", fast_retry())
    await store.put("users/u1/a.pdf", b"one", "application/pdf")
    await store.put("users/u1/a.pdf", b"two", "application/pdf")
    assert await store.get("users/u1/a.pdf") == b"two"
    await store.delete("users/u1/a.pdf")
    await store.delete("users/u1/a.pdf")
    with pytest.raises(NotFound):
        await store.get("users/u1/a.pdf")
    assert sorted(p.name for p in (tmp_path / "storage" / "bucket" / "users" / "u1").iterdir()) == []


def test_simulated_presigned_links_are_signed_and_bounded(tmp_path: Path) -> None:
    store = SimulatedStorage(tmp_path, "bucket", "http://localhost:8000/sim", b"secret", fast_retry())
    url = store.presign_put("users/u1/a.pdf", "application/pdf", 600)
    assert url.startswith("http://localhost:8000/sim/users/u1/a.pdf?")
    assert f"sig={store.signature('PUT', 'users/u1/a.pdf', 600)}" in url
    assert store.signature("GET", "users/u1/a.pdf", 600) not in url
    with pytest.raises(InvalidInput):
        store.presign_get("users/u1/a.pdf", 8 * 24 * 3600)


async def test_s3_requests_are_signed_and_404_is_not_found() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(404)

    store = S3Storage("http://s3.test", "bucket", "auto", "AKIDTEST", "secret-test", fast_retry(), mock(handler))
    with pytest.raises(NotFound):
        await store.get("users/u1/a.pdf")
    await store.delete("users/u1/a.pdf")
    assert len(seen) == 2
    assert seen[0].url.path == "/bucket/users/u1/a.pdf"
    assert seen[0].headers["authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIDTEST/")
    assert "secret-test" not in str(seen[0].headers)


def test_s3_presigned_url_carries_a_query_signature() -> None:
    store = S3Storage("http://s3.test", "bucket", "auto", "AKIDTEST", "secret-test", fast_retry())
    url = store.presign_get("users/u1/a.pdf", 300)
    assert url.startswith("http://s3.test/bucket/users/u1/a.pdf?")
    assert "X-Amz-Signature=" in url and "X-Amz-Expires=300" in url and "secret-test" not in url


# Email ---------------------------------------------------------------------------------------------


async def test_resend_reuses_one_idempotency_key_across_retries() -> None:
    keys: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        keys.append(request.headers["idempotency-key"])
        return httpx.Response(503) if len(keys) < 3 else httpx.Response(200, json={"id": "email-7"})

    email = ResendEmail("k", "PolicyLens <no-reply@example.com>", fast_retry(), mock(handler))
    assert await email.send("person@example.com", "Hi", "Body") == "email-7"
    assert len(keys) == 3 and len(set(keys)) == 1


async def test_simulated_email_lands_in_the_outbox(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    email = SimulatedEmail(tmp_path, "PolicyLens <no-reply@example.com>", fast_retry())
    message_id = await email.send("person@example.com", "Verify", "Open https://example.com/v?t=secret-token")
    [sent] = email.sent()
    assert sent["id"] == message_id and sent["to"] == "person@example.com"
    assert "secret-token" not in caplog.text


# Malware -------------------------------------------------------------------------------------------


async def test_cloudmersive_reports_the_virus_name() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["apikey"] == "scan-key"
        return httpx.Response(200, json={"CleanResult": False, "FoundViruses": [{"VirusName": "Eicar-Test"}]})

    result = await CloudmersiveScanner("scan-key", fast_retry(), mock(handler)).scan(b"x", "x.pdf")
    assert (result.clean, result.signature) == (False, "Eicar-Test")


async def test_cloudmersive_without_a_verdict_is_an_error() -> None:
    scanner = CloudmersiveScanner("k", fast_retry(), mock(lambda r: httpx.Response(200, json={"FoundViruses": []})))
    with pytest.raises(UpstreamUnavailable):
        await scanner.scan(b"x", "x.pdf")


# OAuth ---------------------------------------------------------------------------------------------


def test_google_authorization_url_uses_pkce_and_state() -> None:
    url = httpx.URL(
        GoogleOAuth("client-1", "secret-1", fast_retry()).authorization_url("st", "ch", "http://localhost/cb")
    )
    params = dict(url.params)
    assert url.host == "accounts.google.com"
    assert params["code_challenge_method"] == "S256" and params["code_challenge"] == "ch"
    assert params["state"] == "st" and params["scope"] == "openid email profile"
    assert "secret-1" not in str(url)


async def test_google_unverified_email_is_reported_as_unverified() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            assert b"code_verifier=v-1" in request.content
            return httpx.Response(200, json={"access_token": "at"})
        return httpx.Response(200, json={"sub": "42", "email": "person@example.com", "email_verified": "true"})

    identity = await GoogleOAuth("c", "s", fast_retry(), mock(handler)).exchange_code("code", "v-1", "http://x/cb")
    assert identity.subject == "42" and identity.email_verified is False


@pytest.mark.parametrize("code", ["real-google-code", "sim.!!!", "sim." + "bm90LWFuLWVtYWls"])
async def test_simulated_oauth_rejects_codes_it_did_not_issue(code: str) -> None:
    with pytest.raises(InvalidInput):
        await SimulatedOAuth(fast_retry()).exchange_code(code, "v", "http://x/cb")


def test_simulated_oauth_redirects_straight_back_with_the_state() -> None:
    url = httpx.URL(SimulatedOAuth(fast_retry()).authorization_url("st-1", "ch", "http://localhost/cb?next=home"))
    assert url.params["state"] == "st-1" and url.params["next"] == "home" and url.params["code"].startswith("sim.")
