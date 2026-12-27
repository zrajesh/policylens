"""Retrying failed ingestion (1.10) on real Postgres: owner scoping, refusals, the cap and duplicates."""

import uuid
from typing import Any

import pytest
from sqlalchemy import select, update

from policylens.db.tables import Document, Policy
from policylens.domain.errors import DuplicateDocument, NotRetryable, PolicyLimitReached
from policylens.repositories.resources import SqlDocumentRepository, SqlDocumentRetries, SqlDocumentUploads
from tests.integration.test_document_uploads import Db, _declare, _kept, _policy, _sha, _status, _user, db

pytestmark = pytest.mark.integration
__all__ = ["db"]


async def _kept_document(db: Db, user: uuid.UUID, policy: uuid.UUID, sha: str | None = None) -> uuid.UUID:
    uploads = SqlDocumentUploads(db[0])
    document = await _declare(uploads, user, policy, sha or _sha())
    assert document is not None
    assert (await uploads.accept(user, document, storage_key=_kept(), request_id=None)).accepted
    return document


async def _fail(db: Db, user: uuid.UUID, document: uuid.UUID, reason: str = "parse_failed") -> None:
    await SqlDocumentRepository(db[0]).set_status(user, document, "failed", "We couldn't read it.", reason=reason)


async def _row(db: Db, document: uuid.UUID) -> Any:
    async with db[0]() as s:
        return (
            await s.execute(
                select(Document.status, Document.error, Document.error_reason).where(Document.id == document)
            )
        ).one()


async def test_a_failed_document_is_reopened_and_its_policy_holds_a_slot_again(db: Db) -> None:
    user = await _user(db)
    policy = await _policy(db, user)
    document = await _kept_document(db, user, policy)
    await _fail(db, user, document)
    assert await _status(db, policy) == "failed"
    assert tuple(await _row(db, document)) == ("failed", "We couldn't read it.", "parse_failed")

    ticket = await SqlDocumentRetries(db[0]).reopen_failed(user, document, limit=3)
    assert ticket is not None
    assert (ticket.policy_id, ticket.error, ticket.reason) == (policy, "We couldn't read it.", "parse_failed")
    assert tuple(await _row(db, document)) == ("uploaded", None, None)
    assert await _status(db, policy) == "processing"


async def test_restore_puts_the_failure_back(db: Db) -> None:
    user = await _user(db)
    policy = await _policy(db, user)
    document = await _kept_document(db, user, policy)
    await _fail(db, user, document, "index_failed")
    retries = SqlDocumentRetries(db[0])
    ticket = await retries.reopen_failed(user, document, limit=3)
    assert ticket is not None
    await retries.restore_failure(user, ticket)
    assert tuple(await _row(db, document)) == ("failed", "We couldn't read it.", "index_failed")
    assert await _status(db, policy) == "failed"


async def test_someone_elses_document_is_not_found_and_left_alone(db: Db) -> None:
    owner, stranger = await _user(db), await _user(db)
    document = await _kept_document(db, owner, await _policy(db, owner))
    await _fail(db, owner, document)
    retries = SqlDocumentRetries(db[0])
    assert await retries.reopen_failed(stranger, document, limit=3) is None
    assert await retries.reopen_failed(owner, uuid.uuid4(), limit=3) is None
    assert (await _row(db, document)).status == "failed"


async def test_a_document_that_is_not_failed_is_reported_without_change(db: Db) -> None:
    user = await _user(db)
    document = await _kept_document(db, user, await _policy(db, user))
    ticket = await SqlDocumentRetries(db[0]).reopen_failed(user, document, limit=3)
    assert ticket is not None and ticket.reason is None
    assert (await _row(db, document)).status == "uploaded"


async def test_an_unsafe_file_or_an_unfinished_upload_cannot_be_retried(db: Db) -> None:
    user = await _user(db)
    retries = SqlDocumentRetries(db[0])
    unsafe = await _kept_document(db, user, await _policy(db, user))
    await _fail(db, user, unsafe, "unsafe")
    with pytest.raises(NotRetryable, match="virus scan"):
        await retries.reopen_failed(user, unsafe, limit=3)
    # Turned down at upload (no ingestion reason): there is no kept file to read.
    uploads = SqlDocumentUploads(db[0])
    policy = await _policy(db, user)
    rejected = await _declare(uploads, user, policy, _sha())
    assert rejected is not None
    await uploads.reject(user, rejected, "This file isn't a PDF.")
    with pytest.raises(NotRetryable, match="never finished"):
        await retries.reopen_failed(user, rejected, limit=3)
    assert (await _row(db, unsafe)).status == "failed"
    assert (await _row(db, rejected)).status == "failed"


async def test_retry_checks_the_policy_cap_again(db: Db) -> None:
    user = await _user(db)
    failed_policy = await _policy(db, user)
    document = await _kept_document(db, user, failed_policy)
    await _fail(db, user, document)
    # Its slot was freed; the user filled the cap meanwhile.
    for _ in range(3):
        await _kept_document(db, user, await _policy(db, user))
    with pytest.raises(PolicyLimitReached):
        await SqlDocumentRetries(db[0]).reopen_failed(user, document, limit=3)
    assert (await _row(db, document)).status == "failed"


async def test_a_file_kept_again_meanwhile_makes_the_retry_a_duplicate(db: Db) -> None:
    user = await _user(db)
    sha = _sha()
    document = await _kept_document(db, user, await _policy(db, user), sha)
    await _fail(db, user, document)
    again = await _kept_document(db, user, await _policy(db, user), sha)
    with pytest.raises(DuplicateDocument) as caught:
        await SqlDocumentRetries(db[0]).reopen_failed(user, document, limit=3)
    assert caught.value.details is not None and caught.value.details["document_id"] == str(again)


async def test_set_status_never_revives_an_upload_still_waiting_for_its_file(db: Db) -> None:
    user = await _user(db)
    policy = await _policy(db, user)
    waiting = await _declare(SqlDocumentUploads(db[0]), user, policy, _sha())
    assert waiting is not None
    await SqlDocumentRepository(db[0]).set_status(user, waiting, "ready", pages=3)
    assert (await _row(db, waiting)).status == "awaiting_upload"


async def test_ready_records_pages_and_the_reason_constraint_holds(db: Db) -> None:
    user = await _user(db)
    document = await _kept_document(db, user, await _policy(db, user))
    await SqlDocumentRepository(db[0]).set_status(user, document, "ready", pages=40)
    async with db[0]() as s:
        assert await s.scalar(select(Document.pages).where(Document.id == document)) == 40
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        async with db[0].begin() as s:
            await s.execute(update(Document).where(Document.id == document).values(error_reason="whatever"))
    async with db[0]() as s:
        assert (
            await s.scalar(
                select(Policy.status).join(Document, Document.policy_id == Policy.id).where(Document.id == document)
            )
            == "ready"
        )
