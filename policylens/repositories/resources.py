"""Policies, documents and conversations in Postgres, always read through their owner.

Every getter takes the caller's user id and returns None for a row that belongs to someone else, the
same as for a row that does not exist, so no endpoint can tell the two apart.
"""

import uuid
from typing import Any

from sqlalchemy import ColumnElement, delete, exists, func, insert, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from policylens.db.tables import AuditLog, Conversation, Document, Message, Policy, User
from policylens.domain.errors import DuplicateDocument, NotFound, PolicyLimitReached, Unauthenticated
from policylens.domain.models import (
    Answer,
    IndexTarget,
    NewQuestion,
    NewUpload,
    OwnedConversation,
    OwnedDocument,
    OwnedPolicy,
    PageKey,
    PolicyView,
    StoredFile,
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
    await _check_cap(s, user_id, limit)


_POLICY_VIEW = (
    Policy.id,
    Policy.name,
    Policy.status,
    Policy.insurer,
    Policy.plan_name,
    Policy.created_at,
    Policy.updated_at,
)


def _view(row: Any) -> PolicyView:
    return PolicyView.model_validate(row, from_attributes=True)


async def _audit(
    s: AsyncSession, user_id: uuid.UUID, action: str, policy_id: uuid.UUID, request_id: str | None
) -> None:
    # Ids only: the audit trail outlives the session, so it never holds a name or any content.
    await s.execute(
        insert(AuditLog).values(
            actor_id=user_id, action=action, resource_type="policy", resource_id=str(policy_id), request_id=request_id
        )
    )


async def _lock_owner(s: AsyncSession, user_id: uuid.UUID) -> None:
    # The row lock serialises one user's additions, so concurrent requests can't pass the cap together.
    if await s.scalar(select(User.id).where(User.id == user_id).with_for_update()) is None:
        raise Unauthenticated()


async def _check_cap(s: AsyncSession, user_id: uuid.UUID, limit: int) -> None:
    count = await s.scalar(select(func.count()).select_from(Policy).where(counted_policies(user_id)))
    if int(count or 0) >= limit:
        raise PolicyLimitReached(policy_limit_message(limit))


class SqlPolicyLibrary:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def create(self, user_id: uuid.UUID, *, name: str, limit: int, request_id: str | None) -> PolicyView:
        async with self._sessions.begin() as s:
            await _lock_owner(s, user_id)
            await _check_cap(s, user_id, limit)
            row = (await s.execute(insert(Policy).values(user_id=user_id, name=name).returning(*_POLICY_VIEW))).one()
            await _audit(s, user_id, "policy.create", row.id, request_id)
        return _view(row)

    async def page(self, user_id: uuid.UUID, *, after: PageKey | None, size: int) -> list[PolicyView]:
        query = select(*_POLICY_VIEW).where(Policy.user_id == user_id)
        if after is not None:
            query = query.where(tuple_(Policy.created_at, Policy.id) < tuple_(after.created_at, after.id))
        query = query.order_by(Policy.created_at.desc(), Policy.id.desc()).limit(size)
        async with self._sessions() as s:
            rows = (await s.execute(query)).all()
        return [_view(row) for row in rows]

    async def get(self, user_id: uuid.UUID, policy_id: uuid.UUID) -> PolicyView | None:
        async with self._sessions() as s:
            row = (
                await s.execute(select(*_POLICY_VIEW).where(Policy.id == policy_id, Policy.user_id == user_id))
            ).one_or_none()
        return _view(row) if row else None

    async def rename(
        self, user_id: uuid.UUID, policy_id: uuid.UUID, *, name: str, request_id: str | None
    ) -> PolicyView | None:
        async with self._sessions.begin() as s:
            row = (
                await s.execute(
                    update(Policy)
                    .where(Policy.id == policy_id, Policy.user_id == user_id)
                    .values(name=name)
                    .returning(*_POLICY_VIEW)
                )
            ).one_or_none()
            if row is None:
                return None
            await _audit(s, user_id, "policy.rename", policy_id, request_id)
        return _view(row)

    async def files(self, user_id: uuid.UUID, policy_id: uuid.UUID) -> list[StoredFile] | None:
        async with self._sessions() as s:
            owned = await s.scalar(select(Policy.id).where(Policy.id == policy_id, Policy.user_id == user_id))
            if owned is None:
                return None
            rows = (
                await s.execute(
                    select(Document.id, Document.storage_key).where(
                        Document.policy_id == policy_id, Document.user_id == user_id
                    )
                )
            ).all()
        return [StoredFile(document_id=row.id, storage_key=row.storage_key) for row in rows]

    async def delete(self, user_id: uuid.UUID, policy_id: uuid.UUID, *, request_id: str | None) -> bool:
        async with self._sessions.begin() as s:
            owned_policy = await s.scalar(
                select(Policy.id).where(Policy.id == policy_id, Policy.user_id == user_id).with_for_update()
            )
            if owned_policy is None:
                return False
            # Nothing built from the policy stays readable. Its own conversations go first (their messages
            # cascade): once the policy row is gone the foreign key would set their policy_id to null.
            await s.execute(
                delete(Conversation).where(Conversation.policy_id == policy_id, Conversation.user_id == user_id)
            )
            await _delete_answers_citing(s, user_id, policy_id)
            await s.execute(delete(Policy).where(Policy.id == policy_id, Policy.user_id == user_id))
            await _audit(s, user_id, "policy.delete", policy_id, request_id)
        return True


async def _delete_answers_citing(s: AsyncSession, user_id: uuid.UUID, policy_id: uuid.UUID) -> None:
    """Delete the user's answers that drew on the policy, and the questions they replied to."""
    owned = select(Conversation.id).where(Conversation.user_id == user_id)
    replied_to = (
        await s.execute(
            delete(Message)
            .where(
                Message.conversation_id.in_(owned),
                Message.role == "assistant",
                Message.answer_json["policy_ids"].contains([str(policy_id)]),
            )
            .returning(Message.answer_json["reply_to"].astext)
        )
    ).scalars()
    questions = [uuid.UUID(q) for q in replied_to if q]
    if questions:
        await s.execute(
            delete(Message).where(Message.id.in_(questions), Message.conversation_id.in_(owned), Message.role == "user")
        )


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
        self,
        user_id: uuid.UUID,
        *,
        storage_key: str,
        sha256: str,
        filename: str,
        limit: int,
        name: str | None = None,
        request_id: str | None = None,
    ) -> NewUpload:
        async with self._sessions.begin() as s:
            await _lock_owner(s, user_id)
            await _check_can_add(s, user_id, sha256, limit)
            policy_id = (
                await s.execute(
                    insert(Policy).values(user_id=user_id, **({"name": name} if name else {})).returning(Policy.id)
                )
            ).scalar_one()
            await _audit(s, user_id, "policy.create", policy_id, request_id)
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
        """Undo the upload as if it never happened, its policy.create audit entry included."""
        async with self._sessions.begin() as s:
            removed = await s.scalar(
                delete(Policy).where(Policy.id == policy_id, Policy.user_id == user_id).returning(Policy.id)
            )
            if removed is not None:
                await s.execute(
                    delete(AuditLog).where(
                        AuditLog.actor_id == user_id,
                        AuditLog.resource_type == "policy",
                        AuditLog.resource_id == str(policy_id),
                    )
                )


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
            "policy_ids": [str(p) for p in answer.policy_ids],
        }
        async with self._sessions.begin() as s:
            owned = await s.scalar(
                select(Conversation.id)
                .where(Conversation.id == question.conversation_id, Conversation.user_id == user_id)
                .with_for_update()
            )
            if owned is None:
                return None
            # An answer drawn from a policy deleted meanwhile is dropped. The share lock orders this with
            # a delete, which locks the policy for update: whichever runs second sees the other's result.
            if answer.policy_ids:
                live = (
                    await s.scalars(
                        select(Policy.id)
                        .where(Policy.id.in_(answer.policy_ids), Policy.user_id == user_id)
                        .with_for_update(read=True)
                    )
                ).all()
                if len(set(live)) < len(set(answer.policy_ids)):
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
            policy_ids=[uuid.UUID(p) for p in details.get("policy_ids") or []],
        )
