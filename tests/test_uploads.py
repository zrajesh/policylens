"""UploadService (1.9) against in-memory fakes: declaration checks, session scoping, what complete checks,
and what is undone when a step fails."""

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from policylens.adapters.ratelimit import InMemoryRateLimiter
from policylens.domain.errors import (
    DuplicateDocument,
    FileTooLarge,
    HashMismatch,
    NotAPdf,
    NotFound,
    RateLimited,
    SizeMismatch,
    Unauthenticated,
    UploadClosed,
    UploadMissing,
    UpstreamUnavailable,
)
from policylens.domain.models import UploadTicket
from policylens.services.limits import Limits, UsageLimits
from policylens.services.uploads import (
    DOCUMENT_UPLOADED,
    LINK_EXPIRED,
    LINK_TTL,
    NOT_RECEIVED,
    UploadService,
    check_arrived,
    human_size,
    is_pdf_type,
    parse_document_id,
)
from tests.fakes import USER_A, USER_B, FakeDocumentUploads, FakeQueue, FakeStorage, anon_session

PDF = b"%PDF-1.7 synthetic policy wording"
POLICY_A = uuid.uuid4()
POLICY_B = uuid.uuid4()
NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def usage(per_session: int = 100) -> UsageLimits:
    return UsageLimits(
        InMemoryRateLimiter(),
        Limits(
            window_s=3600,
            uploads_per_session=per_session,
            uploads_per_ip=100,
            questions_per_session=100,
            questions_per_ip=100,
            sessions_per_ip=100,
        ),
    )


class World:
    def __init__(self, *, max_bytes: int = 1024, per_session: int = 100, queue_fails: bool = False) -> None:
        self.documents = FakeDocumentUploads(policies=[(USER_A, POLICY_A), (USER_B, POLICY_B)])
        self.storage = FakeStorage()
        self.queue = FakeQueue(fail=queue_fails)
        self.clock = Clock()
        self.sessions = {USER_A: anon_session(USER_A), USER_B: anon_session(USER_B)}
        self.service = UploadService(
            self.documents, self.storage, self.queue, usage(per_session), max_bytes, 3, clock=self.clock
        )

    async def start(self, content: bytes = PDF, user: uuid.UUID = USER_A, **overrides: object) -> UploadTicket:
        values: dict[str, object] = {
            "filename": "Policy wording.pdf",
            "size_bytes": len(content),
            "sha256": sha(content),
            "content_type": "application/pdf",
            "request_id": "req-1",
        } | overrides
        policy = values.pop("policy_id", POLICY_A if user == USER_A else POLICY_B)
        return await self.service.start(self.sessions[user], "198.18.0.1", policy, **values)  # type: ignore[arg-type]

    def arrive(self, ticket: UploadTicket, content: bytes) -> str:
        key = self.documents.rows[ticket.document_id]["storage_key"]
        self.storage.objects[key] = content
        return str(key)

    async def complete(self, ticket: UploadTicket, user: uuid.UUID = USER_A):  # type: ignore[no-untyped-def]
        return await self.service.complete(self.sessions[user], ticket.document_id, request_id="req-2")

    def row(self, ticket: UploadTicket) -> dict[str, object]:
        return self.documents.rows[ticket.document_id]


# Start.


async def test_start_declares_a_document_and_signs_a_ten_minute_put_link() -> None:
    world = World()
    ticket = await world.start()
    assert ticket.status == "awaiting_upload"
    assert ticket.policy_id == POLICY_A
    assert ticket.upload.method == "PUT"
    assert ticket.upload.headers == {"Content-Type": "application/pdf"}
    assert ticket.upload.expires_at == NOW + timedelta(minutes=10)
    row = world.row(ticket)
    assert str(row["storage_key"]).startswith(f"uploads/{USER_A}/") and str(row["storage_key"]).endswith(".pdf")
    assert str(row["storage_key"]) in ticket.upload.url
    assert f"expires_s={int(LINK_TTL.total_seconds())}" in ticket.upload.url
    assert (row["filename"], row["size_bytes"], row["sha256"]) == ("Policy wording.pdf", len(PDF), sha(PDF))
    assert world.documents.audit == [("document.create", ticket.document_id, "req-1")]
    assert world.queue.sent == []  # nothing is queued before the file is checked


async def test_each_declaration_gets_its_own_storage_key() -> None:
    world = World()
    a = await world.start(PDF + b"a")
    b = await world.start(PDF + b"b")
    assert world.row(a)["storage_key"] != world.row(b)["storage_key"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"content_type": "text/plain"},
        {"content_type": "application/pdfx"},
        {"filename": "notes.txt"},
        {"filename": "policy.pdf.exe"},
        {"filename": "../../etc/passwd"},
    ],
)
async def test_start_refuses_a_declared_non_pdf(overrides: dict[str, object]) -> None:
    world = World()
    with pytest.raises(NotAPdf, match="PDF"):
        await world.start(PDF, **overrides)  # type: ignore[arg-type]
    assert world.documents.rows == {}


@pytest.mark.parametrize("content_type", ["application/pdf", "APPLICATION/PDF", "application/pdf; charset=binary"])
def test_pdf_content_types(content_type: str) -> None:
    assert is_pdf_type(content_type)


async def test_start_refuses_a_declared_size_over_the_limit_and_accepts_the_limit() -> None:
    world = World(max_bytes=1024)
    with pytest.raises(FileTooLarge, match="1 KB"):
        await world.start(size_bytes=1025)
    await world.start(size_bytes=1024)


async def test_start_on_another_sessions_policy_or_an_unknown_one_is_not_found() -> None:
    world = World()
    for policy in (POLICY_B, uuid.uuid4()):
        with pytest.raises(NotFound, match="policy"):
            await world.start(policy_id=policy)
    assert world.documents.rows == {}


async def test_start_for_a_deleted_user_is_unauthenticated() -> None:
    world = World()
    world.documents.known_users.clear()
    with pytest.raises(Unauthenticated):
        await world.start()


async def test_a_declared_duplicate_is_reported_before_it_uses_upload_quota() -> None:
    world = World(per_session=2)
    first = await world.start()
    world.arrive(first, PDF)
    await world.complete(first)
    for _ in range(3):
        with pytest.raises(DuplicateDocument) as caught:
            await world.start(filename="copy.pdf")
        assert caught.value.details == {"policy_id": str(POLICY_A), "document_id": str(first.document_id)}
    await world.start(PDF + b" another")  # the quota still has room


async def test_start_is_rate_limited_per_session() -> None:
    world = World(per_session=1)
    await world.start()
    with pytest.raises(RateLimited):
        await world.start(PDF + b" another")


async def test_the_same_file_in_another_session_is_not_a_duplicate() -> None:
    world = World()
    a = await world.start()
    world.arrive(a, PDF)
    await world.complete(a)
    b = await world.start(user=USER_B)
    world.arrive(b, PDF)
    assert (await world.complete(b, user=USER_B)).document_id == b.document_id


# Complete.


async def test_complete_keeps_the_file_and_queues_only_ids() -> None:
    world = World()
    ticket = await world.start()
    world.arrive(ticket, PDF)
    accepted = await world.complete(ticket)
    assert (accepted.policy_id, accepted.document_id) == (POLICY_A, ticket.document_id)
    [(name, data)] = world.queue.sent
    assert name == DOCUMENT_UPLOADED == "document/uploaded"
    assert data == {
        "user_id": str(USER_A),
        "policy_id": str(POLICY_A),
        "document_id": str(ticket.document_id),
        # Repeated completes of one upload share this key, so Inngest drops them (1.10).
        "ingest_key": str(ticket.document_id),
    }
    assert world.row(ticket)["status"] == "uploaded"
    assert ("document.upload", ticket.document_id, "req-2") in world.documents.audit
    # The checked bytes are kept under a new key no upload link can reach; the upload key is emptied.
    kept = str(world.row(ticket)["storage_key"])
    assert kept.startswith(f"documents/{USER_A}/")
    assert world.storage.objects == {kept: PDF}


async def test_a_put_to_the_link_after_complete_cannot_change_the_kept_file() -> None:
    world = World()
    ticket = await world.start()
    upload = world.arrive(ticket, PDF)
    await world.complete(ticket)
    kept = str(world.row(ticket)["storage_key"])
    world.storage.objects[upload] = b"MZ" + b"x" * 5000  # the link is still valid for a while
    assert world.storage.objects[kept] == PDF
    await world.complete(ticket)  # a retry changes nothing either
    assert world.storage.objects[kept] == PDF


async def test_complete_before_the_file_arrives_changes_nothing() -> None:
    world = World()
    ticket = await world.start()
    with pytest.raises(UploadMissing) as caught:
        await world.complete(ticket)
    assert caught.value.message == NOT_RECEIVED
    assert world.row(ticket)["status"] == "awaiting_upload"


async def test_complete_after_the_link_expired_without_a_file_fails_the_document() -> None:
    world = World()
    ticket = await world.start()
    world.clock.now = NOW + timedelta(minutes=10)
    with pytest.raises(UploadMissing) as caught:
        await world.complete(ticket)
    assert caught.value.message == LINK_EXPIRED
    assert (world.row(ticket)["status"], world.row(ticket)["error"]) == ("failed", LINK_EXPIRED)


@pytest.mark.parametrize(
    ("declared", "sent", "error"),
    [
        (PDF, b"x" * 1025, FileTooLarge),
        (PDF, PDF + b"!", SizeMismatch),
        (b"MZ" + PDF[2:], b"MZ" + PDF[2:], NotAPdf),
        (PDF, PDF[:-1] + b"?", HashMismatch),
    ],
)
async def test_complete_rejects_what_does_not_match_and_deletes_it(
    declared: bytes, sent: bytes, error: type[Exception]
) -> None:
    world = World(max_bytes=1024)
    ticket = await world.start(declared, sha256=sha(declared))
    key = world.arrive(ticket, sent)
    with pytest.raises(error) as caught:
        await world.complete(ticket)
    assert key not in world.storage.objects
    row = world.row(ticket)
    assert (row["status"], row["error"]) == ("failed", str(caught.value))
    assert world.queue.sent == []


def test_checks_run_in_order_size_limit_then_declared_size_then_header_then_hash() -> None:
    with pytest.raises(FileTooLarge):
        check_arrived(b"MZ" * 600, declared_size=3, declared_sha256="0" * 64, limit=1024)
    with pytest.raises(SizeMismatch):
        check_arrived(b"MZ", declared_size=3, declared_sha256="0" * 64, limit=1024)
    with pytest.raises(NotAPdf):
        check_arrived(b"MZ", declared_size=2, declared_sha256="0" * 64, limit=1024)
    with pytest.raises(HashMismatch):
        check_arrived(PDF, declared_size=len(PDF), declared_sha256="0" * 64, limit=1024)
    check_arrived(PDF, declared_size=len(PDF), declared_sha256=sha(PDF), limit=len(PDF))


async def test_a_duplicate_that_raced_past_the_declaration_is_reported_on_complete() -> None:
    world = World()
    a, b = await world.start(), await world.start()
    world.arrive(a, PDF)
    key_b = world.arrive(b, PDF)
    await world.complete(a)
    with pytest.raises(DuplicateDocument) as caught:
        await world.complete(b)
    assert caught.value.details == {"policy_id": str(POLICY_A), "document_id": str(a.document_id)}
    assert world.row(b)["status"] == "failed"
    assert key_b not in world.storage.objects
    assert list(world.storage.objects) == [world.row(a)["storage_key"]]
    assert len(world.queue.sent) == 1


async def test_completing_again_is_a_harmless_retry() -> None:
    world = World()
    ticket = await world.start()
    world.arrive(ticket, PDF)
    first = await world.complete(ticket)
    again = await world.complete(ticket)
    assert (again.policy_id, again.document_id) == (POLICY_A, ticket.document_id)
    # Until ingestion starts, completing again queues the same ids again (the caller may never have
    # got the first event): ingestion is idempotent and Inngest drops the repeat for that document.
    assert first.event_id and again.event_id
    assert [data for _, data in world.queue.sent] == [world.queue.sent[0][1]] * 2
    world.row(ticket)["status"] = "indexing"
    assert (await world.complete(ticket)).event_id is None
    assert len(world.queue.sent) == 2


async def test_completing_a_rejected_upload_is_refused() -> None:
    world = World()
    ticket = await world.start()
    world.arrive(ticket, PDF + b"!")
    with pytest.raises(SizeMismatch):
        await world.complete(ticket)
    with pytest.raises(UploadClosed):
        await world.complete(ticket)


async def test_another_session_cannot_complete_the_upload() -> None:
    world = World()
    ticket = await world.start()
    world.arrive(ticket, PDF)
    with pytest.raises(NotFound):
        await world.complete(ticket, user=USER_B)
    assert world.row(ticket)["status"] == "awaiting_upload"


async def test_when_the_event_cant_be_queued_complete_can_be_retried() -> None:
    world = World(queue_fails=True)
    ticket = await world.start()
    world.arrive(ticket, PDF)
    with pytest.raises(UpstreamUnavailable):
        await world.complete(ticket)
    assert world.row(ticket)["status"] == "awaiting_upload"
    assert all(action != "document.upload" for action, *_ in world.documents.audit)
    world.queue.fail = False
    assert (await world.complete(ticket)).document_id == ticket.document_id
    assert world.row(ticket)["status"] == "uploaded"


@pytest.mark.parametrize("raw", ["nope", str(uuid.uuid4()).upper(), "", "1" * 36])
def test_a_malformed_document_id_is_not_found(raw: str) -> None:
    with pytest.raises(NotFound):
        parse_document_id(raw)


@pytest.mark.parametrize(
    ("size", "text"),
    [(25 * 1024 * 1024, "25 MB"), (64 * 1024, "64 KB"), (10, "10 bytes"), (27_268_400, "26 MB"), (1_572_864, "1.5 MB")],
)
def test_sizes_read_plainly(size: int, text: str) -> None:
    assert human_size(size) == text


# Regressions from the third evaluation of 1.9.


async def test_a_storage_error_cleaning_up_never_leaves_a_kept_document_unqueued() -> None:
    world = World()
    ticket = await world.start()
    upload_key = world.arrive(ticket, PDF)
    world.storage.fail = True  # deleting the upload object fails
    accepted = await world.complete(ticket)
    assert accepted.event_id is not None
    assert world.row(ticket)["status"] == "uploaded"
    assert len(world.queue.sent) == 1
    assert upload_key in world.storage.objects  # left behind; "Delete my data" removes it by prefix


async def test_a_retried_complete_queues_a_kept_document_that_never_got_its_event() -> None:
    world = World(queue_fails=True)
    ticket = await world.start()
    world.arrive(ticket, PDF)

    async def crashed(user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        return None  # the request died after the file was kept: nothing reopened it

    world.documents.reopen = crashed  # type: ignore[method-assign]
    with pytest.raises(UpstreamUnavailable):
        await world.complete(ticket)
    assert world.row(ticket)["status"] == "uploaded"
    world.queue.fail = False
    accepted = await world.complete(ticket)
    assert accepted.event_id is not None
    assert [name for name, _ in world.queue.sent] == ["document/uploaded"]
    assert world.row(ticket)["status"] == "uploaded"


async def test_sizes_that_round_alike_are_given_in_bytes() -> None:
    world = World(max_bytes=10_000)
    content = PDF + b"x" * 3000
    ticket = await world.start(content, size_bytes=len(content) + 3)
    world.arrive(ticket, content)
    with pytest.raises(SizeMismatch) as err:
        await world.complete(ticket)
    assert f"{len(content):,} bytes" in err.value.message
    assert f"{len(content) + 3:,} bytes" in err.value.message


async def test_an_object_far_larger_than_declared_is_refused_without_being_read_whole() -> None:
    """Fourth evaluation: a signed PUT can't cap the size, so complete reads at most the limit."""
    world = World(max_bytes=1024)
    ticket = await world.start()
    key = world.arrive(ticket, PDF + b"x" * 5000)
    with pytest.raises(FileTooLarge) as err:
        await world.complete(ticket)
    assert "Files can be up to 1 KB" in err.value.message
    assert world.row(ticket)["status"] == "failed"
    assert key not in world.storage.objects
    assert world.queue.sent == []
