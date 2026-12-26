"""No code path reads vectors or runs without an owner: jobs, RAG and the vector store all require one."""

import ast
import inspect
import uuid
from pathlib import Path
from typing import Any

import inngest
import pytest

from policylens.domain.errors import InvalidInput
from policylens.domain.models import ChunkedDocument, DocumentRef
from policylens.repositories.vectors import QdrantVectorStore, owner_filter
from policylens.services.jobs import (
    ingest_request,
    keep_if_owner_exists,
    question_request,
    run_ingest,
    run_question,
)
from policylens.services.rag import RagService
from tests.fakes import USER_A, USER_B, FakeChunker, FakeEmbedder, FakeLLM, FakeStore, OwnedMemoryStore

ROOT = Path(__file__).resolve().parents[1]
POLICY = uuid.UUID("00000000-0000-4000-8000-00000000c0de")
DOC = uuid.UUID("00000000-0000-4000-8000-00000000d0c5")


def rag(store: Any, chunks: list[str] | None = None) -> RagService:
    return RagService(FakeChunker(chunks or []), FakeEmbedder(), store, FakeLLM("answer"))


def ingest_data(**overrides: Any) -> dict[str, Any]:
    data = {
        "user_id": str(USER_A),
        "policy_id": str(POLICY),
        "document_id": str(DOC),
        "pdf_path": "/x.pdf",
        "source_id": "p.pdf",
    }
    return {k: v for k, v in (data | overrides).items() if v is not None}


@pytest.mark.parametrize("cls", [QdrantVectorStore, FakeStore, OwnedMemoryStore])
def test_vector_search_needs_an_owner_keyword(cls: Any) -> None:
    param = inspect.signature(cls.search).parameters["user_id"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY
    assert param.default is inspect.Parameter.empty


@pytest.mark.parametrize("method", [RagService.search, RagService.ask])
def test_rag_queries_need_an_owner_keyword(method: Any) -> None:
    param = inspect.signature(method).parameters["user_id"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY
    assert param.default is inspect.Parameter.empty


def test_every_search_call_in_the_app_passes_user_id() -> None:
    """A static check over the source: every .search(...), .ask(...) or .query_points(...) call names its
    owner, either as user_id=/query_filter= or by passing the caller's session first."""

    def scoped(call: ast.Call) -> bool:
        if any(k.arg in {"user_id", "query_filter"} for k in call.keywords):
            return True
        return bool(call.args) and isinstance(call.args[0], ast.Name) and call.args[0].id == "session"

    offenders = []
    calls = 0
    for path in [*(ROOT / "policylens").rglob("*.py"), ROOT / "main.py"]:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in {"search", "ask", "query_points"}:
                    calls += 1
                    if not scoped(node):
                        offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert offenders == []
    assert calls >= 4


def test_the_qdrant_filter_always_names_the_owner() -> None:
    only_user = owner_filter(USER_A)
    assert [(c.key, c.match.value) for c in only_user.must] == [("user_id", str(USER_A))]  # type: ignore[union-attr]
    with_policy = owner_filter(USER_A, POLICY)
    assert [(c.key, c.match.value) for c in with_policy.must] == [  # type: ignore[union-attr]
        ("user_id", str(USER_A)),
        ("policy_id", str(POLICY)),
    ]


async def test_qdrant_search_sends_the_owner_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class Points:
        points: list[Any] = []

    class Client:
        async def query_points(self, **kwargs: Any) -> Points:
            captured.update(kwargs)
            return Points()

    store = QdrantVectorStore("http://qdrant.test", "c", 2)

    async def ready() -> Client:
        return Client()

    monkeypatch.setattr(store, "_ready", ready)
    await store.search([1.0, 0.0], 3, user_id=USER_B, policy_id=POLICY)
    assert captured["query_filter"] == owner_filter(USER_B, POLICY)
    assert captured["limit"] == 3


async def test_qdrant_refuses_points_without_an_owner() -> None:
    store = QdrantVectorStore("http://qdrant.test", "c", 2)
    with pytest.raises(ValueError, match="user_id"):
        await store.upsert(["1"], [[1.0, 0.0]], [{"text": "orphan", "policy_id": "p", "document_id": "d"}])


@pytest.mark.parametrize("missing", ["user_id", "policy_id", "document_id"])
def test_an_ingest_event_without_an_owner_is_refused(missing: str) -> None:
    with pytest.raises(InvalidInput, match=missing):
        ingest_request(ingest_data(**{missing: None}))
    with pytest.raises(InvalidInput, match=missing):
        ingest_request(ingest_data(**{missing: "not-a-uuid"}))


def test_an_ingest_event_without_a_file_is_refused() -> None:
    with pytest.raises(InvalidInput):
        ingest_request(ingest_data(pdf_path=""))


@pytest.mark.parametrize("user_id", [None, "", "not-a-uuid"])
def test_a_question_without_an_owner_is_refused(user_id: str | None) -> None:
    data = {"question": "Covered?", "top_k": 3} | ({"user_id": user_id} if user_id is not None else {})
    with pytest.raises(InvalidInput, match="user_id"):
        question_request(data)


async def test_a_question_searches_only_its_owners_chunks() -> None:
    store = OwnedMemoryStore()
    service = rag(store, ["Cataract surgery is covered up to 40000 rupees."])
    await run_ingest(service, lambda _: _true(), ingest_data())
    mine = await run_question(service, {"question": "cataract", "top_k": 3, "user_id": str(USER_A)})
    theirs = await run_question(service, {"question": "cataract", "top_k": 3, "user_id": str(USER_B)})
    assert mine.num_contexts == 1 and mine.sources == ["p.pdf"]
    assert theirs.num_contexts == 0 and theirs.sources == []
    assert store.filters == [(USER_A, None), (USER_B, None)]


async def test_a_question_can_be_narrowed_to_one_policy() -> None:
    store = FakeStore()
    await run_question(rag(store), {"question": "q", "top_k": 2, "user_id": str(USER_A), "policy_id": str(POLICY)})
    assert store.filters == [(USER_A, POLICY)]


async def _true() -> bool:
    return True


async def test_chunks_of_an_owner_deleted_during_ingestion_are_dropped() -> None:
    store = OwnedMemoryStore()
    service = rag(store)
    doc = ChunkedDocument(
        chunks=["clause"], ref=DocumentRef(user_id=USER_A, policy_id=POLICY, document_id=DOC, source="p.pdf")
    )

    async def gone(_: uuid.UUID) -> bool:
        return False

    result = await keep_if_owner_exists(service, gone, doc)
    assert result.ingested == 0
    assert store.points == {}


async def test_the_query_workflow_refuses_an_event_without_an_owner() -> None:
    from policylens.workflows import _once

    with pytest.raises(inngest.NonRetriableError, match="user_id"):
        await _once(lambda: run_question(rag(FakeStore()), {"question": "q", "top_k": 1}))


def test_the_sweep_runs_hourly_as_an_inngest_cron() -> None:
    from policylens.core.settings import Settings
    from policylens.workflows import build_functions, build_inngest_client

    client = build_inngest_client(Settings())
    functions = build_functions(client, lambda: rag(FakeStore()), lambda: None)  # type: ignore[arg-type,return-value]
    configs = {fn.id.lower(): fn.get_config("http://app.test").main for fn in functions}
    sweep = next(cfg for fid, cfg in configs.items() if "sweep" in fid)
    assert [t.cron for t in sweep.triggers] == ["0 * * * *"]  # type: ignore[union-attr]
    ingest = next(cfg for fid, cfg in configs.items() if "ingest" in fid)
    assert ingest.rate_limit is not None and ingest.rate_limit.key == "event.data.document_id"
