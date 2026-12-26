"""Session and resource repositories on real Postgres: ownership is enforced in every query.

Each test runs inside a transaction that is rolled back (see conftest), except the concurrency test,
which needs separate connections and cleans up after itself.
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from policylens.db.tables import AnonSession, Conversation, Document, Policy, User
from policylens.domain.errors import PolicyLimitReached, Unauthenticated
from policylens.repositories.resources import (
    SqlConversationRepository,
    SqlDocumentRepository,
    SqlPolicyRepository,
)
from policylens.repositories.sessions import SqlSessionStore
from policylens.services.sessions import hash_token, new_token

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)


@pytest.fixture()
def db(conn: AsyncConnection) -> async_sessionmaker[AsyncSession]:
    # Repositories open their own sessions; bound to the test connection, each commit is a savepoint.
    return async_sessionmaker(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)


def key() -> str:
    return f"{uuid.uuid4().hex}.pdf"


async def test_create_makes_an_anonymous_user_and_its_session(db: async_sessionmaker[AsyncSession]) -> None:
    store = SqlSessionStore(db)
    token = new_token()
    session = await store.create(hash_token(token), NOW + timedelta(days=7))
    async with db() as s:
        user = await s.get(User, session.user_id)
        row = await s.get(AnonSession, session.id)
    assert user is not None and user.is_anonymous and user.email is None
    assert row is not None and row.token_hash == hash_token(token) and row.user_id == user.id
    assert session.created_at.tzinfo is not None
    assert await store.find_live(hash_token(token), NOW) == session


async def test_find_live_ignores_unknown_and_expired_sessions(db: async_sessionmaker[AsyncSession]) -> None:
    store = SqlSessionStore(db)
    token = new_token()
    session = await store.create(hash_token(token), NOW + timedelta(days=7))
    assert await store.find_live(hash_token(new_token()), NOW) is None
    assert await store.find_live(token, NOW) is None  # the raw token is never a key
    assert await store.find_live(hash_token(token), session.expires_at) is None
    assert await store.find_live(hash_token(token), session.expires_at - timedelta(seconds=1)) is not None


async def test_touch_records_last_seen(db: async_sessionmaker[AsyncSession]) -> None:
    store = SqlSessionStore(db)
    session = await store.create(hash_token(new_token()), NOW + timedelta(days=7))
    later = NOW + timedelta(hours=2)
    await store.touch(session.id, later)
    async with db() as s:
        assert (await s.get(AnonSession, session.id)).last_seen_at == later  # type: ignore[union-attr]


async def test_stale_users_are_anonymous_and_old_or_expired(db: async_sessionmaker[AsyncSession]) -> None:
    store = SqlSessionStore(db)
    fresh = await store.create(hash_token(new_token()), NOW + timedelta(days=7))
    old = await store.create(hash_token(new_token()), NOW + timedelta(days=7))
    expired = await store.create(hash_token(new_token()), NOW + timedelta(days=7))
    async with db.begin() as s:
        await s.execute(update(User).where(User.id == old.user_id).values(created_at=NOW - timedelta(days=8)))
        await s.execute(
            update(AnonSession)
            .where(AnonSession.id == expired.id)
            .values(created_at=NOW - timedelta(days=2), expires_at=NOW - timedelta(minutes=1))
        )
        account = (
            await s.execute(
                insert(User)
                .values(email="old-account@example.test", created_at=NOW - timedelta(days=30))
                .returning(User.id)
            )
        ).scalar_one()
    stale = await store.stale_users(NOW - timedelta(days=7), NOW, limit=1000)
    assert old.user_id in stale and expired.user_id in stale
    assert fresh.user_id not in stale
    assert account not in stale, "accounts are never swept as anonymous sessions"


async def test_delete_user_cascades_and_never_touches_accounts(db: async_sessionmaker[AsyncSession]) -> None:
    store = SqlSessionStore(db)
    policies = SqlPolicyRepository(db)
    session = await store.create(hash_token(new_token()), NOW + timedelta(days=7))
    async with policies.add_policy_with_document(session.user_id, storage_key=key(), sha256="a" * 64, limit=3):
        pass
    async with db.begin() as s:
        await s.execute(insert(Conversation).values(user_id=session.user_id))
        account = (await s.execute(insert(User).values(email="keep@example.test").returning(User.id))).scalar_one()
    assert len(await store.storage_keys(session.user_id)) == 1
    assert await store.session_ids(session.user_id) == [session.id]

    await store.delete_user(session.user_id)
    await store.delete_user(session.user_id)  # idempotent
    await store.delete_user(account)  # refused silently: not anonymous

    assert not await store.user_exists(session.user_id)
    assert await store.user_exists(account)
    async with db() as s:
        for table in (Policy, Document, Conversation, AnonSession):
            rows = (await s.execute(select(table).where(table.user_id == session.user_id))).all()
            assert rows == [], table.__tablename__
    assert await store.storage_keys(session.user_id) == []


async def test_upload_rows_are_owned_and_capped(db: async_sessionmaker[AsyncSession]) -> None:
    store = SqlSessionStore(db)
    policies = SqlPolicyRepository(db)
    session = await store.create(hash_token(new_token()), NOW + timedelta(days=7))
    created = []
    for _ in range(3):
        async with policies.add_policy_with_document(session.user_id, storage_key=key(), sha256="b" * 64, limit=3) as c:
            created.append(c)
    with pytest.raises(PolicyLimitReached, match="up to 3 policies"):
        async with policies.add_policy_with_document(session.user_id, storage_key=key(), sha256="b" * 64, limit=3):
            pass
    assert await store.policy_count(session.user_id) == 3
    async with db() as s:
        doc = await s.get(Document, created[0].document_id)
    assert doc is not None
    assert (doc.user_id, doc.policy_id, doc.kind, doc.status) == (
        session.user_id,
        created[0].policy_id,
        "wording",
        "uploaded",
    )


async def test_upload_rows_roll_back_when_the_block_fails(db: async_sessionmaker[AsyncSession]) -> None:
    store = SqlSessionStore(db)
    policies = SqlPolicyRepository(db)
    session = await store.create(hash_token(new_token()), NOW + timedelta(days=7))
    with pytest.raises(RuntimeError):
        async with policies.add_policy_with_document(session.user_id, storage_key=key(), sha256="c" * 64, limit=3):
            raise RuntimeError("queue down")
    assert await store.policy_count(session.user_id) == 0
    assert await store.storage_keys(session.user_id) == []


async def test_upload_for_a_deleted_user_is_unauthenticated(db: async_sessionmaker[AsyncSession]) -> None:
    with pytest.raises(Unauthenticated):
        async with SqlPolicyRepository(db).add_policy_with_document(
            uuid.uuid4(), storage_key=key(), sha256="d" * 64, limit=3
        ):
            pass


async def test_session_b_reads_nothing_of_session_a(db: async_sessionmaker[AsyncSession]) -> None:
    store = SqlSessionStore(db)
    a = await store.create(hash_token(new_token()), NOW + timedelta(days=7))
    b = await store.create(hash_token(new_token()), NOW + timedelta(days=7))
    async with SqlPolicyRepository(db).add_policy_with_document(
        a.user_id, storage_key=key(), sha256="e" * 64, limit=3
    ) as up:
        pass
    async with db.begin() as s:
        conversation = (
            await s.execute(
                insert(Conversation).values(user_id=a.user_id, policy_id=up.policy_id).returning(Conversation.id)
            )
        ).scalar_one()
    readers = {
        "policy": (SqlPolicyRepository(db), up.policy_id),
        "document": (SqlDocumentRepository(db), up.document_id),
        "conversation": (SqlConversationRepository(db), conversation),
    }
    for name, (reader, resource_id) in readers.items():
        mine = await reader.get_for_user(a.user_id, resource_id)  # type: ignore[attr-defined]
        assert mine is not None and mine.id == resource_id and mine.user_id == a.user_id, name
        assert await reader.get_for_user(b.user_id, resource_id) is None, name  # type: ignore[attr-defined]
        assert await reader.get_for_user(a.user_id, uuid.uuid4()) is None, name  # type: ignore[attr-defined]
        assert await reader.get_for_user(uuid.uuid4(), resource_id) is None, name  # type: ignore[attr-defined]
    # Ids of one kind never resolve as another kind.
    assert await SqlPolicyRepository(db).get_for_user(a.user_id, up.document_id) is None
    assert await SqlDocumentRepository(db).get_for_user(a.user_id, up.policy_id) is None


async def test_rows_can_not_be_moved_to_another_session(
    conn: AsyncConnection, db: async_sessionmaker[AsyncSession]
) -> None:
    store = SqlSessionStore(db)
    a = await store.create(hash_token(new_token()), NOW + timedelta(days=7))
    b = await store.create(hash_token(new_token()), NOW + timedelta(days=7))
    async with SqlPolicyRepository(db).add_policy_with_document(
        a.user_id, storage_key=key(), sha256="f" * 64, limit=3
    ) as up:
        pass
    for statement in (
        update(AnonSession).where(AnonSession.id == a.id).values(user_id=b.user_id),
        update(Policy).where(Policy.id == up.policy_id).values(user_id=b.user_id),
        update(Document).where(Document.id == up.document_id).values(user_id=b.user_id),
    ):
        with pytest.raises(DBAPIError, match="cannot be changed"):
            async with conn.begin_nested():
                await conn.execute(statement)


@pytest.mark.parametrize(
    "values",
    [
        {"token_hash": "not-hex"},
        {"token_hash": "A" * 64},
        {"expires_at": NOW - timedelta(days=1)},
    ],
    ids=["token-not-hex", "token-uppercase", "expires-before-created"],
)
async def test_session_rows_are_checked_by_the_database(conn: AsyncConnection, values: dict[str, object]) -> None:
    user = (await conn.execute(insert(User).values(is_anonymous=True).returning(User.id))).scalar_one()
    row = {"user_id": user, "token_hash": "0" * 64, "expires_at": NOW + timedelta(days=7)} | values
    with pytest.raises(IntegrityError):
        async with conn.begin_nested():
            await conn.execute(insert(AnonSession).values(**row))


async def test_one_session_per_anonymous_user_and_unique_tokens(conn: AsyncConnection) -> None:
    user = (await conn.execute(insert(User).values(is_anonymous=True).returning(User.id))).scalar_one()
    other = (await conn.execute(insert(User).values(is_anonymous=True).returning(User.id))).scalar_one()
    await conn.execute(
        insert(AnonSession).values(user_id=user, token_hash="1" * 64, expires_at=NOW + timedelta(days=7))
    )
    for row in ({"user_id": user, "token_hash": "2" * 64}, {"user_id": other, "token_hash": "1" * 64}):
        with pytest.raises(IntegrityError):
            async with conn.begin_nested():
                await conn.execute(insert(AnonSession).values(**row, expires_at=NOW + timedelta(days=7)))


async def test_only_anonymous_users_may_have_no_email(conn: AsyncConnection) -> None:
    await conn.execute(insert(User).values(is_anonymous=True))
    with pytest.raises(IntegrityError):
        async with conn.begin_nested():
            await conn.execute(insert(User).values(is_anonymous=False))


async def test_concurrent_uploads_never_pass_the_cap(migrated_db_url: str) -> None:
    engine = create_async_engine(migrated_db_url, poolclass=NullPool)
    db = async_sessionmaker(engine, expire_on_commit=False)
    store, policies = SqlSessionStore(db), SqlPolicyRepository(db)
    session = await store.create(hash_token(new_token()), NOW + timedelta(days=7))

    async def upload() -> bool:
        try:
            async with policies.add_policy_with_document(session.user_id, storage_key=key(), sha256="9" * 64, limit=3):
                await asyncio.sleep(0.05)  # hold the lock while others queue up behind it
            return True
        except PolicyLimitReached:
            return False

    try:
        results = await asyncio.gather(*(upload() for _ in range(8)))
        assert sorted(results) == [False] * 5 + [True] * 3
        assert await store.policy_count(session.user_id) == 3
    finally:
        async with db.begin() as s:
            await s.execute(delete(User).where(User.id == session.user_id))
        await engine.dispose()
