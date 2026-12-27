"""Provider adapters and their selection: the edges the acceptance tests don't reach."""

import json
import random
import uuid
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
from policylens.adapters.resilience import REQUEST_PATH_MAX_TIMEOUT_S, Retry, RetryPolicy
from policylens.core.settings import ConfigError, Settings
from policylens.domain.errors import InvalidInput, NotFound, PayloadTooLarge, UpstreamUnavailable
from policylens.domain.models import DocumentRef
from tests.fakes import USER_A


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
    monkeypatch.setenv("APP_ENV", "test")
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


def test_a_provider_with_only_some_of_its_keys_fails_fast(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("GOOGLE_CLIENT_ID", "client-id")
    with pytest.raises(ConfigError, match="oauth has only some of its keys set; also set GOOGLE_CLIENT_SECRET"):
        resolve("oauth", Settings())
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


SSE = {"content-type": "text/event-stream"}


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
        return httpx.Response(200, content=sse("Room ", "rent ", "", "is capped."), headers=SSE)

    llm = OpenAICompatibleLLM("k", "m", "http://llm.test/v1", fast_retry(), mock(handler))
    assert [p async for p in llm.stream([{"role": "user", "content": "rent?"}])] == ["Room ", "rent ", "is capped."]
    assert calls["n"] == 2


async def test_llm_stream_with_a_garbled_chunk_fails() -> None:
    llm = OpenAICompatibleLLM(
        "k",
        "m",
        "http://llm.test/v1",
        fast_retry(),
        mock(lambda r: httpx.Response(200, content=b"data: {oops\n\n", headers=SSE)),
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


def test_simulated_presigned_links_are_signed_expire_and_bind_the_content_type(tmp_path: Path) -> None:
    now = {"t": 1_000_000.0}
    store = SimulatedStorage(
        tmp_path, "bucket", "http://localhost:8000/sim", b"secret", fast_retry(), clock=lambda: now["t"]
    )
    url = httpx.URL(store.presign_put("users/u1/a.pdf", "application/pdf", 600))
    assert str(url).startswith("http://localhost:8000/sim/users/u1/a.pdf?")
    expires, sig = int(url.params["expires"]), url.params["sig"]
    assert expires == 1_000_600
    assert store.check_link("PUT", "users/u1/a.pdf", expires, sig, "application/pdf")
    assert not store.check_link("PUT", "users/u1/a.pdf", expires, sig, "text/html")
    assert not store.check_link("GET", "users/u1/a.pdf", expires, sig, "application/pdf")
    assert not store.check_link("PUT", "users/u2/a.pdf", expires, sig, "application/pdf")
    assert not store.check_link("PUT", "users/u1/a.pdf", expires + 1, sig, "application/pdf")
    now["t"] += 601
    assert not store.check_link("PUT", "users/u1/a.pdf", expires, sig, "application/pdf")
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


async def test_s3_delete_prefix_lists_every_page_and_deletes_only_keys_under_the_prefix() -> None:
    pages = {
        None: ("<Key>uploads/u1/a.pdf</Key><Key>uploads/u1/b.pdf</Key>", "true", "tok-2"),
        "tok-2": ("<Key>uploads/u1/c.pdf</Key><Key>uploads/u10/x.pdf</Key>", "false", ""),
    }
    listed: list[str | None] = []
    deleted: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            assert request.url.params["prefix"] == "uploads/u1/"
            token = request.url.params.get("continuation-token")
            listed.append(token)
            keys, truncated, nxt = pages[token]
            body = (
                '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                f"{keys}<IsTruncated>{truncated}</IsTruncated><NextContinuationToken>{nxt}</NextContinuationToken>"
                "</ListBucketResult>"
            )
            return httpx.Response(200, content=body.encode())
        deleted.append(request.url.path)
        return httpx.Response(204)

    store = S3Storage("http://s3.test", "bucket", "auto", "AKIDTEST", "secret-test", fast_retry(), mock(handler))
    await store.delete_prefix("uploads/u1/")
    assert listed == [None, "tok-2"]
    assert deleted == ["/bucket/uploads/u1/a.pdf", "/bucket/uploads/u1/b.pdf", "/bucket/uploads/u1/c.pdf"]
    for bad in ("uploads/u1", "../", "uploads//"):
        with pytest.raises(InvalidInput):
            await store.delete_prefix(bad)


async def test_simulated_delete_prefix_removes_only_that_folder(tmp_path: Path) -> None:
    store = SimulatedStorage(tmp_path, "bucket", "http://sim.test", b"k" * 32, fast_retry())
    for key in ("uploads/u1/a.pdf", "uploads/u1/b.pdf", "uploads/u10/c.pdf"):
        await store.put(key, b"%PDF-1.7", "application/pdf")
    await store.delete_prefix("uploads/u1/")
    await store.delete_prefix("uploads/u1/")  # idempotent
    with pytest.raises(NotFound):
        await store.get("uploads/u1/a.pdf")
    assert await store.get("uploads/u10/c.pdf") == b"%PDF-1.7"


async def test_s3_get_with_a_limit_asks_for_one_byte_more_and_refuses_a_larger_object() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("big.pdf"):
            return httpx.Response(206, content=b"x" * 11, headers={"Content-Range": "bytes 0-10/125829129"})
        if request.url.path.endswith("empty.pdf"):
            return httpx.Response(416)
        return httpx.Response(206, content=b"%PDF-1", headers={"Content-Range": "bytes 0-5/6"})

    store = S3Storage("http://s3.test", "bucket", "auto", "AKIDTEST", "secret-test", fast_retry(), mock(handler))
    with pytest.raises(PayloadTooLarge) as err:
        await store.get("uploads/u1/big.pdf", max_bytes=10)
    assert err.value.size == 125829129
    assert seen[0].headers["range"] == "bytes=0-10"
    assert "range" in seen[0].headers["authorization"].lower()  # the Range header is signed
    assert await store.get("uploads/u1/small.pdf", max_bytes=10) == b"%PDF-1"
    assert await store.get("uploads/u1/empty.pdf", max_bytes=10) == b""
    await store.get("uploads/u1/small.pdf")  # no limit: a plain GET
    assert "range" not in seen[-1].headers


async def test_simulated_get_with_a_limit_refuses_a_larger_object(tmp_path: Path) -> None:
    store = SimulatedStorage(tmp_path, "bucket", "http://sim.test", b"k" * 32, fast_retry())
    await store.put("uploads/u1/a.pdf", b"x" * 11, "application/pdf")
    with pytest.raises(PayloadTooLarge) as err:
        await store.get("uploads/u1/a.pdf", max_bytes=10)
    assert err.value.size == 11
    assert await store.get("uploads/u1/a.pdf", max_bytes=11) == b"x" * 11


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


# Fixes from the first evaluation ------------------------------------------------------------------


async def test_the_request_path_budget_covers_the_whole_call() -> None:
    import asyncio

    async def hang(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(10)
        return httpx.Response(200)

    retry = Retry(RetryPolicy(timeout_s=0.3, retries=3, base_delay_s=0.05, max_delay_s=0.1, deadline_s=0.5))
    llm = OpenAICompatibleLLM("k", "m", "http://llm.test/v1", retry, mock(hang))
    loop = asyncio.get_running_loop()
    start = loop.time()
    with pytest.raises(UpstreamUnavailable):
        await llm.complete([{"role": "user", "content": "x"}])
    assert loop.time() - start < 0.7


def test_registry_request_path_policy_fits_in_two_seconds() -> None:
    from policylens.adapters.registry import REQUEST_PATH

    assert REQUEST_PATH.deadline_s is not None and REQUEST_PATH.deadline_s <= 2.0
    assert REQUEST_PATH.timeout_s <= REQUEST_PATH.deadline_s


async def test_a_slow_but_healthy_llm_streams_past_two_seconds() -> None:
    import asyncio

    class Slow(httpx.AsyncByteStream):
        async def __aiter__(self):  # type: ignore[no-untyped-def]
            for piece in ("Room ", "rent ", "is capped."):
                await asyncio.sleep(0.2)
                yield sse(piece).removesuffix(b"data: [DONE]\n\n")
            yield b"data: [DONE]\n\n"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=Slow(), headers=SSE)

    # Whole answer takes 0.6 s, longer than the 0.5 s call budget, but it starts at once.
    retry = Retry(RetryPolicy(timeout_s=0.3, retries=3, base_delay_s=0.05, max_delay_s=0.1, deadline_s=0.5))
    llm = OpenAICompatibleLLM("k", "m", "http://llm.test/v1", retry, mock(handler))
    assert await llm.complete([{"role": "user", "content": "x"}]) == "Room rent is capped."


async def test_a_stream_that_trickles_forever_is_cut_at_the_generation_limit() -> None:
    import asyncio

    class Trickle(httpx.AsyncByteStream):
        async def __aiter__(self):  # type: ignore[no-untyped-def]
            while True:
                await asyncio.sleep(0.05)
                yield sse("x").removesuffix(b"data: [DONE]\n\n")

    llm = OpenAICompatibleLLM(
        "k",
        "m",
        "http://llm.test/v1",
        fast_retry(),
        mock(lambda r: httpx.Response(200, stream=Trickle(), headers=SSE)),
        generation_s=0.3,
    )
    with pytest.raises(UpstreamUnavailable, match="interrupted"):
        await llm.complete([{"role": "user", "content": "x"}])


@pytest.mark.parametrize("status", [501, 505, 529])
async def test_every_5xx_is_retried(status: int) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(status)

    with pytest.raises(UpstreamUnavailable):
        await CohereReranker("k", "m", fast_retry(), mock(handler)).rerank("q", ["a"], 1)
    assert calls["n"] == 4


async def test_retry_after_is_honoured_up_to_the_backoff_cap() -> None:
    sleep = NoSleep()
    responses = iter(
        [httpx.Response(429, headers={"retry-after": "0.3"}), httpx.Response(429, headers={"retry-after": "99"})]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return next(responses, httpx.Response(200, json={"results": [{"index": 0, "relevance_score": 1}]}))

    retry = Retry(RetryPolicy(timeout_s=1.0, base_delay_s=0.01, max_delay_s=0.5), sleep=sleep, rng=random.Random(1))
    await CohereReranker("k", "m", retry, mock(handler)).rerank("q", ["a"], 1)
    assert sleep.delays[0] >= 0.3 and sleep.delays[1] == 0.5


async def test_a_corrupt_compressed_body_is_an_upstream_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not gzip", headers={"content-encoding": "gzip"})

    with pytest.raises(UpstreamUnavailable):
        await CohereReranker("k", "m", fast_retry(), mock(handler)).rerank("q", ["a"], 1)


@pytest.mark.parametrize(
    "data",
    [
        [{"index": 0, "embedding": [0.1, 0.2]}],
        [
            {"index": 0, "embedding": [0.1, 0.2]},
            {"index": 1, "embedding": [0.1, 0.2]},
            {"index": 2, "embedding": [0.1]},
        ],
        [
            {"index": 0, "embedding": [0.1, float("nan")]},
            {"index": 1, "embedding": [0.1, 0.2]},
            {"index": 2, "embedding": [0.3, 0.2]},
        ],
    ],
)
async def test_embeddings_must_match_inputs_dimension_and_be_finite(data: list[dict[str, Any]]) -> None:
    from policylens.adapters.providers.embeddings import OpenAIEmbedder

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=json.dumps({"data": data}).encode())

    embedder = OpenAIEmbedder("k", "m", "http://e.test/v1", 2, fast_retry(), mock(handler))
    with pytest.raises(UpstreamUnavailable):
        await embedder.embed(["a", "b", "c"])


async def test_rerank_rejects_repeated_indexes() -> None:
    body = {"results": [{"index": 0, "relevance_score": 1}, {"index": 0, "relevance_score": 0.5}]}
    reranker = CohereReranker("k", "m", fast_retry(), mock(lambda r: httpx.Response(200, json=body)))
    with pytest.raises(UpstreamUnavailable):
        await reranker.rerank("q", ["a", "b"], 2)


async def test_llm_content_that_is_not_text_is_rejected() -> None:
    body = {"choices": [{"message": {"content": {"a": 1}}}]}
    llm = OpenAICompatibleLLM(
        "k", "m", "http://llm.test/v1", fast_retry(), mock(lambda r: httpx.Response(200, json=body))
    )
    with pytest.raises(UpstreamUnavailable):
        await llm.complete([{"role": "user", "content": "x"}])


@pytest.mark.parametrize("env", ["Production", "prod", "staging", "PRODUCTION "])
def test_simulators_are_refused_outside_development_and_test(clean_env: pytest.MonkeyPatch, env: str) -> None:
    clean_env.setenv("APP_ENV", env)
    with pytest.raises(ConfigError, match="Simulators are not allowed"):
        build_providers(Settings())


def test_app_env_must_be_a_known_value(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("APP_ENV", "prod")
    with pytest.raises(ConfigError, match="APP_ENV must be one of"):
        Settings().validate()
    clean_env.setenv("APP_ENV", " Development ")
    Settings().validate()
    assert Settings().environment == "development"


def test_the_container_image_fails_closed() -> None:
    dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text()
    assert "ENV APP_ENV=production" in dockerfile


async def test_ask_falls_back_when_a_provider_is_down() -> None:
    from policylens.services.rag import FALLBACK_ANSWER, RagService
    from tests.fakes import FakeEmbedder, FakeLLM, FakeStore

    class DownLLM(FakeLLM):
        async def complete(
            self, messages: list[dict[str, str]], max_tokens: int = 1024, temperature: float = 0.2
        ) -> str:
            raise UpstreamUnavailable("llm.stream is unavailable (timed out)")

    class DownEmbedder(FakeEmbedder):
        async def embed(self, texts: list[str]) -> list[list[float]]:
            raise UpstreamUnavailable("embeddings.embed is unavailable (timed out)")

    store = FakeStore([{"text": "Room rent 1%", "source": "a.pdf"}])
    answer = await RagService(FakeEmbedder(), store, DownLLM()).ask("rent?", 3, user_id=USER_A)
    assert (answer.answer, answer.degraded, answer.sources) == (FALLBACK_ANSWER, True, ["a.pdf"])
    answer = await RagService(DownEmbedder(), store, FakeLLM()).ask("rent?", 3, user_id=USER_A)
    assert (answer.answer, answer.degraded, answer.sources) == (FALLBACK_ANSWER, True, [])
    answer = await RagService(FakeEmbedder(), store, FakeLLM("Yes")).ask("rent?", 3, user_id=USER_A)
    assert (answer.answer, answer.degraded) == ("Yes", False)


async def test_workflow_failures_are_not_retried_by_inngest() -> None:
    import inngest

    from policylens.workflows import _once

    async def down() -> None:
        raise UpstreamUnavailable("parser.upload is unavailable (timed out)")

    with pytest.raises(inngest.NonRetriableError, match="parser.upload"):
        await _once(down)


# Findings of the first 0.3 evaluation -------------------------------------------------------------


async def test_google_sign_in_stays_within_one_request_path_budget() -> None:
    """Token and userinfo share the 2 s budget: a slow token step leaves less time for userinfo."""
    import asyncio
    import time

    from policylens.adapters.registry import REQUEST_PATH

    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/token":
            await asyncio.sleep(1.4)
            return httpx.Response(200, json={"access_token": "t"})
        await asyncio.sleep(10)  # userinfo hangs
        return httpx.Response(200, json={})

    oauth = GoogleOAuth("id", "secret", Retry(REQUEST_PATH), mock(handler))
    started = time.monotonic()
    with pytest.raises(UpstreamUnavailable):
        await oauth.exchange_code("code", "verifier", "http://app.test/cb")
    elapsed = time.monotonic() - started
    assert elapsed <= REQUEST_PATH_MAX_TIMEOUT_S + 0.1
    assert calls[0] == "/token" and "/v1/userinfo" in calls


async def test_a_collected_answer_that_runs_too_long_becomes_the_fallback() -> None:
    """complete() gathers the whole answer, so its total time is capped; the caller then degrades."""
    import asyncio
    import time

    from policylens.services.rag import FALLBACK_ANSWER, RagService
    from tests.fakes import FakeEmbedder, FakeStore

    class Drip(httpx.AsyncByteStream):
        async def __aiter__(self):  # type: ignore[no-untyped-def]
            while True:
                await asyncio.sleep(0.05)  # healthy gaps, but it never ends
                yield sse("x").removesuffix(b"data: [DONE]\n\n")

    llm = OpenAICompatibleLLM(
        "k",
        "m",
        "http://llm.test/v1",
        fast_retry(),
        mock(lambda r: httpx.Response(200, stream=Drip(), headers=SSE)),
        complete_s=0.3,
    )
    started = time.monotonic()
    with pytest.raises(UpstreamUnavailable, match="ran out of time"):
        await llm.complete([{"role": "user", "content": "x"}])
    assert time.monotonic() - started < 0.6

    store = FakeStore([{"text": "Room rent 1%", "source": "a.pdf"}])
    answer = await RagService(FakeEmbedder(), store, llm).ask("rent?", 3, user_id=USER_A)
    assert (answer.answer, answer.degraded) == (FALLBACK_ANSWER, True)


def test_the_collected_answer_cap_is_configurable(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("OPENAI_API_KEY", "sk-test")
    clean_env.setenv("LLM_COMPLETE_TIMEOUT_S", "7.5")
    providers = build_providers(Settings())
    assert providers.llm._complete_s == 7.5  # type: ignore[attr-defined]


def test_a_missing_app_env_fails_at_startup(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.delenv("APP_ENV", raising=False)
    with pytest.raises(ConfigError, match="APP_ENV is not set"):
        Settings().validate()
    # Even if startup validation were skipped, simulators would still be refused.
    with pytest.raises(ConfigError, match="Simulators are not allowed"):
        build_providers(Settings())


@pytest.mark.parametrize("blank", ["", " ", "\t\n"])
def test_a_blank_key_counts_as_missing(clean_env: pytest.MonkeyPatch, blank: str) -> None:
    clean_env.setenv("OPENAI_API_KEY", blank)
    assert Settings().openai_api_key is None
    assert resolve("llm", Settings()) == "simulator"
    clean_env.setenv("APP_ENV", "production")
    with pytest.raises(ConfigError):
        build_providers(Settings())


# Findings of the second 0.3 evaluation ------------------------------------------------------------


async def test_the_first_token_must_arrive_within_the_request_path_budget() -> None:
    """Headers at 1.0 s and the first chunk 1.4 s later is too late: 2 s covers both together."""
    import asyncio
    import time

    from policylens.adapters.registry import REQUEST_PATH

    class LateFirstChunk(httpx.AsyncByteStream):
        async def __aiter__(self):  # type: ignore[no-untyped-def]
            await asyncio.sleep(1.4)
            yield sse("late")

    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(1.0)
        return httpx.Response(200, stream=LateFirstChunk(), headers=SSE)

    llm = OpenAICompatibleLLM("k", "m", "http://llm.test/v1", Retry(REQUEST_PATH), mock(handler))
    started = time.monotonic()
    with pytest.raises(UpstreamUnavailable):
        async for _ in llm.stream([{"role": "user", "content": "x"}]):
            pass
    assert time.monotonic() - started <= REQUEST_PATH_MAX_TIMEOUT_S + 0.1


async def test_ingestion_embeds_under_the_background_budget(clean_env: pytest.MonkeyPatch) -> None:
    """A large batch that takes longer than 2 s fails for a question, but indexes a document."""
    import asyncio

    from policylens.adapters.registry import BACKGROUND, REQUEST_PATH
    from policylens.services.ingestion import Ingestor
    from tests.fakes import FakeParser, FakeScanner, FakeStore

    dim = 4

    async def slow_embeddings(request: httpx.Request) -> httpx.Response:
        inputs = json.loads(request.content)["input"]
        await asyncio.sleep(1.6)
        return httpx.Response(200, json={"data": [{"index": i, "embedding": [0.5] * dim} for i in range(len(inputs))]})

    clean_env.setenv("OPENAI_API_KEY", "sk-test")
    clean_env.setenv("EMBED_DIM", str(dim))
    providers = build_providers(Settings(), transport=mock(slow_embeddings))
    assert providers.embeddings.policy == REQUEST_PATH
    assert providers.bulk_embeddings.policy == BACKGROUND
    assert providers.bulk_embeddings.request_path is False

    # 100 sections of one clause each: 100 chunks, embedded in two batches of the background embedder.
    pages = ["\n".join(f"Section {i}: Part {i}\n{i}.1 Clause {i} is covered." for i in range(1, 101))]
    store = FakeStore([])
    ingestor = Ingestor(FakeScanner(), FakeParser(pages), providers.bulk_embeddings, store)
    ref = DocumentRef(user_id=USER_A, policy_id=uuid.uuid4(), document_id=uuid.uuid4(), source="policy.pdf")

    async def progress(status: str) -> None:
        return None

    result = await ingestor.ingest(b"%PDF-1.7", ref, version=1, progress=progress)
    assert result.chunks == 100
    with pytest.raises(UpstreamUnavailable):
        await providers.embeddings.embed([f"clause {i}" for i in range(100)])


def test_simulated_embeddings_serve_ingestion_too(clean_env: pytest.MonkeyPatch) -> None:
    providers = build_providers(Settings())
    assert providers.bulk_embeddings is providers.embeddings


@pytest.mark.parametrize("value", ["0", "-1", "999999", "abc"])
def test_a_bad_collected_answer_cap_fails_at_startup(clean_env: pytest.MonkeyPatch, value: str) -> None:
    clean_env.setenv("LLM_COMPLETE_TIMEOUT_S", value)
    with pytest.raises(ConfigError, match="LLM_COMPLETE_TIMEOUT_S"):
        Settings().validate()
