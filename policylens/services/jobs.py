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
from policylens.domain.ports import ConversationStore, DocumentIndexStore, ObjectStorage, PolicyFieldStore
from policylens.services.ingestion import INDEX_FAILED, PARSE_FAILED, Ingestor, failure
from policylens.services.rag import RagService
from policylens.services.summary import stored, summarize

log = logging.getLogger("policylens.jobs")

MAX_TOP_K = 20
FAILED = "failed"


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
        ingestor: Ingestor,
        documents: DocumentIndexStore,
        conversations: ConversationStore,
        storage: ObjectStorage,
        summaries: PolicyFieldStore,
    ) -> None:
        self._rag = rag
        self._ingestor = ingestor
        self._documents = documents
        self._conversations = conversations
        self._storage = storage
        self._summaries = summaries

    async def index(self, data: Mapping[str, Any]) -> IndexResult:
        """Run the ingestion pipeline for one document, keeping its status (scanning, parsing, indexing,
        ready or failed with a reason) on the row. Returns a count only."""
        request = ingest_request(data)
        user_id, document_id = request.user_id, request.document_id
        target = await self._documents.index_target(user_id, document_id)
        if target is None or target.policy_id != request.policy_id:
            return IndexResult(ingested=0)  # deleted meanwhile (or not this user's): nothing to do
        if target.status == FAILED:
            return IndexResult(ingested=0)  # a repeated event: only Retry reads a failed document again
        ref = DocumentRef(
            user_id=target.user_id,
            policy_id=target.policy_id,
            document_id=target.document_id,
            source=target.filename or "document.pdf",
        )

        async def progress(status: str) -> None:
            await self._documents.set_status(user_id, document_id, status)

        try:
            try:
                content = await self._storage.get(target.storage_key)
            except Exception as exc:
                log.warning(
                    "could not read the stored file",
                    extra={"document_id": str(document_id), "error_type": type(exc).__name__},
                )
                raise failure(PARSE_FAILED) from None
            if target.sha256 is not None and hashlib.sha256(content).hexdigest() != target.sha256:
                log.warning("stored file does not match its checked hash", extra={"document_id": str(document_id)})
                raise failure(PARSE_FAILED)
            result = await self._ingestor.ingest(content, ref, version=target.version, progress=progress)
            # The summary card is read from the same structure, and stored before the document is ready.
            fields = stored(summarize(result.structure), document_id)
            await self._summaries.replace(user_id, target.policy_id, document_id, target.version, fields)
        except IngestionFailed as exc:
            await self._documents.set_status(user_id, document_id, FAILED, exc.message, reason=exc.reason)
            raise
        except Exception as exc:
            log.warning("ingestion failed", extra={"document_id": str(document_id), "error_type": type(exc).__name__})
            await self._ingestor.forget(ref)
            failed = failure(INDEX_FAILED)
            await self._documents.set_status(user_id, document_id, FAILED, failed.message, reason=failed.reason)
            raise failed from None
        # If the data was deleted while we indexed, drop the chunks again so no vectors outlive it.
        if await self._documents.index_target(user_id, document_id) is None:
            await self._ingestor.forget(ref)
            return IndexResult(ingested=0)
        await self._documents.set_status(user_id, document_id, "ready", pages=result.pages)
        return IndexResult(ingested=result.chunks)

    async def abandon(self, data: Mapping[str, Any]) -> None:
        """A run that ended without finishing (timed out or crashed): mark its document failed, so its
        owner sees why and can retry, unless it got to ready or failed on its own."""
        request = ingest_request(data)
        target = await self._documents.index_target(request.user_id, request.document_id)
        if target is None or target.status in (FAILED, "ready"):
            return
        failed = failure(PARSE_FAILED)
        await self._documents.set_status(
            request.user_id, request.document_id, FAILED, failed.message, reason=failed.reason
        )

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
