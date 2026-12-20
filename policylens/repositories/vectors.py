import os
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from policylens.adapters.documents import EMBED_DIM


class QdrantStorage:
    def __init__(self, url: str | None = None, collection: str = "docs", dim: int = EMBED_DIM):
        self.client = QdrantClient(url=url or os.getenv("QDRANT_URL", "http://localhost:6333"), timeout=10)
        self.collection = collection
        if not self.client.collection_exists(self.collection):
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
            )

    def upsert(self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]]) -> None:
        points = [PointStruct(id=i, vector=v, payload=p) for i, v, p in zip(ids, vectors, payloads, strict=False)]
        self.client.upsert(collection_name=self.collection, points=points)

    def search(self, query_vector: list[float], top_k: int = 5) -> dict[str, list[str]]:
        res = self.client.query_points(
            collection_name=self.collection,
            query=query_vector,
            limit=top_k,
            with_payload=True,
        )
        contexts = []
        sources = []
        for point in res.points:
            payload = point.payload or {}
            text = payload.get("text", "")
            if not text:
                continue
            contexts.append(text)
            source = payload.get("source", "")
            if source and source not in sources:
                sources.append(source)
        return {"contexts": contexts, "sources": sources}
