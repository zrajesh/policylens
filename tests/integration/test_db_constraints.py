"""The database enforces the core data rules itself (last line of defence behind validation)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from policylens.db.tables import (
    AuditLog,
    AuthToken,
    BillCheck,
    Consent,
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

    # Only this user's rows are counted: other tests may have committed rows of their own.
    owned = {
        Policy: Policy.user_id == user.id,
        Document: Document.user_id == user.id,
        PolicyField: PolicyField.policy_id == policy.id,
        Session: Session.user_id == user.id,
    }
    for table, mine in owned.items():
        count = await session.scalar(select(func.count()).select_from(table).where(mine))
        assert count == 0, f"{table.__tablename__} rows survived account deletion"
    audit = (await session.scalars(select(AuditLog).where(AuditLog.resource_id == str(user.id)))).one()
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

    assert await session.scalar(select(func.count()).select_from(PolicyField).where(PolicyField.id == field.id)) == 0
    kept = await session.get(Conversation, convo.id)
    assert kept is not None and kept.policy_id is None


async def test_updated_at_moves_on_update(session: AsyncSession) -> None:
    user = await _user(session)
    await session.refresh(user)
    before = user.updated_at
    await session.execute(update(User).where(User.id == user.id).values(name="Asha"))
    after = await session.scalar(select(User.updated_at).where(User.id == user.id))
    assert after is not None and after >= before


async def test_rows_cannot_point_at_another_users_data(session: AsyncSession) -> None:
    """Per-user isolation holds in the database itself, not only in the services."""
    alice = await _user(session, "alice@example.test")
    bob = await _user(session, "bob@example.test")
    alices_policy = await _policy(session, alice)
    alices_doc = await _document(session, alices_policy)
    bobs_policy = await _policy(session, bob)

    await _violates(
        session, Document(policy_id=alices_policy.id, user_id=bob.id, kind="wording", storage_key="x1", sha256=SHA)
    )
    await _violates(session, Conversation(user_id=bob.id, policy_id=alices_policy.id))
    await _violates(session, BillCheck(user_id=bob.id, policy_id=alices_policy.id, document_id=alices_doc.id))
    # Bob's own policy, but Alice's bill document.
    await _violates(session, BillCheck(user_id=bob.id, policy_id=bobs_policy.id, document_id=alices_doc.id))
    # A summary field citing a document from another policy.
    await _violates(
        session, PolicyField(policy_id=bobs_policy.id, version=1, key="copay", source_document_id=alices_doc.id)
    )

    convo = Conversation(user_id=alice.id, policy_id=alices_policy.id)
    session.add(convo)
    await session.flush()
    msg = Message(conversation_id=convo.id, role="assistant", content="Covered.")
    session.add(msg)
    await session.flush()
    await _violates(session, Feedback(message_id=msg.id, user_id=bob.id, rating=1))

    # The same rows are accepted for their owner.
    session.add_all(
        [
            BillCheck(user_id=alice.id, policy_id=alices_policy.id, document_id=alices_doc.id),
            PolicyField(policy_id=alices_policy.id, version=1, key="copay", source_document_id=alices_doc.id),
            Feedback(message_id=msg.id, user_id=alice.id, rating=1),
        ]
    )
    await session.flush()


async def test_deleting_a_source_document_keeps_the_field(session: AsyncSession) -> None:
    user = await _user(session)
    policy = await _policy(session, user)
    doc = await _document(session, policy)
    field = PolicyField(policy_id=policy.id, version=1, key="copay", source_document_id=doc.id)
    session.add(field)
    await session.flush()
    await session.execute(delete(Document).where(Document.id == doc.id))
    session.expunge_all()
    kept = await session.get(PolicyField, field.id)
    assert kept is not None
    assert (kept.source_document_id, kept.policy_id) == (None, policy.id)


async def test_session_and_consent_rules(session: AsyncSession) -> None:
    user = await _user(session)
    await _violates(
        session, Session(user_id=user.id, refresh_hash="r", expires_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    await _violates(session, Consent(user_id=user.id, kind="", version="1"))
    await _violates(session, Consent(user_id=user.id, kind="terms", version=""))
    session.add(Consent(user_id=user.id, kind="terms", version="1"))
    await session.flush()
    await _violates(session, Consent(user_id=user.id, kind="terms", version="1"))
    # After revoking, the same consent can be granted again.
    await session.execute(update(Consent).where(Consent.user_id == user.id).values(revoked_at=func.now()))
    session.add(Consent(user_id=user.id, kind="terms", version="1"))
    await session.flush()


async def test_append_only_tables_generate_their_ids(session: AsyncSession) -> None:
    with pytest.raises(DBAPIError, match="non-DEFAULT value"):  # GENERATED ALWAYS AS IDENTITY
        async with session.begin_nested():
            session.add(AuditLog(id=1, action="x", resource_type="user"))
            await session.flush()
    entry = AuditLog(action="x", resource_type="user")
    session.add(entry)
    await session.flush()
    assert entry.id > 0


async def test_ownership_links_cannot_be_moved_by_update(session: AsyncSession) -> None:
    """Re-parenting a row could carry dependants (such as feedback) to another user."""
    alice = await _user(session, "alice@example.test")
    bob = await _user(session, "bob@example.test")
    alices_policy = await _policy(session, alice)
    doc = await _document(session, alices_policy)
    bobs_policy = await _policy(session, bob)
    alices_convo = Conversation(user_id=alice.id)
    bobs_convo = Conversation(user_id=bob.id)
    session.add_all([alices_convo, bobs_convo])
    await session.flush()
    msg = Message(conversation_id=alices_convo.id, role="assistant", content="Covered.")
    session.add(msg)
    await session.flush()
    fb = Feedback(message_id=msg.id, user_id=alice.id, rating=1)
    field = PolicyField(policy_id=alices_policy.id, version=1, key="sum_insured", value="500000")
    login = Session(user_id=alice.id, refresh_hash="r-move", expires_at=datetime.now(UTC) + timedelta(days=1))
    consent = Consent(user_id=alice.id, kind="terms", version="1")
    session.add_all([fb, field, login, consent])
    await session.flush()

    moves = [
        update(Message).where(Message.id == msg.id).values(conversation_id=bobs_convo.id),
        update(Conversation).where(Conversation.id == alices_convo.id).values(user_id=bob.id),
        update(Policy).where(Policy.id == bobs_policy.id).values(user_id=alice.id),
        update(Document).where(Document.id == doc.id).values(policy_id=bobs_policy.id, user_id=bob.id),
        update(Feedback).where(Feedback.id == fb.id).values(user_id=bob.id),
        update(PolicyField).where(PolicyField.id == field.id).values(policy_id=bobs_policy.id),
        update(Session).where(Session.id == login.id).values(user_id=bob.id),
        update(Consent).where(Consent.id == consent.id).values(user_id=bob.id),
    ]
    for statement in moves:
        with pytest.raises(DBAPIError, match="cannot be changed|must own"):
            async with session.begin_nested():
                await session.execute(statement)

    # Other columns stay editable.
    await session.execute(update(Conversation).where(Conversation.id == alices_convo.id).values(title="Room rent"))
    await session.execute(update(Feedback).where(Feedback.id == fb.id).values(rating=-1))


async def test_database_keeps_updated_at_on_raw_updates(session: AsyncSession) -> None:
    user = await _user(session)
    await session.execute(text("update users set updated_at = '2000-01-01' where id = :id"), {"id": user.id})
    stamp = await session.scalar(select(User.updated_at).where(User.id == user.id))
    assert stamp is not None and stamp.year > 2000
