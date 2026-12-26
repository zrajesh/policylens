"""Policies, documents and conversations in Postgres, always read through their owner.

Every getter takes the caller's user id and returns None for a row that belongs to someone else, the
same as for a row that does not exist, so no endpoint can tell the two apart.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from policylens.db.tables import Conversation, Document, Policy, User
from policylens.domain.errors import PolicyLimitReached, Unauthenticated
from policylens.domain.models import NewUpload, OwnedConversation, OwnedDocument, OwnedPolicy


def policy_limit_message(limit: int) -> str:
    return (
        f"You can keep up to {limit} policies at a time. "
        "To add another, delete your data in the Privacy center and start again."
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

    @asynccontextmanager
    async def add_policy_with_document(
        self, user_id: uuid.UUID, *, storage_key: str, sha256: str, limit: int
    ) -> AsyncIterator[NewUpload]:
        async with self._sessions.begin() as s:
            # The row lock serialises one user's uploads, so concurrent requests can't pass the cap together.
            owner = await s.scalar(select(User.id).where(User.id == user_id).with_for_update())
            if owner is None:
                raise Unauthenticated()
            count = await s.scalar(select(func.count()).select_from(Policy).where(Policy.user_id == user_id))
            if int(count or 0) >= limit:
                raise PolicyLimitReached(policy_limit_message(limit))
            policy_id = (await s.execute(insert(Policy).values(user_id=user_id).returning(Policy.id))).scalar_one()
            document_id = (
                await s.execute(
                    insert(Document)
                    .values(
                        user_id=user_id,
                        policy_id=policy_id,
                        kind="wording",
                        storage_key=storage_key,
                        sha256=sha256,
                        status="uploaded",
                    )
                    .returning(Document.id)
                )
            ).scalar_one()
            yield NewUpload(policy_id=policy_id, document_id=document_id)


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
