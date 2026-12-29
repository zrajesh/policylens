"""No code path reads vectors or runs without an owner: jobs, RAG and the vector store all require one."""

import ast
import inspect
import uuid
from pathlib import Path
from typing import Any

import pytest

from policylens.repositories.vectors import QdrantVectorStore, owner_filter
from policylens.services.rag import RagService
from tests.fakes import USER_A, USER_B, FakeEmbedder, FakeLLM, FakeStore, OwnedMemoryStore

ROOT = Path(__file__).resolve().parents[1]
POLICY = uuid.UUID("00000000-0000-4000-8000-00000000c0de")
DOC = uuid.UUID("00000000-0000-4000-8000-00000000d0c5")


def rag(store: Any) -> RagService:
    return RagService(FakeEmbedder(), store, FakeLLM("answer"))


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
    document = uuid.uuid4()
    with_document = owner_filter(USER_A, document_id=document)
    assert [(c.key, c.match.value) for c in with_document.must] == [  # type: ignore[union-attr]
        ("user_id", str(USER_A)),
        ("document_id", str(document)),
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
