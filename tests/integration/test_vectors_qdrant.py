"""The Qdrant store on a real Qdrant: every point has an owner and every search is filtered by it."""

import os
import uuid
from collections.abc import AsyncIterator

import pytest
from qdrant_client import AsyncQdrantClient

from policylens.repositories.vectors import QdrantVectorStore

pytestmark = pytest.mark.integration

QDRANT_URL = os.environ.get("QDRANT_URL", "http://localhost:6333")
A, B = uuid.uuid4(), uuid.uuid4()
PA1, PA2, PB = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


@pytest.fixture()
async def store() -> AsyncIterator[QdrantVectorStore]:
    name = f"{os.environ.get('QDRANT_COLLECTION', 'policylens_test')}_{uuid.uuid4().hex[:8]}"
    yield QdrantVectorStore(QDRANT_URL, name, 2)
    client = AsyncQdrantClient(url=QDRANT_URL)
    try:
        await client.delete_collection(name)
    finally:
        await client.close()


def point(user: uuid.UUID, policy: uuid.UUID, text: str) -> dict[str, str]:
    return {"user_id": str(user), "policy_id": str(policy), "document_id": str(uuid.uuid4()), "text": text}


async def seed(store: QdrantVectorStore) -> None:
    payloads = [point(A, PA1, "a1"), point(A, PA2, "a2"), point(B, PB, "b1")]
    await store.upsert([str(uuid.uuid4()) for _ in payloads], [[1.0, 0.0], [0.9, 0.1], [1.0, 0.0]], payloads)


async def test_search_returns_only_the_owners_points(store: QdrantVectorStore) -> None:
    await seed(store)
    assert {p["text"] for p in await store.search([1.0, 0.0], 10, user_id=A)} == {"a1", "a2"}
    assert {p["text"] for p in await store.search([1.0, 0.0], 10, user_id=B)} == {"b1"}
    assert await store.search([1.0, 0.0], 10, user_id=uuid.uuid4()) == []


async def test_search_can_be_narrowed_to_a_policy_of_the_owner(store: QdrantVectorStore) -> None:
    await seed(store)
    assert [p["text"] for p in await store.search([1.0, 0.0], 10, user_id=A, policy_id=PA2)] == ["a2"]
    # Another user's policy id gives nothing, even combined with a real owner.
    assert await store.search([1.0, 0.0], 10, user_id=A, policy_id=PB) == []


async def test_delete_for_user_removes_only_that_users_points(store: QdrantVectorStore) -> None:
    await seed(store)
    await store.delete_for_user(A)
    await store.delete_for_user(A)  # idempotent
    assert await store.search([1.0, 0.0], 10, user_id=A) == []
    assert [p["text"] for p in await store.search([1.0, 0.0], 10, user_id=B)] == ["b1"]


async def test_owner_fields_are_indexed(store: QdrantVectorStore) -> None:
    await seed(store)
    client = AsyncQdrantClient(url=QDRANT_URL)
    try:
        info = await client.get_collection(store._collection)
    finally:
        await client.close()
    assert {"user_id", "policy_id", "document_id"} <= set(info.payload_schema)


async def test_an_existing_collection_gets_its_indexes_too(store: QdrantVectorStore) -> None:
    await seed(store)
    again = QdrantVectorStore(QDRANT_URL, store._collection, 2)
    assert {p["text"] for p in await again.search([1.0, 0.0], 10, user_id=A)} == {"a1", "a2"}


async def test_search_can_be_limited_to_documents_at_their_current_version(store: QdrantVectorStore) -> None:
    """Answers (1.15) are drawn only from ready documents, each at its current version."""
    current, old, other = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    payloads = [
        {"user_id": str(A), "policy_id": str(PA1), "document_id": str(current), "version": 2, "text": "current"},
        {"user_id": str(A), "policy_id": str(PA1), "document_id": str(current), "version": 1, "text": "stale"},
        {"user_id": str(A), "policy_id": str(PA1), "document_id": str(old), "version": 1, "text": "not ready"},
        {"user_id": str(B), "policy_id": str(PB), "document_id": str(other), "version": 2, "text": "theirs"},
    ]
    await store.upsert([str(uuid.uuid4()) for _ in payloads], [[1.0, 0.0]] * 4, payloads)
    found = await store.search([1.0, 0.0], 10, user_id=A, documents=[(current, 2)])
    assert [p["text"] for p in found] == ["current"]
    # Another user's document id never widens the owner filter.
    assert await store.search([1.0, 0.0], 10, user_id=A, documents=[(other, 2)]) == []
    assert await store.search([1.0, 0.0], 10, user_id=A, documents=[]) == []
    assert {p["text"] for p in await store.search([1.0, 0.0], 10, user_id=A, policy_id=PA1)} == {
        "current",
        "stale",
        "not ready",
    }


async def test_delete_for_document_removes_only_that_document_of_that_owner(store: QdrantVectorStore) -> None:
    """Deleting a policy removes its document's points, and a document id of another owner removes nothing."""
    keep, gone = point(A, PA1, "keep"), point(A, PA1, "gone")
    theirs = {**point(B, PB, "theirs"), "document_id": gone["document_id"]}
    await store.upsert([str(uuid.uuid4()) for _ in range(3)], [[1.0, 0.0]] * 3, [keep, gone, theirs])
    await store.delete_for_document(A, uuid.UUID(gone["document_id"]))
    # Read straight after: the delete has finished (wait=True), not merely been queued.
    assert [p["text"] for p in await store.search([1.0, 0.0], 10, user_id=A)] == ["keep"]
    assert [p["text"] for p in await store.search([1.0, 0.0], 10, user_id=B)] == ["theirs"]
    await store.delete_for_document(B, uuid.UUID(keep["document_id"]))
    assert [p["text"] for p in await store.search([1.0, 0.0], 10, user_id=A)] == ["keep"]
