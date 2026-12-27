"""The ingestion pipeline (feature 1.10): scan, parse, structure, contextualize, embed and index.

Idempotent: chunk ids are derived from the document and the chunk's position, and the document's old
chunks are deleted before the new ones are written, so running it again for the same file leaves exactly
one copy of each chunk. Every point carries its owner (user, policy, document) and where it came from.
"""

import hashlib
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from policylens.domain.errors import IngestionFailed, ServiceError
from policylens.domain.models import DocumentRef
from policylens.domain.ports import Embedder, MalwareScanner, Parser, VectorStore
from policylens.services.structure import Chunk, Structure, structure

log = logging.getLogger("policylens.ingestion")

SCANNING, PARSING, INDEXING = "scanning", "parsing", "indexing"
EMBED_BATCH = 64

UNSAFE = "unsafe"
PARSE_FAILED = "parse_failed"
UNREADABLE = "unreadable"
INDEX_FAILED = "index_failed"
REASONS = (UNSAFE, PARSE_FAILED, UNREADABLE, INDEX_FAILED)

# What the owner sees for each reason. Plain words, no document content.
MESSAGES = {
    UNSAFE: "This file was flagged by our virus scan, so we won't read it. Add a clean copy of the policy.",
    PARSE_FAILED: "We couldn't read this file right now. Try again in a few minutes.",
    UNREADABLE: "We couldn't read this file. It may be scanned at low quality. Try a clearer copy.",
    INDEX_FAILED: "We read this file but couldn't finish preparing it. Try again in a few minutes.",
}


def failure(reason: str) -> IngestionFailed:
    return IngestionFailed(MESSAGES[reason], reason)


def chunk_point_id(document_id: uuid.UUID, position: int) -> str:
    """Stable per document and position: re-ingesting overwrites the document's own chunks only."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"document:{document_id}:chunk:{position}"))


@dataclass(frozen=True)
class Ingested:
    """What a reading produced. Stays in the worker: jobs return only the chunk count."""

    chunks: int
    pages: int
    structure: Structure


def payload(chunk: Chunk, ref: DocumentRef, version: int) -> dict[str, Any]:
    return {
        "user_id": str(ref.user_id),
        "policy_id": str(ref.policy_id),
        "document_id": str(ref.document_id),
        "version": version,
        "source": ref.source,
        "section": chunk.section,
        "clause_id": chunk.clause_id,
        "clause_ids": chunk.clause_ids,
        "pages": chunk.pages,
        "page_start": chunk.page_start,
        "page_end": chunk.page_end,
        "page_breaks": [list(b) for b in chunk.page_breaks],
        "position": chunk.position,
        "tokens": chunk.tokens,
        "chunk_hash": hashlib.sha256(chunk.text.encode()).hexdigest(),
        "context": chunk.context,
        "terms": chunk.terms,
        "text": chunk.text,
    }


Progress = Callable[[str], Awaitable[None]]


class Ingestor:
    def __init__(self, scanner: MalwareScanner, parser: Parser, embedder: Embedder, store: VectorStore) -> None:
        """`embedder` is the background-budget embedder: whole documents, not single questions."""
        self._scanner = scanner
        self._parser = parser
        self._embedder = embedder
        self._store = store

    async def ingest(self, content: bytes, ref: DocumentRef, *, version: int, progress: Progress) -> Ingested:
        """Raises IngestionFailed with a reason; on failure no chunk of this document is left behind."""
        await progress(SCANNING)
        try:
            scan = await self._scanner.scan(content, ref.source)
        except ServiceError:
            raise failure(PARSE_FAILED) from None
        if not scan.clean:
            log.warning("file flagged by malware scan", extra={"document_id": str(ref.document_id)})
            raise failure(UNSAFE)

        await progress(PARSING)
        try:
            parsed = await self._parser.parse(content, ref.source)
        except ServiceError as exc:
            # A file the parser can't open is unreadable; a parser that is down may work next time.
            reason = UNREADABLE if exc.code == "bad_request" else PARSE_FAILED
            raise failure(reason) from None
        structured = structure(parsed.pages, ref.source)
        chunks = structured.chunks
        if not chunks:
            raise failure(UNREADABLE)

        await progress(INDEXING)
        try:
            vectors: list[list[float]] = []
            for start in range(0, len(chunks), EMBED_BATCH):
                batch = chunks[start : start + EMBED_BATCH]
                vectors += await self._embedder.embed([c.embedding_text() for c in batch])
            if len(vectors) != len(chunks):
                raise IngestionFailed(MESSAGES[INDEX_FAILED], INDEX_FAILED)
            await self._store.delete_for_document(ref.user_id, ref.document_id)
            await self._store.upsert(
                [chunk_point_id(ref.document_id, c.position) for c in chunks],
                vectors,
                [payload(c, ref, version) for c in chunks],
            )
        except Exception as exc:
            log.warning(
                "indexing failed", extra={"document_id": str(ref.document_id), "error_type": type(exc).__name__}
            )
            await self.forget(ref)
            raise failure(INDEX_FAILED) from None
        return Ingested(chunks=len(chunks), pages=len(parsed.pages), structure=structured)

    async def forget(self, ref: DocumentRef) -> None:
        """Best effort: drop the document's chunks (a failed or deleted document keeps none)."""
        try:
            await self._store.delete_for_document(ref.user_id, ref.document_id)
        except Exception as exc:
            log.warning(
                "could not drop chunks", extra={"document_id": str(ref.document_id), "error_type": type(exc).__name__}
            )
