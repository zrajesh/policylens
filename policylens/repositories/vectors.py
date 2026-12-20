"""Vector storage in Qdrant. The collection is created on first use, not at construction."""

from typing import Any

from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams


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
            self._client = client
        return self._client

    async def upsert(self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]]) -> None:
        points = [PointStruct(id=i, vector=v, payload=p) for i, v, p in zip(ids, vectors, payloads, strict=True)]
        await (await self._ready()).upsert(collection_name=self._collection, points=points)

    async def search(self, vector: list[float], top_k: int) -> list[dict[str, Any]]:
        client = await self._ready()
        res = await client.query_points(collection_name=self._collection, query=vector, limit=top_k, with_payload=True)
        return [point.payload or {} for point in res.points]
