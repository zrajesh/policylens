"""Vector storage in Qdrant. The collection is created on first use, not at construction.

Every point carries its owner (user_id, policy_id, document_id) and every search filters on user_id:
the owner is a required argument, so there is no way to search across users.
"""

import uuid
from typing import Any

from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    MatchValue,
    PayloadSchemaType,
    PointStruct,
    VectorParams,
)

OWNER_FIELDS = ("user_id", "policy_id", "document_id")


def owner_filter(
    user_id: uuid.UUID, policy_id: uuid.UUID | None = None, document_id: uuid.UUID | None = None
) -> Filter:
    must = [FieldCondition(key="user_id", match=MatchValue(value=str(user_id)))]
    if policy_id is not None:
        must.append(FieldCondition(key="policy_id", match=MatchValue(value=str(policy_id))))
    if document_id is not None:
        must.append(FieldCondition(key="document_id", match=MatchValue(value=str(document_id))))
    return Filter(must=list(must))


class QdrantVectorStore:
    def __init__(self, url: str, collection: str, dim: int, timeout_s: int = 10) -> None:
        self._url = url
        self._collection = collection
        self._dim = dim
        self._timeout_s = timeout_s
        self._client: AsyncQdrantClient | None = None

    async def _ready(self) -> AsyncQdrantClient:
        if self._client is None:
            client = AsyncQdrantClient(url=self._url, timeout=self._timeout_s)
            if not await client.collection_exists(self._collection):
                await client.create_collection(
                    collection_name=self._collection,
                    vectors_config=VectorParams(size=self._dim, distance=Distance.COSINE),
                )
            # Owner filters use payload indexes; creating one that exists is a no-op.
            for name in OWNER_FIELDS:
                await client.create_payload_index(
                    collection_name=self._collection, field_name=name, field_schema=PayloadSchemaType.KEYWORD
                )
            self._client = client
        return self._client

    async def upsert(self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]]) -> None:
        for payload in payloads:
            if not all(payload.get(name) for name in OWNER_FIELDS):
                raise ValueError("every point needs user_id, policy_id and document_id")
        points = [PointStruct(id=i, vector=v, payload=p) for i, v, p in zip(ids, vectors, payloads, strict=True)]
        await (await self._ready()).upsert(collection_name=self._collection, points=points)

    async def search(
        self,
        vector: list[float],
        top_k: int,
        *,
        user_id: uuid.UUID,
        policy_id: uuid.UUID | None = None,
        documents: list[tuple[uuid.UUID, int]] | None = None,
    ) -> list[dict[str, Any]]:
        client = await self._ready()
        query_filter = owner_filter(user_id, policy_id)
        if documents is not None:
            # Only these documents, each at its current version (1.15). An empty list finds nothing.
            if not documents:
                return []
            query_filter.should = [
                Filter(
                    must=[
                        FieldCondition(key="document_id", match=MatchValue(value=str(document_id))),
                        FieldCondition(key="version", match=MatchValue(value=version)),
                    ]
                )
                for document_id, version in documents
            ]
        res = await client.query_points(
            collection_name=self._collection,
            query=vector,
            query_filter=query_filter,
            limit=top_k,
            with_payload=True,
        )
        return [point.payload or {} for point in res.points]

    async def delete_for_user(self, user_id: uuid.UUID) -> None:
        client = await self._ready()
        await client.delete(
            collection_name=self._collection, points_selector=FilterSelector(filter=owner_filter(user_id)), wait=True
        )

    async def delete_for_document(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        client = await self._ready()
        await client.delete(
            collection_name=self._collection,
            points_selector=FilterSelector(filter=owner_filter(user_id, document_id=document_id)),
            wait=True,
        )
