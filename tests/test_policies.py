"""Unit tests for the policy service: cursors, names, scoping and delete order, against fakes."""

import base64
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from policylens.domain.errors import NotFound, ValidationFailed
from policylens.domain.models import AnonymousSession, PageKey, PolicyView, StoredFile
from policylens.services.policies import (
    DEFAULT_NAME,
    PolicyService,
    clean_name,
    decode_cursor,
    encode_cursor,
    name_from_file,
    parse_policy_id,
)

MIXED = uuid.UUID("abcdef01-2345-4678-9abc-def012345678")
NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)


def session(user_id: uuid.UUID | None = None) -> AnonymousSession:
    return AnonymousSession(
        id=uuid.uuid4(), user_id=user_id or uuid.uuid4(), created_at=NOW, expires_at=NOW + timedelta(days=7)
    )


def view(i: int) -> PolicyView:
    at = NOW + timedelta(minutes=i)
    return PolicyView(
        id=uuid.uuid4(), name=f"P{i}", status="ready", insurer=None, plan_name=None, created_at=at, updated_at=at
    )


class FakeLibrary:
    def __init__(self, owner: uuid.UUID, files: list[StoredFile], log: list[str]) -> None:
        self.owner = owner
        self.policy_id = uuid.uuid4()
        self._files = files
        self.log = log
        self.pages: list[dict[str, Any]] = []
        self.rows: list[PolicyView] = []

    async def page(self, user_id: uuid.UUID, *, after: PageKey | None, size: int) -> list[PolicyView]:
        self.pages.append({"user_id": user_id, "after": after, "size": size})
        return self.rows[:size]

    async def files(self, user_id: uuid.UUID, policy_id: uuid.UUID) -> list[StoredFile] | None:
        return self._files if (user_id, policy_id) == (self.owner, self.policy_id) else None

    async def delete(self, user_id: uuid.UUID, policy_id: uuid.UUID, *, request_id: str | None) -> bool:
        self.log.append(f"rows:{request_id}")
        return (user_id, policy_id) == (self.owner, self.policy_id)

    async def get(self, user_id: uuid.UUID, policy_id: uuid.UUID) -> PolicyView | None:
        return None

    async def rename(self, *args: Any, **kwargs: Any) -> PolicyView | None:
        return None


class FakeUploads:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    def delete_key(self, storage_key: str) -> None:
        self.log.append(f"file:{storage_key}")


class FakeVectors:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def delete_for_document(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        self.log.append(f"vectors:{user_id}")


def service(owner: uuid.UUID, files: list[StoredFile] | None = None) -> tuple[PolicyService, FakeLibrary, list[str]]:
    log: list[str] = []
    library = FakeLibrary(owner, files or [], log)
    svc = PolicyService(library, FakeUploads(log), FakeVectors(log), policy_limit=3)  # type: ignore[arg-type]
    return svc, library, log


# Cursors.


def test_a_cursor_round_trips() -> None:
    key = PageKey(created_at=NOW, id=uuid.uuid4())
    assert decode_cursor(encode_cursor(key)) == key


@pytest.mark.parametrize(
    "cursor",
    [
        "not-a-cursor",
        "!!!!",
        base64.urlsafe_b64encode(b"[1,2]").decode(),
        base64.urlsafe_b64encode(b'["2026-12-26T12:00:00", "%s"]' % str(uuid.uuid4()).encode()).decode(),
        base64.urlsafe_b64encode(b'["2026-12-26T12:00:00+00:00", "nope"]').decode(),
        base64.urlsafe_b64encode(b'{"a": 1}').decode(),
        "A" * 201,
        # Well formed JSON of the wrong shape or out of range (evaluation 1 of 1.8: these were 500s).
        base64.urlsafe_b64encode(b'["2020-01-01T00:00:00+00:00",123]').decode(),
        base64.urlsafe_b64encode(b'["2020-01-01T00:00:00+00:00",true]').decode(),
        base64.urlsafe_b64encode(b'["2020-01-01T00:00:00+00:00",["a"]]').decode(),
        base64.urlsafe_b64encode(b'[123,"%s"]' % str(uuid.uuid4()).encode()).decode(),
        base64.urlsafe_b64encode(b'["9999-12-31T23:59:59-14:00","%s"]' % str(uuid.uuid4()).encode()).decode(),
        base64.urlsafe_b64encode(b'["0001-01-01T00:00:00+14:00","%s"]' % str(uuid.uuid4()).encode()).decode(),
        base64.urlsafe_b64encode(b'["2020-01-01T00:00:00+00:00","%s"]' % str(uuid.uuid4()).upper().encode()).decode(),
        base64.urlsafe_b64encode(b'["2020-01-01T00:00:00+00:00","a","b"]').decode(),
        base64.urlsafe_b64encode(b"\xff\xfe").decode(),
        "abc=",
    ],
)
def test_anything_else_is_refused_as_a_cursor(cursor: str) -> None:
    with pytest.raises(ValidationFailed):
        decode_cursor(cursor)


# Names.


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Star  Health ", "Star Health"),
        ("a\x00b\tc\nd", "a b c d"),
        ("\x07", ""),
        ("Care", "Care"),
        ("\u202eRTL \u200b zero", "RTL zero"),
        ("\ufeff\u2066Plan\u2069", "Plan"),
        ("स्टार हेल्थ", "स्टार हेल्थ"),
    ],
)
def test_names_are_trimmed_and_lose_control_characters(raw: str, expected: str) -> None:
    assert clean_name(raw) == expected


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("Care Supreme wording.pdf", "Care Supreme wording"),
        ("POLICY.PDF", "POLICY"),
        (".pdf", DEFAULT_NAME),
        ("x" * 300 + ".pdf", "x" * 120),
    ],
)
def test_an_upload_is_named_after_its_file(filename: str, expected: str) -> None:
    assert name_from_file(filename) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "../etc/passwd",
        str(MIXED).upper(),
        MIXED.hex,
        f"{{{MIXED}}}",
        f"urn:uuid:{MIXED}",
    ],
)
def test_only_the_canonical_spelling_of_an_id_is_found(raw: str) -> None:
    with pytest.raises(NotFound):
        parse_policy_id(raw)


def test_a_canonical_id_is_parsed() -> None:
    assert parse_policy_id(str(uuid.UUID(int=1))) == uuid.UUID(int=1)


# Listing.


async def test_list_asks_for_one_extra_row_to_know_about_the_next_page() -> None:
    owner = uuid.uuid4()
    svc, library, _ = service(owner)
    library.rows = [view(3), view(2), view(1)]
    page = await svc.list(session(owner), None, 2)
    assert library.pages == [{"user_id": owner, "after": None, "size": 3}]
    assert [p.name for p in page.items] == ["P3", "P2"]
    assert page.next_cursor is not None
    assert decode_cursor(page.next_cursor) == PageKey(created_at=view(2).created_at, id=page.items[-1].id)


async def test_the_last_page_has_no_cursor() -> None:
    owner = uuid.uuid4()
    svc, library, _ = service(owner)
    library.rows = [view(1)]
    assert (await svc.list(session(owner), None, 2)).next_cursor is None
    library.rows = []
    assert (await svc.list(session(owner), None, 2)).next_cursor is None


async def test_a_cursor_is_passed_on_as_the_page_key() -> None:
    owner = uuid.uuid4()
    svc, library, _ = service(owner)
    key = PageKey(created_at=NOW, id=uuid.uuid4())
    await svc.list(session(owner), encode_cursor(key), 5)
    assert library.pages[0]["after"] == key


# Deleting.


async def test_delete_removes_vectors_and_files_before_rows_then_vectors_again(tmp_path: Path) -> None:
    owner = uuid.uuid4()
    files = [StoredFile(document_id=uuid.uuid4(), storage_key="k1")]
    svc, library, log = service(owner, files)
    await svc.delete(session(owner), library.policy_id, "rid-1")
    assert log == [f"vectors:{owner}", "file:k1", "rows:rid-1", f"vectors:{owner}"]


async def test_someone_elses_policy_is_not_found_and_nothing_is_deleted() -> None:
    owner = uuid.uuid4()
    svc, library, log = service(owner, [StoredFile(document_id=uuid.uuid4(), storage_key="k1")])
    with pytest.raises(NotFound):
        await svc.delete(session(), library.policy_id, None)
    with pytest.raises(NotFound):
        await svc.delete(session(owner), uuid.uuid4(), None)
    assert log == []


async def test_get_and_rename_of_a_missing_policy_are_not_found() -> None:
    owner = uuid.uuid4()
    svc, _, _ = service(owner)
    with pytest.raises(NotFound):
        await svc.get(session(owner), uuid.uuid4())
    with pytest.raises(NotFound):
        await svc.rename(session(owner), uuid.uuid4(), "New", None)
