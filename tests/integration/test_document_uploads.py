"""Declared documents (1.9) on real Postgres: owner scoping, duplicates and racing completes."""

import asyncio
import hashlib
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from policylens.db.tables import AuditLog, Document, Policy
from policylens.domain.errors import DuplicateDocument, PolicyLimitReached, Unauthenticated
from policylens.repositories.resources import SqlDocumentUploads, SqlPolicyLibrary
from policylens.repositories.sessions import SqlSessionStore
from policylens.services.sessions import hash_token, new_token

pytestmark = pytest.mark.integration

Db = tuple[async_sessionmaker[AsyncSession], list[uuid.UUID]]


@pytest.fixture()
async def db(migrated_db_url: str) -> AsyncIterator[Db]:
    engine = create_async_engine(migrated_db_url, poolclass=NullPool)
    users: list[uuid.UUID] = []
    yield async_sessionmaker(engine, expire_on_commit=False), users
    store = SqlSessionStore(async_sessionmaker(engine, expire_on_commit=False))
    for user in users:
        await store.delete_user(user)
    await engine.dispose()


async def _user(db: Db) -> uuid.UUID:
    sessions, users = db
    found = await SqlSessionStore(sessions).create(hash_token(new_token()), datetime.now(UTC) + timedelta(days=7))
    users.append(found.user_id)
    return found.user_id


async def _policy(db: Db, user: uuid.UUID) -> uuid.UUID:
    made = await SqlPolicyLibrary(db[0]).create(user, name="Synthetic", limit=3, request_id=None)
    return made.id


async def _declare(
    uploads: SqlDocumentUploads,
    user: uuid.UUID,
    policy: uuid.UUID,
    sha256: str,
    expires_at: datetime | None = None,
) -> uuid.UUID | None:
    return await uploads.declare(
        user,
        policy,
        storage_key=f"documents/{uuid.uuid4().hex}.pdf",
        filename="p.pdf",
        sha256=sha256,
        size_bytes=100,
        expires_at=expires_at or datetime.now(UTC) + timedelta(minutes=10),
        limit=3,
        request_id="req-declare",
    )


def _kept() -> str:
    return f"documents/{uuid.uuid4().hex}.pdf"


async def _status(db: Db, policy: uuid.UUID) -> str:
    async with db[0]() as s:
        return str(await s.scalar(select(Policy.status).where(Policy.id == policy)))


def _sha() -> str:
    return hashlib.sha256(uuid.uuid4().bytes).hexdigest()


async def test_declare_only_on_the_owners_policy_and_pending_only_for_the_owner(db: Db) -> None:
    uploads = SqlDocumentUploads(db[0])
    a, b = await _user(db), await _user(db)
    policy = await _policy(db, a)
    assert await _declare(uploads, b, policy, _sha()) is None
    document = await _declare(uploads, a, policy, _sha())
    assert document is not None
    assert await uploads.pending(b, document) is None
    found = await uploads.pending(a, document)
    assert found is not None and found.status == "awaiting_upload" and found.size_bytes == 100
    # Nobody else can change its state.
    assert not (await uploads.accept(b, document, storage_key=_kept(), request_id=None)).accepted
    await uploads.reject(b, document, "nope")
    assert (await uploads.pending(a, document)).status == "awaiting_upload"  # type: ignore[union-attr]


async def test_declare_for_a_deleted_user_is_unauthenticated(db: Db) -> None:
    with pytest.raises(Unauthenticated):
        await _declare(SqlDocumentUploads(db[0]), uuid.uuid4(), uuid.uuid4(), _sha())


async def test_awaiting_and_failed_documents_are_not_duplicates_but_kept_ones_are(db: Db) -> None:
    uploads = SqlDocumentUploads(db[0])
    user = await _user(db)
    policy = await _policy(db, user)
    digest = _sha()
    first = await _declare(uploads, user, policy, digest)
    second = await _declare(uploads, user, policy, digest)  # still awaiting: not a duplicate
    assert first and second
    await uploads.reject(user, second, "The file changed on the way.")
    assert await uploads.existing(user, digest) is None
    assert (await uploads.accept(user, first, storage_key=_kept(), request_id="req-ok")).accepted
    kept = await uploads.existing(user, digest)
    assert kept is not None and kept.document_id == first
    with pytest.raises(DuplicateDocument) as caught:
        await _declare(uploads, user, policy, digest)
    assert caught.value.details == {"policy_id": str(policy), "document_id": str(first)}


async def test_racing_completes_of_the_same_file_keep_exactly_one(db: Db) -> None:
    uploads = SqlDocumentUploads(db[0])
    user = await _user(db)
    policy = await _policy(db, user)
    digest = _sha()
    documents = [await _declare(uploads, user, policy, digest) for _ in range(5)]
    outcomes = await asyncio.gather(
        *(uploads.accept(user, d, storage_key=_kept(), request_id=None) for d in documents if d)
    )
    assert sum(o.accepted for o in outcomes) == 1
    kept = next(d for d, o in zip(documents, outcomes, strict=True) if o.accepted)
    assert all(o.duplicate_of and o.duplicate_of.document_id == kept for o in outcomes if not o.accepted)
    async with db[0]() as s:
        statuses = sorted((await s.scalars(select(Document.status).where(Document.user_id == user))).all())
    assert statuses == ["failed"] * 4 + ["uploaded"]


async def test_reopen_undoes_accept_and_its_audit_entry(db: Db) -> None:
    uploads = SqlDocumentUploads(db[0])
    user = await _user(db)
    document = await _declare(uploads, user, await _policy(db, user), _sha())
    assert document
    assert (await uploads.accept(user, document, storage_key=_kept(), request_id="req-accept")).accepted
    await uploads.reopen(user, document)
    assert (await uploads.pending(user, document)).status == "awaiting_upload"  # type: ignore[union-attr]
    async with db[0]() as s:
        actions = (await s.scalars(select(AuditLog.action).where(AuditLog.resource_id == str(document)))).all()
    assert list(actions) == ["document.create"]


async def test_accept_keeps_the_checked_copy_under_its_new_key(db: Db) -> None:
    uploads = SqlDocumentUploads(db[0])
    user = await _user(db)
    document = await _declare(uploads, user, await _policy(db, user), _sha())
    assert document
    kept = _kept()
    assert (await uploads.accept(user, document, storage_key=kept, request_id=None)).accepted
    assert (await uploads.pending(user, document)).storage_key == kept  # type: ignore[union-attr]


async def test_abandoned_and_rejected_uploads_free_their_policy_slot(db: Db) -> None:
    uploads = SqlDocumentUploads(db[0])
    library = SqlPolicyLibrary(db[0])
    user = await _user(db)
    past = datetime.now(UTC) - timedelta(seconds=1)
    abandoned, rejected, kept = [await _policy(db, user) for _ in range(3)]  # the cap is 3
    assert await _declare(uploads, user, abandoned, _sha(), expires_at=past)  # link already expired
    bad = await _declare(uploads, user, rejected, _sha())
    assert bad
    await uploads.reject(user, bad, "The file changed on the way.")
    assert await _status(db, rejected) == "failed"
    good = await _declare(uploads, user, kept, _sha())
    assert good and (await uploads.accept(user, good, storage_key=_kept(), request_id=None)).accepted
    # The expired upload fails at the next cap check, so a new policy fits.
    made = await library.create(user, name="Another", limit=3, request_id=None)
    assert await _status(db, abandoned) == "failed"
    assert await _status(db, kept) != "failed"
    await library.create(user, name="Another one", limit=3, request_id=None)  # the cap is reached again
    # A failed policy given a new file holds a slot again, so it is refused at the cap.
    with pytest.raises(PolicyLimitReached):
        await _declare(uploads, user, rejected, _sha())
    await library.delete(user, made.id, request_id=None)
    assert await _declare(uploads, user, rejected, _sha())
    assert await _status(db, rejected) == "processing"


async def test_a_policy_with_one_kept_document_stays_when_another_fails(db: Db) -> None:
    uploads = SqlDocumentUploads(db[0])
    user = await _user(db)
    policy = await _policy(db, user)
    good, bad = await _declare(uploads, user, policy, _sha()), await _declare(uploads, user, policy, _sha())
    assert good and bad
    assert (await uploads.accept(user, good, storage_key=_kept(), request_id=None)).accepted
    await uploads.reject(user, bad, "Not a PDF.")
    assert await _status(db, policy) == "processing"
