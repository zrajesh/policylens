"""Vector storage in Qdrant. The collection is created on first use, not at construction."""

from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams


class QdrantVectorStore:
    def __init__(self, url: str, collection: str, dim: int) -> None:
        self._url = url
        self._collection = collection
        self._dim = dim
        self._client: QdrantClient | None = None

    def _ready(self) -> QdrantClient:
        if self._client is None:
            client = QdrantClient(url=self._url, timeout=10)
            if not client.collection_exists(self._collection):
                client.create_collection(
                    collection_name=self._collection,
                    vectors_config=VectorParams(size=self._dim, distance=Distance.COSINE),
                )
            self._client = client
        return self._client

    def upsert(self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]]) -> None:
        points = [PointStruct(id=i, vector=v, payload=p) for i, v, p in zip(ids, vectors, payloads, strict=True)]
        self._ready().upsert(collection_name=self._collection, points=points)

    def search(self, vector: list[float], top_k: int) -> list[dict[str, Any]]:
        res = self._ready().query_points(collection_name=self._collection, query=vector, limit=top_k, with_payload=True)
        return [point.payload or {} for point in res.points]
