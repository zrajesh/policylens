"""What each background job does with its event data. The Inngest workflows run these as durable
steps, and the in-process job simulator runs them directly, so both behave the same.

Every job is scoped to the user named in its event; an event without a valid owner is refused.
"""

import uuid
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from pydantic import BaseModel

from policylens.domain.errors import InvalidInput
from policylens.domain.models import Answer, ChunkedDocument, DocumentRef, IndexResult
from policylens.services.rag import RagService


class IngestRequest(BaseModel):
    pdf_path: str
    ref: DocumentRef


class QuestionRequest(BaseModel):
    question: str
    top_k: int
    user_id: uuid.UUID
    policy_id: uuid.UUID | None = None


def _uuid(data: Mapping[str, Any], name: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(data[name]))
    except (KeyError, ValueError):
        raise InvalidInput(f"The job has no valid {name}") from None


def ingest_request(data: Mapping[str, Any]) -> IngestRequest:
    pdf_path = str(data.get("pdf_path") or "")
    if not pdf_path:
        raise InvalidInput("The job has no file")
    ref = DocumentRef(
        user_id=_uuid(data, "user_id"),
        policy_id=_uuid(data, "policy_id"),
        document_id=_uuid(data, "document_id"),
        source=str(data.get("source_id") or "document.pdf"),
    )
    return IngestRequest(pdf_path=pdf_path, ref=ref)


def question_request(data: Mapping[str, Any]) -> QuestionRequest:
    policy_id = _uuid(data, "policy_id") if data.get("policy_id") else None
    return QuestionRequest(
        question=str(data.get("question") or ""),
        top_k=int(data.get("top_k", 5)),
        user_id=_uuid(data, "user_id"),
        policy_id=policy_id,
    )


OwnerCheck = Callable[[uuid.UUID], Awaitable[bool]]


async def keep_if_owner_exists(rag: RagService, is_live_owner: OwnerCheck, doc: ChunkedDocument) -> IndexResult:
    """Index the chunks, then drop them again if the owner's data was deleted meanwhile, so a purge that
    races an ingestion never leaves vectors behind."""
    result = await rag.index(doc)
    if not await is_live_owner(doc.ref.user_id):
        await rag.forget(doc.ref.user_id)
        return IndexResult(ingested=0)
    return result


async def run_ingest(rag: RagService, is_live_owner: OwnerCheck, data: Mapping[str, Any]) -> IndexResult:
    request = ingest_request(data)
    doc = await rag.load(request.pdf_path, request.ref)
    return await keep_if_owner_exists(rag, is_live_owner, doc)


async def run_question(rag: RagService, data: Mapping[str, Any]) -> Answer:
    request = question_request(data)
    return await rag.ask(request.question, request.top_k, user_id=request.user_id, policy_id=request.policy_id)
