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

from policylens.db.tables import AnonSession, Conversation, Document, Message, Policy, User
from policylens.domain.errors import DuplicateDocument, NotFound, PolicyLimitReached, Unauthenticated
from policylens.domain.models import Answer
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


def sha() -> str:
    return uuid.uuid4().hex * 2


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
    await policies.add_policy_with_document(session.user_id, storage_key=key(), sha256=sha(), filename="p.pdf", limit=3)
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
        created.append(
            await policies.add_policy_with_document(
                session.user_id, storage_key=key(), sha256=sha(), filename="p.pdf", limit=3
            )
        )
    with pytest.raises(PolicyLimitReached, match="up to 3 policies"):
        await policies.check_can_add(session.user_id, sha256=sha(), limit=3)
    with pytest.raises(PolicyLimitReached, match="up to 3 policies"):
        await policies.add_policy_with_document(
            session.user_id, storage_key=key(), sha256=sha(), filename="p.pdf", limit=3
        )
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


async def test_an_upload_that_could_not_be_queued_is_removed(db: async_sessionmaker[AsyncSession]) -> None:
    store = SqlSessionStore(db)
    policies = SqlPolicyRepository(db)
    session = await store.create(hash_token(new_token()), NOW + timedelta(days=7))
    up = await policies.add_policy_with_document(
        session.user_id, storage_key=key(), sha256=sha(), filename="p.pdf", limit=3
    )
    await policies.remove_upload(uuid.uuid4(), up.policy_id)  # someone else can't remove it
    assert await store.policy_count(session.user_id) == 1
    await policies.remove_upload(session.user_id, up.policy_id)
    assert await store.policy_count(session.user_id) == 0
    assert await store.storage_keys(session.user_id) == []


async def test_upload_for_a_deleted_user_is_unauthenticated(db: async_sessionmaker[AsyncSession]) -> None:
    with pytest.raises(Unauthenticated):
        await SqlPolicyRepository(db).add_policy_with_document(
            uuid.uuid4(), storage_key=key(), sha256=sha(), filename="p.pdf", limit=3
        )


async def test_session_b_reads_nothing_of_session_a(db: async_sessionmaker[AsyncSession]) -> None:
    store = SqlSessionStore(db)
    a = await store.create(hash_token(new_token()), NOW + timedelta(days=7))
    b = await store.create(hash_token(new_token()), NOW + timedelta(days=7))
    up = await SqlPolicyRepository(db).add_policy_with_document(
        a.user_id, storage_key=key(), sha256=sha(), filename="p.pdf", limit=3
    )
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
    up = await SqlPolicyRepository(db).add_policy_with_document(
        a.user_id, storage_key=key(), sha256=sha(), filename="p.pdf", limit=3
    )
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
            await policies.add_policy_with_document(
                session.user_id, storage_key=key(), sha256=sha(), filename="p.pdf", limit=3
            )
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


async def _session(db: async_sessionmaker[AsyncSession]) -> uuid.UUID:
    return (await SqlSessionStore(db).create(hash_token(new_token()), NOW + timedelta(days=7))).user_id


async def test_failed_policies_free_their_slot_and_their_file_may_come_again(
    db: async_sessionmaker[AsyncSession],
) -> None:
    user = await _session(db)
    policies, documents, store = SqlPolicyRepository(db), SqlDocumentRepository(db), SqlSessionStore(db)
    digest = sha()
    first = await policies.add_policy_with_document(user, storage_key=key(), sha256=digest, filename="a.pdf", limit=3)
    with pytest.raises(DuplicateDocument):
        await policies.check_can_add(user, sha256=digest, limit=3)
    await documents.set_status(user, first.document_id, "failed", "We couldn't read this file.")
    assert await store.policy_count(user) == 0
    await policies.check_can_add(user, sha256=digest, limit=3)
    for _ in range(3):
        await policies.add_policy_with_document(user, storage_key=key(), sha256=sha(), filename="b.pdf", limit=3)
    with pytest.raises(PolicyLimitReached):
        await policies.add_policy_with_document(user, storage_key=key(), sha256=sha(), filename="c.pdf", limit=3)


async def test_the_same_file_is_a_duplicate_only_for_the_same_user(db: async_sessionmaker[AsyncSession]) -> None:
    a, b = await _session(db), await _session(db)
    policies = SqlPolicyRepository(db)
    digest = sha()
    await policies.add_policy_with_document(a, storage_key=key(), sha256=digest, filename="a.pdf", limit=3)
    with pytest.raises(DuplicateDocument, match="already added"):
        await policies.add_policy_with_document(a, storage_key=key(), sha256=digest, filename="a.pdf", limit=3)
    await policies.add_policy_with_document(b, storage_key=key(), sha256=digest, filename="a.pdf", limit=3)


async def test_document_status_and_target_are_owner_scoped(db: async_sessionmaker[AsyncSession]) -> None:
    a, b = await _session(db), await _session(db)
    documents = SqlDocumentRepository(db)
    up = await SqlPolicyRepository(db).add_policy_with_document(
        a, storage_key=key(), sha256=sha(), filename="My policy.pdf", limit=3
    )
    target = await documents.index_target(a, up.document_id)
    assert target is not None and (target.filename, target.policy_id) == ("My policy.pdf", up.policy_id)
    assert await documents.index_target(b, up.document_id) is None
    await documents.set_status(b, up.document_id, "failed", "x")  # not theirs: no effect
    for status, policy_status in (("indexing", "processing"), ("ready", "ready"), ("failed", "failed")):
        await documents.set_status(a, up.document_id, status, None if status != "failed" else "plain")
        async with db() as s:
            doc = await s.get(Document, up.document_id)
            policy = await s.get(Policy, up.policy_id)
        assert doc is not None and policy is not None
        assert (doc.status, policy.status) == (status, policy_status)


async def test_questions_and_answers_are_owned_and_read_only_by_their_owner(
    db: async_sessionmaker[AsyncSession],
) -> None:
    a, b = await _session(db), await _session(db)
    conversations = SqlConversationRepository(db)
    asked = await conversations.add_question(a, None, "Is cataract covered?")
    assert asked.started_conversation
    stored = await conversations.question(a, asked.message_id)
    assert stored is not None and stored.content == "Is cataract covered?"
    assert await conversations.question(b, asked.message_id) is None
    answer = Answer(answer="Yes, up to 40000.", sources=["p.pdf"], num_contexts=2, degraded=False)
    answer_id = await conversations.add_answer(a, stored, answer)
    assert answer_id is not None
    assert await conversations.answer(a, answer_id) == answer
    assert await conversations.answer(b, answer_id) is None
    assert await conversations.answer(a, asked.message_id) is None, "a question is not an answer"
    assert await conversations.question(a, answer_id) is None, "an answer is not a question"
    # B can neither add to A's conversation nor answer into it.
    with pytest.raises(NotFound):
        await conversations.add_question(b, asked.conversation_id, "Mine now?")
    assert await conversations.add_answer(b, stored, answer) is None
    follow_up = await conversations.add_question(a, asked.conversation_id, "And the waiting period?")
    assert follow_up.conversation_id == asked.conversation_id and not follow_up.started_conversation


async def test_removing_a_question_that_could_not_be_queued(db: async_sessionmaker[AsyncSession]) -> None:
    a = await _session(db)
    conversations = SqlConversationRepository(db)
    first = await conversations.add_question(a, None, "First?")
    second = await conversations.add_question(a, first.conversation_id, "Second?")
    await conversations.remove_question(a, second)
    assert await conversations.question(a, second.message_id) is None
    assert await conversations.question(a, first.message_id) is not None
    await conversations.remove_question(a, first)
    async with db() as s:
        assert await s.get(Conversation, first.conversation_id) is None


async def test_deleting_the_user_removes_their_questions_and_answers(db: async_sessionmaker[AsyncSession]) -> None:
    a = await _session(db)
    conversations = SqlConversationRepository(db)
    asked = await conversations.add_question(a, None, "Is it covered?")
    stored = await conversations.question(a, asked.message_id)
    assert stored is not None
    answer_id = await conversations.add_answer(a, stored, Answer(answer="Yes.", sources=[], num_contexts=0))
    await SqlSessionStore(db).delete_user(a)
    async with db() as s:
        for message_id in (asked.message_id, answer_id):
            assert await s.get(Message, message_id) is None
        assert await s.get(Conversation, asked.conversation_id) is None
