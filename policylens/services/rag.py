"""Retrieval-augmented answering: chunk, embed and index documents; search and build the answer prompt."""

import uuid
from typing import Any

from policylens.domain.models import ChunkedDocument, IndexResult, SearchResult
from policylens.domain.ports import Chunker, Embedder, VectorStore

SYSTEM_PROMPT = "You answer questions using only the provided context."


def chunk_id(source_id: str, index: int) -> str:
    """Stable id, so re-ingesting the same source overwrites instead of duplicating."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{source_id}:{index}"))


def build_messages(question: str, contexts: list[str]) -> list[dict[str, str]]:
    context_block = "\n\n".join(f"- {c}" for c in contexts)
    user = (
        "Use the following context to answer the question.\n\n"
        f"Context:\n{context_block}\n\n"
        f"Question: {question}\n"
        "Answer concisely using the context above."
    )
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


def extract_answer(completion: dict[str, Any]) -> str:
    choices = completion.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    content = message.get("content") or ""
    return str(content).strip()


class RagService:
    def __init__(self, chunker: Chunker, embedder: Embedder, store: VectorStore) -> None:
        self._chunker = chunker
        self._embedder = embedder
        self._store = store

    def load(self, pdf_path: str, source_id: str) -> ChunkedDocument:
        return ChunkedDocument(chunks=self._chunker.chunk(pdf_path), source_id=source_id)

    def index(self, doc: ChunkedDocument) -> IndexResult:
        if not doc.chunks:
            return IndexResult(ingested=0)
        vectors = self._embedder.embed(doc.chunks)
        ids = [chunk_id(doc.source_id, i) for i in range(len(doc.chunks))]
        payloads = [{"source": doc.source_id, "text": text} for text in doc.chunks]
        self._store.upsert(ids, vectors, payloads)
        return IndexResult(ingested=len(doc.chunks))

    def search(self, question: str, top_k: int) -> SearchResult:
        vector = self._embedder.embed([question])[0]
        contexts: list[str] = []
        sources: list[str] = []
        for payload in self._store.search(vector, top_k):
            text = payload.get("text") or ""
            if not text:
                continue
            contexts.append(text)
            source = payload.get("source") or ""
            if source and source not in sources:
                sources.append(source)
        return SearchResult(contexts=contexts, sources=sources)
