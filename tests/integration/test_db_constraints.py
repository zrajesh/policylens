"""The database enforces the core data rules itself (last line of defence behind validation)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from policylens.db.tables import (
    AuditLog,
    AuthToken,
    Conversation,
    Document,
    Feedback,
    Message,
    OAuthAccount,
    Policy,
    PolicyField,
    Session,
    User,
)

pytestmark = pytest.mark.integration

SHA = "a" * 64


async def _user(session: AsyncSession, email: str = "asha@example.test") -> User:
    user = User(email=email)
    session.add(user)
    await session.flush()
    return user


async def _policy(session: AsyncSession, user: User) -> Policy:
    policy = Policy(user_id=user.id)
    session.add(policy)
    await session.flush()
    return policy


async def _document(session: AsyncSession, policy: Policy, **kw: object) -> Document:
    values: dict[str, object] = {"kind": "wording", "storage_key": f"u/{uuid.uuid4()}.pdf", "sha256": SHA} | kw
    doc = Document(policy_id=policy.id, user_id=policy.user_id, **values)
    session.add(doc)
    await session.flush()
    return doc


async def _violates(session: AsyncSession, obj: object) -> None:
    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            session.add(obj)
            await session.flush()


async def test_server_side_defaults(session: AsyncSession) -> None:
    user = await _user(session)
    await session.refresh(user)
    assert isinstance(user.id, uuid.UUID)
    assert user.locale == "en"
    assert user.created_at.tzinfo is not None
    policy = await _policy(session, user)
    doc = await _document(session, policy)
    await session.refresh(doc)
    assert (doc.status, doc.version) == ("uploaded", 1)


async def test_email_is_unique_ignoring_case(session: AsyncSession) -> None:
    await _user(session, "Asha@Example.test")
    await _violates(session, User(email="asha@example.TEST"))


async def test_deleted_account_frees_its_email(session: AsyncSession) -> None:
    user = await _user(session)
    user.deleted_at = datetime.now(UTC)
    await session.flush()
    await _user(session)  # same email, new account


@pytest.mark.parametrize(
    "factory",
    [
        lambda uid, pid: User(email="x@example.test", locale="fr"),
        lambda uid, pid: User(email="x"),
        lambda uid, pid: AuthToken(
            user_id=uid, purpose="login", token_hash="h", expires_at=datetime.now(UTC) + timedelta(hours=1)
        ),
        lambda uid, pid: AuthToken(
            user_id=uid, purpose="verify_email", token_hash="h2", expires_at=datetime.now(UTC) - timedelta(hours=1)
        ),
        lambda uid, pid: Document(policy_id=pid, user_id=uid, kind="photo", storage_key="k1", sha256=SHA),
        lambda uid, pid: Document(policy_id=pid, user_id=uid, kind="bill", storage_key="k2", sha256=SHA, status="done"),
        lambda uid, pid: Document(policy_id=pid, user_id=uid, kind="bill", storage_key="k3", sha256="not-a-hash"),
        lambda uid, pid: Document(policy_id=pid, user_id=uid, kind="bill", storage_key="k4", sha256=SHA, pages=0),
        lambda uid, pid: Document(policy_id=pid, user_id=uid, kind="bill", storage_key="k5", sha256=SHA, version=0),
        lambda uid, pid: PolicyField(policy_id=pid, version=1, key="copay", confidence=1.5),
        lambda uid, pid: PolicyField(policy_id=pid, version=1, key="copay", page=0),
        lambda uid, pid: Policy(user_id=uid, active_version=0),
        lambda uid, pid: Policy(
            user_id=uid, period_start=datetime(2026, 5, 1).date(), period_end=datetime(2026, 4, 1).date()
        ),
        lambda uid, pid: Document(policy_id=uuid.uuid4(), user_id=uid, kind="bill", storage_key="k6", sha256=SHA),
        lambda uid, pid: Policy(user_id=uuid.uuid4()),
    ],
    ids=[
        "unknown-locale",
        "short-email",
        "unknown-token-purpose",
        "token-expires-before-created",
        "unknown-document-kind",
        "unknown-document-status",
        "sha256-not-hex",
        "zero-pages",
        "zero-version",
        "confidence-above-one",
        "page-zero",
        "active-version-zero",
        "period-ends-before-start",
        "document-without-policy",
        "policy-without-user",
    ],
)
async def test_invalid_rows_are_rejected(session: AsyncSession, factory: object) -> None:
    user = await _user(session)
    policy = await _policy(session, user)
    await _violates(session, factory(user.id, policy.id))  # type: ignore[operator]


async def test_unique_keys(session: AsyncSession) -> None:
    user = await _user(session)
    policy = await _policy(session, user)
    doc = await _document(session, policy)
    await _violates(
        session, Document(policy_id=policy.id, user_id=user.id, kind="bill", storage_key=doc.storage_key, sha256=SHA)
    )

    session.add(OAuthAccount(user_id=user.id, provider="google", provider_subject="sub-1"))
    await session.flush()
    other = await _user(session, "other@example.test")
    await _violates(session, OAuthAccount(user_id=other.id, provider="google", provider_subject="sub-1"))

    session.add(PolicyField(policy_id=policy.id, version=1, key="sum_insured", value="500000"))
    await session.flush()
    await _violates(session, PolicyField(policy_id=policy.id, version=1, key="sum_insured", value="1"))


async def test_feedback_rating_and_one_per_user_per_message(session: AsyncSession) -> None:
    user = await _user(session)
    convo = Conversation(user_id=user.id)
    session.add(convo)
    await session.flush()
    msg = Message(conversation_id=convo.id, role="assistant", content="Covered.")
    session.add(msg)
    await session.flush()
    await _violates(session, Feedback(message_id=msg.id, user_id=user.id, rating=5))
    await _violates(session, Message(conversation_id=convo.id, role="system", content="x"))
    session.add(Feedback(message_id=msg.id, user_id=user.id, rating=1))
    await session.flush()
    await _violates(session, Feedback(message_id=msg.id, user_id=user.id, rating=-1))


async def test_deleting_a_user_removes_their_data_but_keeps_the_audit_trail(session: AsyncSession) -> None:
    user = await _user(session)
    policy = await _policy(session, user)
    doc = await _document(session, policy)
    session.add_all(
        [
            Session(user_id=user.id, refresh_hash="r1", expires_at=datetime.now(UTC) + timedelta(days=1)),
            PolicyField(policy_id=policy.id, version=1, key="copay", source_document_id=doc.id),
            AuditLog(actor_id=user.id, action="account.delete", resource_type="user", resource_id=str(user.id)),
        ]
    )
    await session.flush()

    await session.execute(delete(User).where(User.id == user.id))
    session.expunge_all()

    for table in (Policy, Document, PolicyField, Session):
        count = await session.scalar(select(func.count()).select_from(table))
        assert count == 0, f"{table.__tablename__} rows survived account deletion"
    audit = (await session.scalars(select(AuditLog))).one()
    assert audit.actor_id is None
    assert audit.action == "account.delete"


async def test_deleting_a_document_or_policy_unlinks_dependents(session: AsyncSession) -> None:
    user = await _user(session)
    policy = await _policy(session, user)
    doc = await _document(session, policy)
    field = PolicyField(policy_id=policy.id, version=1, key="copay", source_document_id=doc.id)
    convo = Conversation(user_id=user.id, policy_id=policy.id)
    session.add_all([field, convo])
    await session.flush()

    await session.execute(delete(Document).where(Document.id == doc.id))
    await session.execute(delete(Policy).where(Policy.id == policy.id).returning(Policy.id))
    session.expunge_all()

    assert await session.scalar(select(func.count()).select_from(PolicyField)) == 0
    kept = await session.get(Conversation, convo.id)
    assert kept is not None and kept.policy_id is None


async def test_updated_at_moves_on_update(session: AsyncSession) -> None:
    user = await _user(session)
    await session.refresh(user)
    before = user.updated_at
    await session.execute(update(User).where(User.id == user.id).values(name="Asha"))
    after = await session.scalar(select(User.updated_at).where(User.id == user.id))
    assert after is not None and after >= before
