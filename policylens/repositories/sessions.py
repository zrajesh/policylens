"""Anonymous sessions and their users in Postgres. Only the sha256 of a session token is ever stored."""

import uuid
from datetime import datetime

from sqlalchemy import delete, exists, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from policylens.db.tables import AnonSession, Document, Policy, User
from policylens.domain.models import AnonymousSession
from policylens.repositories.resources import counted_policies

_COLUMNS = (AnonSession.id, AnonSession.user_id, AnonSession.created_at, AnonSession.expires_at)


class SqlSessionStore:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def create(self, token_hash: str, expires_at: datetime) -> AnonymousSession:
        async with self._sessions.begin() as s:
            user_id = (await s.execute(insert(User).values(is_anonymous=True).returning(User.id))).scalar_one()
            row = (
                await s.execute(
                    insert(AnonSession)
                    .values(user_id=user_id, token_hash=token_hash, expires_at=expires_at)
                    .returning(*_COLUMNS)
                )
            ).one()
        return AnonymousSession(id=row.id, user_id=row.user_id, created_at=row.created_at, expires_at=row.expires_at)

    async def find_live(self, token_hash: str, now: datetime) -> AnonymousSession | None:
        async with self._sessions() as s:
            row = (
                await s.execute(
                    select(*_COLUMNS).where(AnonSession.token_hash == token_hash, AnonSession.expires_at > now)
                )
            ).one_or_none()
        if row is None:
            return None
        return AnonymousSession(id=row.id, user_id=row.user_id, created_at=row.created_at, expires_at=row.expires_at)

    async def touch(self, session_id: uuid.UUID, now: datetime) -> None:
        async with self._sessions.begin() as s:
            await s.execute(update(AnonSession).where(AnonSession.id == session_id).values(last_seen_at=now))

    async def policy_count(self, user_id: uuid.UUID) -> int:
        async with self._sessions() as s:
            count = await s.scalar(select(func.count()).select_from(Policy).where(counted_policies(user_id)))
        return int(count or 0)

    async def user_exists(self, user_id: uuid.UUID) -> bool:
        async with self._sessions() as s:
            return bool(await s.scalar(select(exists().where(User.id == user_id))))

    async def session_ids(self, user_id: uuid.UUID) -> list[uuid.UUID]:
        async with self._sessions() as s:
            return list((await s.scalars(select(AnonSession.id).where(AnonSession.user_id == user_id))).all())

    async def storage_keys(self, user_id: uuid.UUID) -> list[str]:
        async with self._sessions() as s:
            return list((await s.scalars(select(Document.storage_key).where(Document.user_id == user_id))).all())

    async def stale_users(self, created_before: datetime, now: datetime, limit: int) -> list[uuid.UUID]:
        expired = exists().where(AnonSession.user_id == User.id, AnonSession.expires_at <= now)
        query = (
            select(User.id)
            .where(User.is_anonymous, (User.created_at < created_before) | expired)
            .order_by(User.created_at)
            .limit(limit)
        )
        async with self._sessions() as s:
            return list((await s.scalars(query)).all())

    async def delete_user(self, user_id: uuid.UUID) -> None:
        # Only anonymous users are ever deleted here; accounts (v2) have their own deletion flow.
        async with self._sessions.begin() as s:
            await s.execute(delete(User).where(User.id == user_id, User.is_anonymous))
