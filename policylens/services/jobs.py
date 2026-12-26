"""What each background job does. The Inngest workflows run these as durable steps, and the in-process
job runner runs them directly, so both behave the same.

Jobs receive and return only ids, counts and statuses. Inngest keeps event data and step and run
outputs in its own history, out of reach of "Delete my data" and the 7-day sweep, so document text,
file names, questions and answers never go there: jobs read them from Postgres and object storage,
and write their results back to Postgres, all owned by the session's user.
"""

import hashlib
import logging
import uuid
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from policylens.domain.errors import IngestionFailed, InvalidInput
from policylens.domain.models import AnswerRef, DocumentRef, IndexResult
from policylens.domain.ports import ConversationStore, DocumentIndexStore, ObjectStorage
from policylens.services.rag import RagService

log = logging.getLogger("policylens.jobs")

UNREADABLE = "We couldn't read this file. It may be scanned at low quality. Try a clearer copy."
MAX_TOP_K = 20


class IngestRequest(BaseModel):
    user_id: uuid.UUID
    policy_id: uuid.UUID
    document_id: uuid.UUID


class QuestionRequest(BaseModel):
    user_id: uuid.UUID
    message_id: uuid.UUID
    top_k: int = 5


def _uuid(data: Mapping[str, Any], name: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(data[name]))
    except (KeyError, ValueError):
        raise InvalidInput(f"The job has no valid {name}") from None


def ingest_request(data: Mapping[str, Any]) -> IngestRequest:
    return IngestRequest(
        user_id=_uuid(data, "user_id"), policy_id=_uuid(data, "policy_id"), document_id=_uuid(data, "document_id")
    )


def question_request(data: Mapping[str, Any]) -> QuestionRequest:
    try:
        top_k = min(max(int(data.get("top_k", 5)), 1), MAX_TOP_K)
    except (TypeError, ValueError):
        raise InvalidInput("The job has no valid top_k") from None
    return QuestionRequest(user_id=_uuid(data, "user_id"), message_id=_uuid(data, "message_id"), top_k=top_k)


class JobRunner:
    def __init__(
        self,
        rag: RagService,
        documents: DocumentIndexStore,
        conversations: ConversationStore,
        storage: ObjectStorage,
    ) -> None:
        self._rag = rag
        self._documents = documents
        self._conversations = conversations
        self._storage = storage

    async def index(self, data: Mapping[str, Any]) -> IndexResult:
        """Load, chunk, embed and upsert one document, keeping its status on the row. Returns a count."""
        request = ingest_request(data)
        target = await self._documents.index_target(request.user_id, request.document_id)
        if target is None or target.policy_id != request.policy_id:
            return IndexResult(ingested=0)  # deleted meanwhile (or not this user's): nothing to do
        await self._documents.set_status(request.user_id, request.document_id, "indexing")
        ref = DocumentRef(
            user_id=target.user_id,
            policy_id=target.policy_id,
            document_id=target.document_id,
            source=target.filename or "document.pdf",
        )
        try:
            content = await self._storage.get(target.storage_key)
            if target.sha256 is not None and hashlib.sha256(content).hexdigest() != target.sha256:
                raise IngestionFailed("stored file does not match its checked hash")
            doc = await self._rag.load(content, ref)
            if not doc.chunks:
                raise IngestionFailed(UNREADABLE)
            result = await self._rag.index(doc)
        except Exception as exc:
            log.warning(
                "indexing failed", extra={"document_id": str(ref.document_id), "error_type": type(exc).__name__}
            )
            await self._documents.set_status(request.user_id, request.document_id, "failed", UNREADABLE)
            raise IngestionFailed(UNREADABLE) from None
        # If the data was deleted while we indexed, drop the chunks again so no vectors outlive it.
        if await self._documents.index_target(request.user_id, request.document_id) is None:
            await self._rag.forget_document(ref.user_id, ref.document_id)
            return IndexResult(ingested=0)
        await self._documents.set_status(request.user_id, request.document_id, "ready")
        return result

    async def answer(self, data: Mapping[str, Any]) -> AnswerRef:
        """Answer a stored question from the user's own chunks and store the answer. Returns its id."""
        request = question_request(data)
        question = await self._conversations.question(request.user_id, request.message_id)
        if question is None:
            return AnswerRef(message_id=None)  # deleted meanwhile
        answer = await self._rag.ask(
            question.content, request.top_k, user_id=request.user_id, policy_id=question.policy_id
        )
        return AnswerRef(message_id=await self._conversations.add_answer(request.user_id, question, answer))
