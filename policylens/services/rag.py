"""Retrieval-augmented answering: chunk, embed and index documents; search and build the answer prompt."""

import uuid

from policylens.domain.errors import UpstreamUnavailable
from policylens.domain.models import Answer, ChunkedDocument, IndexResult, SearchResult
from policylens.domain.ports import LLM, Chunker, Embedder, VectorStore

SYSTEM_PROMPT = "You answer questions using only the provided context."
FALLBACK_ANSWER = "I can't answer that right now. Please try again in a moment."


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


class RagService:
    def __init__(
        self,
        chunker: Chunker,
        embedder: Embedder,
        store: VectorStore,
        llm: LLM,
        index_embedder: Embedder | None = None,
    ) -> None:
        """`embedder` serves questions (request-path budget); `index_embedder`, when given, embeds whole
        documents during ingestion under the background budget."""
        self._chunker = chunker
        self._embedder = embedder
        self._index_embedder = index_embedder or embedder
        self._store = store
        self._llm = llm

    async def load(self, pdf_path: str, source_id: str) -> ChunkedDocument:
        return ChunkedDocument(chunks=await self._chunker.chunk(pdf_path), source_id=source_id)

    async def index(self, doc: ChunkedDocument) -> IndexResult:
        if not doc.chunks:
            return IndexResult(ingested=0)
        vectors = await self._index_embedder.embed(doc.chunks)
        ids = [chunk_id(doc.source_id, i) for i in range(len(doc.chunks))]
        payloads = [{"source": doc.source_id, "text": text} for text in doc.chunks]
        await self._store.upsert(ids, vectors, payloads)
        return IndexResult(ingested=len(doc.chunks))

    async def search(self, question: str, top_k: int) -> SearchResult:
        vector = (await self._embedder.embed([question]))[0]
        contexts: list[str] = []
        sources: list[str] = []
        for payload in await self._store.search(vector, top_k):
            text = payload.get("text") or ""
            if not text:
                continue
            contexts.append(text)
            source = payload.get("source") or ""
            if source and source not in sources:
                sources.append(source)
        return SearchResult(contexts=contexts, sources=sources)

    async def answer(self, question: str, found: SearchResult) -> Answer:
        text = await self._llm.complete(build_messages(question, found.contexts), max_tokens=1024, temperature=0.2)
        return Answer(answer=text, sources=found.sources, num_contexts=len(found.contexts))

    async def ask(self, question: str, top_k: int) -> Answer:
        """Search, then answer. If a provider is down or too slow, reply with the fallback instead of failing."""
        try:
            found = await self.search(question, top_k)
        except UpstreamUnavailable:
            return Answer(answer=FALLBACK_ANSWER, sources=[], num_contexts=0, degraded=True)
        try:
            return await self.answer(question, found)
        except UpstreamUnavailable:
            return Answer(
                answer=FALLBACK_ANSWER, sources=found.sources, num_contexts=len(found.contexts), degraded=True
            )
