"""The library's document list (1.11) on real Postgres: owner scoping, order, failures and retryability."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from policylens.domain.errors import LINK_EXPIRED_MESSAGE
from policylens.repositories.resources import SqlDocumentRepository, SqlDocumentStatuses, SqlDocumentUploads
from tests.integration.test_document_retries import _kept_document
from tests.integration.test_document_uploads import Db, _declare, _policy, _sha, _user, db

pytestmark = pytest.mark.integration
__all__ = ["db"]


async def _fail(db: Db, user: uuid.UUID, document: uuid.UUID, reason: str) -> None:
    await SqlDocumentRepository(db[0]).set_status(user, document, "failed", f"Failed: {reason}", reason=reason)


async def test_only_the_owners_documents_are_listed_newest_first(db: Db) -> None:
    a, b = await _user(db), await _user(db)
    policy = await _policy(db, a)
    first = await _kept_document(db, a, policy)
    second = await _kept_document(db, a, policy)
    statuses = SqlDocumentStatuses(db[0])
    mine = await statuses.for_user(a, limit=100)
    assert [d.id for d in mine] == [second, first]
    assert all(d.policy_id == policy and d.policy_name == "Synthetic" for d in mine)
    assert all(d.status == "uploaded" and d.error is None and not d.retryable for d in mine)
    assert await statuses.for_user(b, limit=100) == []
    assert [d.id for d in await statuses.for_user(a, limit=1)] == [second]


@pytest.mark.parametrize(
    ("reason", "retryable"),
    [("parse_failed", True), ("unreadable", True), ("index_failed", True), ("unsafe", False)],
)
async def test_a_failed_document_carries_its_reason_and_whether_retry_can_read_it(
    db: Db, reason: str, retryable: bool
) -> None:
    user = await _user(db)
    policy = await _policy(db, user)
    document = await _kept_document(db, user, policy)
    await _fail(db, user, document, reason)
    (found,) = await SqlDocumentStatuses(db[0]).for_user(user, limit=100)
    assert (found.id, found.status, found.error, found.retryable) == (
        document,
        "failed",
        f"Failed: {reason}",
        retryable,
    )


async def test_an_upload_whose_link_ran_out_shows_as_failed_and_not_retryable(db: Db) -> None:
    user = await _user(db)
    policy = await _policy(db, user)
    uploads = SqlDocumentUploads(db[0])
    past = datetime.now(UTC) - timedelta(minutes=1)
    expired = await _declare(uploads, user, policy, _sha(), expires_at=past)
    waiting = await _declare(uploads, user, await _policy(db, user), _sha())
    found = {d.id: d for d in await SqlDocumentStatuses(db[0]).for_user(user, limit=100)}
    assert expired is not None and waiting is not None
    assert (found[expired].status, found[expired].error, found[expired].retryable) == (
        "failed",
        LINK_EXPIRED_MESSAGE,
        False,
    )
    assert (found[waiting].status, found[waiting].error) == ("awaiting_upload", None)


async def test_an_error_left_on_a_document_that_is_not_failed_is_not_shown(db: Db) -> None:
    user = await _user(db)
    policy = await _policy(db, user)
    document = await _kept_document(db, user, policy)
    await SqlDocumentRepository(db[0]).set_status(user, document, "parsing", "stale message")
    (found,) = await SqlDocumentStatuses(db[0]).for_user(user, limit=100)
    assert (found.status, found.error, found.retryable) == ("parsing", None, False)
