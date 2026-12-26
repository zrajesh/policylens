"""The policy library on real Postgres: regressions from the second evaluation of 1.8.

- An answer generated while its policy is being deleted must not be stored afterwards.
- An upload undone because its job couldn't be queued leaves no policy.create audit entry.
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from policylens.db.tables import AuditLog, Message
from policylens.domain.models import Answer
from policylens.repositories.resources import SqlConversationRepository, SqlPolicyLibrary, SqlPolicyRepository
from policylens.repositories.sessions import SqlSessionStore
from policylens.services.sessions import hash_token, new_token

pytestmark = pytest.mark.integration


@pytest.fixture()
async def db(migrated_db_url: str):  # type: ignore[no-untyped-def]
    engine = create_async_engine(migrated_db_url, poolclass=NullPool)
    users: list[uuid.UUID] = []
    yield async_sessionmaker(engine, expire_on_commit=False), users
    store = SqlSessionStore(async_sessionmaker(engine, expire_on_commit=False))
    for user in users:
        await store.delete_user(user)
    await engine.dispose()


async def _user(db: async_sessionmaker[AsyncSession], users: list[uuid.UUID]) -> uuid.UUID:
    user = (await SqlSessionStore(db).create(hash_token(new_token()), datetime.now(UTC) + timedelta(days=7))).user_id
    users.append(user)
    return user


def _answer(*policy_ids: uuid.UUID) -> Answer:
    return Answer(answer="Synthetic answer.", sources=["p.pdf"], num_contexts=1, policy_ids=list(policy_ids))


async def _count_answers(db: async_sessionmaker[AsyncSession], conversation_id: uuid.UUID) -> int:
    async with db() as s:
        return int(
            await s.scalar(
                select(func.count())
                .select_from(Message)
                .where(Message.conversation_id == conversation_id, Message.role == "assistant")
            )
            or 0
        )


async def test_an_answer_citing_a_deleted_policy_is_not_stored(db) -> None:  # type: ignore[no-untyped-def]
    sessions, users = db
    user = await _user(sessions, users)
    library, conversations = SqlPolicyLibrary(sessions), SqlConversationRepository(sessions)
    kept = await library.create(user, name="Kept", limit=5, request_id=None)
    gone = await library.create(user, name="Gone", limit=5, request_id=None)
    asked = await conversations.add_question(user, None, "Synthetic question?")
    stored = await conversations.question(user, asked.message_id)
    assert stored is not None
    assert await library.delete(user, gone.id, request_id=None)
    assert await conversations.add_answer(user, stored, _answer(kept.id, gone.id)) is None
    assert await _count_answers(sessions, asked.conversation_id) == 0
    assert await conversations.add_answer(user, stored, _answer(kept.id)) is not None
    # Someone else's policy id counts as gone too.
    other = await library.create(await _user(sessions, users), name="Theirs", limit=5, request_id=None)
    assert await conversations.add_answer(user, stored, _answer(other.id)) is None


async def test_an_answer_racing_a_delete_never_survives_it(db) -> None:  # type: ignore[no-untyped-def]
    sessions, users = db
    user = await _user(sessions, users)
    library, conversations = SqlPolicyLibrary(sessions), SqlConversationRepository(sessions)
    policy = await library.create(user, name="Racy", limit=5, request_id=None)
    asked = await conversations.add_question(user, None, "Synthetic question?")
    stored = await conversations.question(user, asked.message_id)
    assert stored is not None

    # Answer first, holding its transaction open: the delete must wait, then remove the answer.
    async with sessions.begin() as hold:
        await hold.execute(text("select id from policies where id = :p for share"), {"p": policy.id})
        deleting = asyncio.create_task(library.delete(user, policy.id, request_id=None))
        await asyncio.sleep(0.3)
        assert not deleting.done(), "the delete waits for the answer's lock"
    answer_id = await conversations.add_answer(user, stored, _answer(policy.id))
    assert await deleting
    assert answer_id is None or await conversations.answer(user, answer_id) is None
    assert await _count_answers(sessions, asked.conversation_id) == 0

    # Delete first, holding its lock: the answer must wait, then be dropped.
    policy2 = await library.create(user, name="Racy 2", limit=5, request_id=None)
    async with sessions.begin() as hold:
        await hold.execute(text("select id from policies where id = :p for update"), {"p": policy2.id})
        answering = asyncio.create_task(conversations.add_answer(user, stored, _answer(policy2.id)))
        await asyncio.sleep(0.3)
        assert not answering.done(), "the answer waits for the delete's lock"
        await hold.execute(text("delete from policies where id = :p"), {"p": policy2.id})
    assert await answering is None
    assert await _count_answers(sessions, asked.conversation_id) == 0


async def test_an_undone_upload_leaves_no_audit_entry(db) -> None:  # type: ignore[no-untyped-def]
    sessions, users = db
    user = await _user(sessions, users)
    policies = SqlPolicyRepository(sessions)
    up = await policies.add_policy_with_document(
        user,
        storage_key=f"{uuid.uuid4().hex}.pdf",
        sha256=uuid.uuid4().hex * 2,
        filename="p.pdf",
        limit=3,
        request_id="rid-undone",
    )
    await policies.remove_upload(user, up.policy_id)
    async with sessions() as s:
        rows = await s.scalar(
            select(func.count()).select_from(AuditLog).where(AuditLog.resource_id == str(up.policy_id))
        )
    assert rows == 0
