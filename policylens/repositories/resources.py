"""Policies, documents and conversations in Postgres, always read through their owner.

Every getter takes the caller's user id and returns None for a row that belongs to someone else, the
same as for a row that does not exist, so no endpoint can tell the two apart.
"""

import uuid
from typing import Any

from sqlalchemy import ColumnElement, delete, exists, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from policylens.db.tables import Conversation, Document, Message, Policy, User
from policylens.domain.errors import DuplicateDocument, NotFound, PolicyLimitReached, Unauthenticated
from policylens.domain.models import (
    Answer,
    IndexTarget,
    NewQuestion,
    NewUpload,
    OwnedConversation,
    OwnedDocument,
    OwnedPolicy,
    StoredQuestion,
)

# A failed ingestion does not hold a policy slot, and its file may be uploaded again.
FAILED = "failed"
DUPLICATE_MESSAGE = "You've already added this file. Ask about it on the Ask page, or add a different file."
CONVERSATION_NOT_FOUND = "We couldn't find that conversation."
# Policy status that follows each document status.
_POLICY_STATUS = {"indexing": "processing", "ready": "ready", "failed": "failed"}


def policy_limit_message(limit: int) -> str:
    return (
        f"You can keep up to {limit} policies at a time. "
        "To add another, delete your data in the Privacy center and start again."
    )


def counted_policies(user_id: uuid.UUID) -> ColumnElement[bool]:
    """The policies that count toward a session's cap: all but the failed ones."""
    return (Policy.user_id == user_id) & (Policy.status != FAILED)


async def _check_can_add(s: AsyncSession, user_id: uuid.UUID, sha256: str, limit: int) -> None:
    duplicate = exists().where(Document.user_id == user_id, Document.sha256 == sha256, Document.status != FAILED)
    if await s.scalar(select(duplicate)):
        raise DuplicateDocument(DUPLICATE_MESSAGE)
    count = await s.scalar(select(func.count()).select_from(Policy).where(counted_policies(user_id)))
    if int(count or 0) >= limit:
        raise PolicyLimitReached(policy_limit_message(limit))


class SqlPolicyRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def get_for_user(self, user_id: uuid.UUID, resource_id: uuid.UUID) -> OwnedPolicy | None:
        async with self._sessions() as s:
            row = (
                await s.execute(
                    select(Policy.id, Policy.user_id, Policy.status, Policy.created_at).where(
                        Policy.id == resource_id, Policy.user_id == user_id
                    )
                )
            ).one_or_none()
        return OwnedPolicy.model_validate(row, from_attributes=True) if row else None

    async def check_can_add(self, user_id: uuid.UUID, *, sha256: str, limit: int) -> None:
        async with self._sessions() as s:
            await _check_can_add(s, user_id, sha256, limit)

    async def add_policy_with_document(
        self, user_id: uuid.UUID, *, storage_key: str, sha256: str, filename: str, limit: int
    ) -> NewUpload:
        async with self._sessions.begin() as s:
            # The row lock serialises one user's uploads, so concurrent requests can't pass the cap together.
            owner = await s.scalar(select(User.id).where(User.id == user_id).with_for_update())
            if owner is None:
                raise Unauthenticated()
            await _check_can_add(s, user_id, sha256, limit)
            policy_id = (await s.execute(insert(Policy).values(user_id=user_id).returning(Policy.id))).scalar_one()
            document_id = (
                await s.execute(
                    insert(Document)
                    .values(
                        user_id=user_id,
                        policy_id=policy_id,
                        kind="wording",
                        storage_key=storage_key,
                        filename=filename,
                        sha256=sha256,
                        status="uploaded",
                    )
                    .returning(Document.id)
                )
            ).scalar_one()
        return NewUpload(policy_id=policy_id, document_id=document_id)

    async def remove_upload(self, user_id: uuid.UUID, policy_id: uuid.UUID) -> None:
        async with self._sessions.begin() as s:
            await s.execute(delete(Policy).where(Policy.id == policy_id, Policy.user_id == user_id))


class SqlDocumentRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def get_for_user(self, user_id: uuid.UUID, resource_id: uuid.UUID) -> OwnedDocument | None:
        columns = (
            Document.id,
            Document.user_id,
            Document.policy_id,
            Document.kind,
            Document.status,
            Document.created_at,
        )
        async with self._sessions() as s:
            row = (
                await s.execute(select(*columns).where(Document.id == resource_id, Document.user_id == user_id))
            ).one_or_none()
        return OwnedDocument.model_validate(row, from_attributes=True) if row else None

    async def index_target(self, user_id: uuid.UUID, document_id: uuid.UUID) -> IndexTarget | None:
        columns = (Document.user_id, Document.policy_id, Document.id, Document.storage_key, Document.filename)
        async with self._sessions() as s:
            row = (
                await s.execute(select(*columns).where(Document.id == document_id, Document.user_id == user_id))
            ).one_or_none()
        if row is None:
            return None
        return IndexTarget(
            user_id=row.user_id,
            policy_id=row.policy_id,
            document_id=row.id,
            storage_key=row.storage_key,
            filename=row.filename,
        )

    async def set_status(
        self, user_id: uuid.UUID, document_id: uuid.UUID, status: str, error: str | None = None
    ) -> None:
        async with self._sessions.begin() as s:
            policy_id = await s.scalar(
                update(Document)
                .where(Document.id == document_id, Document.user_id == user_id)
                .values(status=status, error=error)
                .returning(Document.policy_id)
            )
            if policy_id is not None and status in _POLICY_STATUS:
                await s.execute(
                    update(Policy)
                    .where(Policy.id == policy_id, Policy.user_id == user_id)
                    .values(status=_POLICY_STATUS[status])
                )


class SqlConversationRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def get_for_user(self, user_id: uuid.UUID, resource_id: uuid.UUID) -> OwnedConversation | None:
        columns = (
            Conversation.id,
            Conversation.user_id,
            Conversation.policy_id,
            Conversation.title,
            Conversation.created_at,
        )
        async with self._sessions() as s:
            row = (
                await s.execute(select(*columns).where(Conversation.id == resource_id, Conversation.user_id == user_id))
            ).one_or_none()
        return OwnedConversation.model_validate(row, from_attributes=True) if row else None

    async def add_question(self, user_id: uuid.UUID, conversation_id: uuid.UUID | None, question: str) -> NewQuestion:
        started = conversation_id is None
        async with self._sessions.begin() as s:
            if conversation_id is None:
                conversation_id = (
                    await s.execute(insert(Conversation).values(user_id=user_id).returning(Conversation.id))
                ).scalar_one()
            else:
                owned = await s.scalar(
                    select(Conversation.id).where(Conversation.id == conversation_id, Conversation.user_id == user_id)
                )
                if owned is None:
                    raise NotFound(CONVERSATION_NOT_FOUND)
            message_id = (
                await s.execute(
                    insert(Message)
                    .values(conversation_id=conversation_id, role="user", content=question)
                    .returning(Message.id)
                )
            ).scalar_one()
        return NewQuestion(conversation_id=conversation_id, message_id=message_id, started_conversation=started)

    async def remove_question(self, user_id: uuid.UUID, question: NewQuestion) -> None:
        async with self._sessions.begin() as s:
            owned = select(Conversation.id).where(
                Conversation.id == question.conversation_id, Conversation.user_id == user_id
            )
            if question.started_conversation:
                await s.execute(delete(Conversation).where(Conversation.id.in_(owned)))
            else:
                await s.execute(
                    delete(Message).where(Message.id == question.message_id, Message.conversation_id.in_(owned))
                )

    def _owned_message(self, user_id: uuid.UUID, message_id: uuid.UUID, role: str) -> Any:
        return (
            select(Message.id, Message.conversation_id, Message.content, Message.answer_json, Conversation.policy_id)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Message.id == message_id, Message.role == role, Conversation.user_id == user_id)
        )

    async def question(self, user_id: uuid.UUID, message_id: uuid.UUID) -> StoredQuestion | None:
        async with self._sessions() as s:
            row = (await s.execute(self._owned_message(user_id, message_id, "user"))).one_or_none()
        if row is None:
            return None
        return StoredQuestion(
            conversation_id=row.conversation_id, message_id=row.id, content=row.content, policy_id=row.policy_id
        )

    async def add_answer(self, user_id: uuid.UUID, question: StoredQuestion, answer: Answer) -> uuid.UUID | None:
        details = {
            "reply_to": str(question.message_id),
            "sources": answer.sources,
            "num_contexts": answer.num_contexts,
            "degraded": answer.degraded,
        }
        async with self._sessions.begin() as s:
            owned = await s.scalar(
                select(Conversation.id)
                .where(Conversation.id == question.conversation_id, Conversation.user_id == user_id)
                .with_for_update()
            )
            if owned is None:
                return None
            message_id: uuid.UUID = (
                await s.execute(
                    insert(Message)
                    .values(
                        conversation_id=question.conversation_id,
                        role="assistant",
                        content=answer.answer,
                        answer_json=details,
                    )
                    .returning(Message.id)
                )
            ).scalar_one()
        return message_id

    async def answer(self, user_id: uuid.UUID, message_id: uuid.UUID) -> Answer | None:
        async with self._sessions() as s:
            row = (await s.execute(self._owned_message(user_id, message_id, "assistant"))).one_or_none()
        if row is None:
            return None
        details = row.answer_json or {}
        return Answer(
            answer=row.content,
            sources=list(details.get("sources") or []),
            num_contexts=int(details.get("num_contexts") or 0),
            degraded=bool(details.get("degraded")),
        )
