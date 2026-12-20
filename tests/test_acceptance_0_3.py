"""Acceptance tests for feature 0.3: provider adapters with simulators.

1. With no provider keys set, the full test suite and the app run using simulators.
2. Each adapter has a timeout of at most 2 s on the request path and 3 retries with backoff and jitter.
3. Switching provider is a configuration change only, shown by a test.
"""

import asyncio
import io
import json
import os
import random
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from policylens.adapters.registry import CAPABILITIES, PROVIDER_KEYS, Providers, build_providers
from policylens.adapters.resilience import Retry, RetryPolicy
from policylens.core.settings import Settings
from policylens.domain.errors import UpstreamUnavailable

EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


def synthetic_pdf(text: str) -> bytes:
    """A one-page PDF with the given text. Synthetic data only."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode())
    page[NameObject("/Contents")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


@pytest.fixture()
def no_keys(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Settings:
    for name in PROVIDER_KEYS:
        monkeypatch.delenv(name, raising=False)
    for cap in CAPABILITIES:
        monkeypatch.delenv(f"{cap.upper()}_PROVIDER", raising=False)
    monkeypatch.setenv("SIM_DIR", str(tmp_path / "sim"))
    monkeypatch.setenv("INNGEST_DEV", "1")
    return Settings()


class MemoryStore:
    def __init__(self) -> None:
        self.points: list[tuple[list[float], dict[str, Any]]] = []

    async def upsert(self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]]) -> None:
        self.points.extend(zip(vectors, payloads, strict=True))

    async def search(self, vector: list[float], top_k: int) -> list[dict[str, Any]]:
        def score(v: list[float]) -> float:
            return sum(a * b for a, b in zip(v, vector, strict=True))

        return [p for _, p in sorted(self.points, key=lambda pt: -score(pt[0]))][:top_k]


# 1. No keys: simulators everywhere -------------------------------------------------------------


def test_the_suite_runs_without_provider_keys() -> None:
    present = [name for name in PROVIDER_KEYS if os.environ.get(name)]
    assert present == [], f"provider keys leaked into the test run: {present}"


def test_no_keys_selects_a_simulator_for_every_capability(no_keys: Settings) -> None:
    providers = build_providers(no_keys)
    assert set(CAPABILITIES) == {"llm", "embeddings", "parser", "reranker", "storage", "email", "malware", "oauth"}
    for cap in CAPABILITIES:
        assert getattr(providers, cap).provider == "simulator", cap


async def _exercise(providers: Providers) -> dict[str, Any]:
    answer = await providers.llm.complete(
        [{"role": "user", "content": "Context:\n- Room rent is capped at 1% of the sum insured.\n\nQuestion: rent?"}]
    )
    streamed = "".join([part async for part in providers.llm.stream([{"role": "user", "content": "Hello"}])])
    vectors = await providers.embeddings.embed(["room rent cap", "room rent cap", "maternity cover"])
    parsed = await providers.parser.parse(synthetic_pdf("Waiting period is 30 days"), "policy.pdf")
    ranked = await providers.reranker.rerank("maternity waiting period", ["room rent", "maternity waiting period"], 2)
    await providers.storage.put("users/u1/policies/p1.pdf", b"%PDF-1.7 synthetic", "application/pdf")
    stored = await providers.storage.get("users/u1/policies/p1.pdf")
    message_id = await providers.email.send("person@example.com", "Verify your email", "Synthetic body")
    clean = await providers.malware.scan(b"%PDF-1.7 synthetic", "ok.pdf")
    infected = await providers.malware.scan(EICAR, "eicar.pdf")
    url = providers.oauth.authorization_url(
        state="state-1", code_challenge="challenge-1", redirect_uri="http://localhost/cb"
    )
    identity = await providers.oauth.exchange_code(
        code=providers.oauth.simulator_code("person@example.com"),  # type: ignore[attr-defined]
        code_verifier="verifier-1",
        redirect_uri="http://localhost/cb",
    )
    return {
        "answer": answer,
        "streamed": streamed,
        "vectors": vectors,
        "parsed": [p for p in parsed.pages],
        "ranked": [(r.index, r.score) for r in ranked],
        "stored": stored,
        "message_id": message_id,
        "clean": (clean.clean, clean.signature),
        "infected": (infected.clean, infected.signature),
        "url": url,
        "identity": identity.model_dump(),
    }


async def test_simulators_work_and_are_deterministic(no_keys: Settings, tmp_path: Path) -> None:
    first = await _exercise(build_providers(no_keys))
    second = await _exercise(build_providers(no_keys))
    assert first == second

    assert "1% of the sum insured" in first["answer"]
    assert first["streamed"]
    assert len(first["vectors"][0]) == no_keys.embed_dim
    assert first["vectors"][0] == first["vectors"][1] != first["vectors"][2]
    assert any("Waiting period is 30 days" in page for page in first["parsed"])
    assert first["ranked"][0][0] == 1
    assert first["stored"] == b"%PDF-1.7 synthetic"
    assert first["message_id"]
    assert first["clean"] == (True, None)
    assert first["infected"][0] is False and first["infected"][1]
    assert "state=state-1" in first["url"]
    assert first["identity"]["email"] == "person@example.com"
    assert first["identity"]["email_verified"] is True
    assert first["identity"]["subject"]


def test_app_runs_on_simulators(no_keys: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    from main import create_app

    app = create_app(no_keys)
    providers: Providers = app.state.providers
    assert {getattr(providers, cap).provider for cap in CAPABILITIES} == {"simulator"}
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/api/v1/health").status_code == 200


async def test_ingest_and_answer_run_on_simulators(no_keys: Settings) -> None:
    from main import build_rag_service

    providers = build_providers(no_keys)

    rag = build_rag_service(providers, MemoryStore())
    pdf = no_keys.upload_dir / "acceptance-0-3.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(synthetic_pdf("Ambulance cover up to 2000 rupees per hospitalisation"))
    try:
        doc = await rag.load(str(pdf), "acceptance-0-3.pdf")
        assert (await rag.index(doc)).ingested >= 1
        found = await rag.search("ambulance cover", 3)
        assert found.sources == ["acceptance-0-3.pdf"]
        answer = await rag.answer("What is the ambulance cover?", found)
        assert "Ambulance cover" in answer.answer
    finally:
        pdf.unlink(missing_ok=True)


# 2. Timeouts and retries ------------------------------------------------------------------------


def all_keys(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Settings:
    for name in PROVIDER_KEYS:
        monkeypatch.setenv(name, f"test-{name.lower()}")
    for cap in CAPABILITIES:
        monkeypatch.delenv(f"{cap.upper()}_PROVIDER", raising=False)
    monkeypatch.setenv("SIM_DIR", str(tmp_path / "sim"))
    return Settings()


def test_every_adapter_has_a_bounded_timeout_and_three_retries(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for settings in (all_keys(monkeypatch, tmp_path),):
        providers = build_providers(settings)
        for cap in CAPABILITIES:
            adapter = getattr(providers, cap)
            assert adapter.provider != "simulator", cap
            policy: RetryPolicy = adapter.policy
            assert policy.retries == 3, cap
            assert 0 < policy.timeout_s, cap
            if adapter.request_path:
                assert policy.timeout_s <= 2.0, cap
            assert policy.base_delay_s > 0 and policy.max_delay_s >= policy.base_delay_s, cap


OK_BODIES: dict[str, Callable[[httpx.Request], httpx.Response]] = {
    "llm": lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "Answer"}}]}),
    "embeddings": lambda r: httpx.Response(
        200, json={"data": [{"index": 0, "embedding": [0.1] * Settings().embed_dim}]}
    ),
    "reranker": lambda r: httpx.Response(200, json={"results": [{"index": 0, "relevance_score": 0.9}]}),
    "email": lambda r: httpx.Response(200, json={"id": "email-1"}),
    "malware": lambda r: httpx.Response(200, json={"CleanResult": True, "FoundViruses": None}),
    "oauth": lambda r: (
        httpx.Response(200, json={"access_token": "access-1", "token_type": "Bearer"})
        if r.url.path.endswith("/token")
        else httpx.Response(200, json={"sub": "1234", "email": "person@example.com", "email_verified": True})
    ),
    "storage": lambda r: httpx.Response(200, content=b"stored"),
    "parser": lambda r: (
        httpx.Response(200, json={"id": "job-1"})
        if r.url.path.endswith("/upload")
        else httpx.Response(200, json={"status": "SUCCESS"})
        if r.url.path.endswith("/job-1")
        else httpx.Response(200, json={"pages": [{"md": "Page one"}]})
    ),
}

CALLS: dict[str, Callable[[Any], Awaitable[Any]]] = {
    "llm": lambda a: a.complete([{"role": "user", "content": "Hi"}]),
    "embeddings": lambda a: a.embed(["hello"]),
    "reranker": lambda a: a.rerank("q", ["doc"], 1),
    "email": lambda a: a.send("person@example.com", "Subject", "Body"),
    "malware": lambda a: a.scan(b"%PDF-1.7", "a.pdf"),
    "oauth": lambda a: a.exchange_code(code="code-1", code_verifier="verifier-1", redirect_uri="http://localhost/cb"),
    "storage": lambda a: a.get("users/u1/a.pdf"),
    "parser": lambda a: a.parse(b"%PDF-1.7", "a.pdf"),
}


class Recorder:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def sleep(self, seconds: float) -> None:
        self.delays.append(seconds)


def adapter_for(
    cap: str,
    handler: Callable[[httpx.Request], Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    timeout_s: float = 2.0,
    seed: int = 7,
) -> tuple[Any, Recorder]:
    recorder = Recorder()
    policy = RetryPolicy(timeout_s=timeout_s, retries=3, base_delay_s=0.2, max_delay_s=2.0)
    retry = Retry(policy, sleep=recorder.sleep, rng=random.Random(seed))
    providers = build_providers(
        all_keys(monkeypatch, tmp_path), transport=httpx.MockTransport(handler), retry_override=retry
    )
    return getattr(providers, cap), recorder


@pytest.mark.parametrize("cap", sorted(CALLS))
async def test_transient_failures_are_retried_three_times_with_jittered_backoff(
    cap: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    attempts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request.url.path)
        return httpx.Response(503)

    adapter, recorder = adapter_for(cap, handler, monkeypatch, tmp_path)
    with pytest.raises(UpstreamUnavailable):
        await CALLS[cap](adapter)
    assert len(attempts) == 4, "one call plus three retries"
    assert len(recorder.delays) == 3
    # Exponential ceilings 0.2, 0.4, 0.8 with full jitter below each.
    for n, delay in enumerate(recorder.delays):
        assert 0 <= delay <= 0.2 * 2**n
    other_adapter, other = adapter_for(cap, handler, monkeypatch, tmp_path, seed=8)
    with pytest.raises(UpstreamUnavailable):
        await CALLS[cap](other_adapter)
    assert other.delays != recorder.delays, "delays are jittered, not fixed"


@pytest.mark.parametrize("cap", sorted(CALLS))
async def test_a_transient_failure_then_success_recovers(
    cap: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    failures = {"left": 2}

    def handler(request: httpx.Request) -> httpx.Response:
        if failures["left"]:
            failures["left"] -= 1
            return httpx.Response(429)
        return OK_BODIES[cap](request)

    adapter, _ = adapter_for(cap, handler, monkeypatch, tmp_path)
    assert await CALLS[cap](adapter) is not None


@pytest.mark.parametrize("cap", sorted(CALLS))
async def test_a_hung_dependency_is_cut_off_by_the_timeout(
    cap: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    attempts = {"n": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        await asyncio.sleep(5)
        return httpx.Response(200)

    adapter, _ = adapter_for(cap, handler, monkeypatch, tmp_path, timeout_s=0.05)
    loop = asyncio.get_running_loop()
    start = loop.time()
    with pytest.raises(UpstreamUnavailable):
        await CALLS[cap](adapter)
    assert attempts["n"] == 4
    assert loop.time() - start < 1.0


@pytest.mark.parametrize("cap", sorted(CALLS))
async def test_a_client_error_is_not_retried(cap: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    attempts = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        return httpx.Response(400, json={"error": "bad request"})

    adapter, recorder = adapter_for(cap, handler, monkeypatch, tmp_path)
    with pytest.raises(UpstreamUnavailable):
        await CALLS[cap](adapter)
    assert attempts["n"] == 1
    assert recorder.delays == []


# 3. Switching provider is configuration only ------------------------------------------------------


def test_switching_provider_is_a_configuration_change(no_keys: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    assert build_providers(no_keys).llm.provider == "simulator"

    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    monkeypatch.setenv("COHERE_API_KEY", "test-cohere-key")
    with_keys = build_providers(Settings())
    assert with_keys.llm.provider == "openai"
    assert with_keys.embeddings.provider == "openai"
    assert with_keys.reranker.provider == "cohere"

    monkeypatch.setenv("LLM_PROVIDER", "simulator")
    forced = build_providers(Settings())
    assert forced.llm.provider == "simulator"
    assert forced.embeddings.provider == "openai"


async def test_the_same_service_code_runs_on_either_provider(
    no_keys: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from main import build_rag_service

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.headers["authorization"] == "Bearer test-openai-key"
        return httpx.Response(200, json={"choices": [{"message": {"content": f"Real: {body['model']}"}}]})

    simulated = build_rag_service(build_providers(no_keys), store=MemoryStore())
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    monkeypatch.setenv("LLM_MODEL", "gpt-test")
    real = build_rag_service(build_providers(Settings(), transport=httpx.MockTransport(handler)), store=MemoryStore())

    from policylens.domain.models import SearchResult

    found = SearchResult(contexts=["Cover includes day care."], sources=["p.pdf"])
    assert "day care" in (await simulated.answer("Day care?", found)).answer
    assert (await real.answer("Day care?", found)).answer == "Real: gpt-test"
