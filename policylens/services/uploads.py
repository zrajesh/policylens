"""Direct upload to storage (feature 1.9).

The browser never sends a file through the API. It declares the file (name, size, SHA-256, type) and
gets a signed upload URL valid for 10 minutes, PUTs the file straight to storage, then calls complete.
Complete reads what arrived and checks its size, PDF header and SHA-256 against the declaration before
the document is kept and document/uploaded is emitted with ids only.
"""

import hashlib
import logging
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import PurePath

from policylens.domain.errors import (
    LINK_EXPIRED_MESSAGE,
    DuplicateDocument,
    FileTooLarge,
    HashMismatch,
    NotAPdf,
    NotFound,
    PayloadTooLarge,
    SizeMismatch,
    UploadClosed,
    UploadMissing,
    UploadRejected,
)
from policylens.domain.models import (
    Acceptance,
    AnonymousSession,
    ExistingDocument,
    PendingUpload,
    UploadAccepted,
    UploadLink,
    UploadTicket,
)
from policylens.domain.ports import DocumentRetries, DocumentUploads, JobQueue, ObjectStorage
from policylens.services.limits import UsageLimits
from policylens.services.policies import POLICY_NOT_FOUND, canonical_uuid

log = logging.getLogger("policylens.uploads")

DOCUMENT_UPLOADED = "document/uploaded"
PDF_TYPE = "application/pdf"
PDF_MAGIC = b"%PDF-"
LINK_TTL = timedelta(minutes=10)
AWAITING_UPLOAD = "awaiting_upload"
UPLOADED = "uploaded"
FAILED = "failed"

DOCUMENT_NOT_FOUND = "We couldn't find that document."
NOT_A_PDF = "Only PDF files can be added. Choose the policy document as a PDF."
NOT_A_PDF_INSIDE = "This file isn't a PDF, even though its name says so. Choose the policy document as a PDF."
CHANGED_ON_THE_WAY = "The file changed on the way: its checksum doesn't match the file you chose. Upload it again."
NOT_RECEIVED = "We haven't received the file yet. Wait for the upload to finish, then try again."
LINK_EXPIRED = LINK_EXPIRED_MESSAGE
ALREADY_CLOSED = "This upload was already checked and can't be completed again. Add the file again."

_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def _rounded(value: float) -> str:
    return f"{value:.1f}".removesuffix(".0")


def human_size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{_rounded(size / (1024 * 1024))} MB"
    if size >= 1024:
        return f"{_rounded(size / 1024)} KB"
    return f"{size} bytes"


def upload_key(user_id: uuid.UUID) -> str:
    """Where the browser PUTs a file: written only through a signed link, never read once checked."""
    return f"uploads/{user_id}/{uuid.uuid4().hex}.pdf"


def kept_key(user_id: uuid.UUID) -> str:
    """Where a checked file is kept: no upload link can ever write here."""
    return f"documents/{user_id}/{uuid.uuid4().hex}.pdf"


def user_prefixes(user_id: uuid.UUID) -> tuple[str, str]:
    """Every object a user owns lives under one of these, so "Delete my data" can remove them all."""
    return f"uploads/{user_id}/", f"documents/{user_id}/"


def display_name(filename: str) -> str:
    """The name shown in citations: the file's own name without any path or control characters, at most
    255 characters. It is kept on the document row and never sent to background jobs."""
    name = " ".join(_CONTROL.sub(" ", PurePath(filename).name).split())
    return name[:255] or "document.pdf"


def parse_document_id(raw: str) -> uuid.UUID:
    """A malformed id is answered like an unknown one."""
    try:
        return canonical_uuid(raw)
    except ValueError:
        raise NotFound(DOCUMENT_NOT_FOUND) from None


def is_pdf_type(content_type: str) -> bool:
    return content_type.split(";", 1)[0].strip().lower() == PDF_TYPE


def too_large(size: int, limit: int) -> FileTooLarge:
    return FileTooLarge(f"This file is {human_size(size)}. Files can be up to {human_size(limit)}.")


def larger_than(limit: int) -> str:
    return f"This file is larger than {human_size(limit)}. Files can be up to {human_size(limit)}."


def duplicate(found: ExistingDocument) -> DuplicateDocument:
    return DuplicateDocument.of(found.policy_id, found.document_id)


def check_arrived(content: bytes, *, declared_size: int | None, declared_sha256: str, limit: int) -> None:
    """Raise the first reason the arrived file can't be kept: too large, not the declared size, not a
    PDF, or not the declared bytes."""
    if len(content) > limit:
        raise too_large(len(content), limit)
    if declared_size is not None and len(content) != declared_size:
        got, chose = human_size(len(content)), human_size(declared_size)
        if got == chose:  # rounded alike: say it in bytes, so the two sizes never read the same
            got, chose = f"{len(content):,} bytes", f"{declared_size:,} bytes"
        raise SizeMismatch(f"The file we received is {got}, but the file you chose is {chose}. Upload it again.")
    if not content.startswith(PDF_MAGIC):
        raise NotAPdf(NOT_A_PDF_INSIDE)
    if hashlib.sha256(content).hexdigest() != declared_sha256:
        raise HashMismatch(CHANGED_ON_THE_WAY)


def ingest_event(
    user_id: uuid.UUID, policy_id: uuid.UUID, document_id: uuid.UUID, *, ingest_key: str
) -> dict[str, str]:
    """document/uploaded carries ids only: Inngest keeps event data beyond the reach of "Delete my data"
    and the sweep. `ingest_key` is the document id for the upload and a fresh id for each Retry, so
    Inngest drops repeated completes but never a Retry."""
    return {
        "user_id": str(user_id),
        "policy_id": str(policy_id),
        "document_id": str(document_id),
        "ingest_key": ingest_key,
    }


def utcnow() -> datetime:
    return datetime.now(UTC)


class UploadService:
    def __init__(
        self,
        documents: DocumentUploads,
        storage: ObjectStorage,
        queue: JobQueue,
        limits: UsageLimits,
        max_bytes: int,
        policy_limit: int,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._documents = documents
        self._storage = storage
        self._queue = queue
        self._limits = limits
        self._max_bytes = max_bytes
        self._policy_limit = policy_limit
        self._clock = clock

    async def start(
        self,
        session: AnonymousSession,
        ip: str | None,
        policy_id: uuid.UUID,
        *,
        filename: str,
        size_bytes: int,
        sha256: str,
        content_type: str,
        request_id: str | None,
    ) -> UploadTicket:
        """Declare a file for one of the session's policies and sign where the browser PUTs it."""
        name = display_name(filename)
        if not name.lower().endswith(".pdf") or not is_pdf_type(content_type):
            raise NotAPdf(NOT_A_PDF)
        if size_bytes > self._max_bytes:
            raise too_large(size_bytes, self._max_bytes)
        # A duplicate is reported before the upload counts against the rate limit.
        if (found := await self._documents.existing(session.user_id, sha256)) is not None:
            raise duplicate(found)
        await self._limits.check_upload(session.id, ip)
        storage_key = upload_key(session.user_id)
        expires_at = self._clock() + LINK_TTL
        document_id = await self._documents.declare(
            session.user_id,
            policy_id,
            storage_key=storage_key,
            filename=name,
            sha256=sha256,
            size_bytes=size_bytes,
            expires_at=expires_at,
            limit=self._policy_limit,
            request_id=request_id,
        )
        if document_id is None:
            raise NotFound(POLICY_NOT_FOUND)
        url = self._storage.presign_put(storage_key, PDF_TYPE, int(LINK_TTL.total_seconds()))
        return UploadTicket(
            document_id=document_id,
            policy_id=policy_id,
            status=AWAITING_UPLOAD,
            upload=UploadLink(url=url, method="PUT", headers={"Content-Type": PDF_TYPE}, expires_at=expires_at),
        )

    async def complete(
        self, session: AnonymousSession, document_id: uuid.UUID, *, request_id: str | None
    ) -> UploadAccepted:
        """Check the file that reached storage, keep it, and queue its ingestion."""
        user_id = session.user_id
        pending = await self._documents.pending(user_id, document_id)
        if pending is None:
            raise NotFound(DOCUMENT_NOT_FOUND)
        if pending.status == FAILED:
            raise UploadClosed(LINK_EXPIRED if pending.error == LINK_EXPIRED else ALREADY_CLOSED)
        if pending.status == UPLOADED:
            # Kept, but ingestion may never have been queued (the request failed after the file was
            # kept). Queue it again: ingestion is idempotent and a repeated event is dropped.
            return await self._queue_ingestion(user_id, pending.policy_id, document_id, reopen=False)
        if pending.status != AWAITING_UPLOAD:
            # Already being read (or read): completing again is a harmless retry and queues nothing more.
            return UploadAccepted(event_id=None, policy_id=pending.policy_id, document_id=document_id)
        content = await self._arrived(user_id, pending)
        outcome = await self._keep(user_id, pending, content, request_id)
        if outcome.duplicate_of is not None:
            raise duplicate(outcome.duplicate_of)
        if not outcome.accepted:
            # Another complete for this document got there first.
            return UploadAccepted(event_id=None, policy_id=pending.policy_id, document_id=document_id)
        accepted = await self._queue_ingestion(user_id, pending.policy_id, document_id, reopen=True)
        await self._discard(pending.storage_key)
        return accepted

    async def _queue_ingestion(
        self, user_id: uuid.UUID, policy_id: uuid.UUID, document_id: uuid.UUID, *, reopen: bool
    ) -> UploadAccepted:
        data = ingest_event(user_id, policy_id, document_id, ingest_key=str(document_id))
        try:
            # Only ids: Inngest keeps event data beyond the reach of "Delete my data" and the sweep.
            event_id = await self._queue.send(DOCUMENT_UPLOADED, data)
        except BaseException:
            if reopen:
                await self._documents.reopen(user_id, document_id)
            raise
        return UploadAccepted(event_id=event_id, policy_id=policy_id, document_id=document_id)

    async def _discard(self, key: str) -> None:
        """Delete the upload object once its bytes are kept elsewhere. Best effort: the kept file is what
        is read, so a storage error here must not fail the upload (the object is a harmless orphan)."""
        try:
            await self._storage.delete(key)
        except Exception as exc:
            log.warning("upload object not deleted", extra={"error_type": type(exc).__name__})

    async def _arrived(self, user_id: uuid.UUID, pending: PendingUpload) -> bytes:
        """The file that reached storage, once it passed every check. A rejected file is deleted."""
        try:
            # At most the limit (plus one byte to tell): a signed PUT can't cap what is uploaded.
            content = await self._storage.get(pending.storage_key, max_bytes=self._max_bytes)
        except PayloadTooLarge as big:
            rejected = too_large(big.size, self._max_bytes) if big.size else FileTooLarge(larger_than(self._max_bytes))
            await self._storage.delete(pending.storage_key)
            await self._documents.reject(user_id, pending.document_id, rejected.message)
            raise rejected from None
        except NotFound:
            if pending.upload_expires_at is not None and pending.upload_expires_at <= self._clock():
                await self._documents.reject(user_id, pending.document_id, LINK_EXPIRED)
                raise UploadMissing(LINK_EXPIRED) from None
            raise UploadMissing(NOT_RECEIVED) from None
        try:
            check_arrived(
                content, declared_size=pending.size_bytes, declared_sha256=pending.sha256, limit=self._max_bytes
            )
        except UploadRejected as rejected:
            await self._storage.delete(pending.storage_key)
            await self._documents.reject(user_id, pending.document_id, rejected.message)
            raise
        return content

    async def _keep(
        self, user_id: uuid.UUID, pending: PendingUpload, content: bytes, request_id: str | None
    ) -> Acceptance:
        """Write the checked bytes where no upload link can write, so what is ingested is what was
        checked, then record that key. The upload object is deleted after ingestion is queued."""
        final_key = kept_key(user_id)
        await self._storage.put(final_key, content, PDF_TYPE)
        try:
            outcome = await self._documents.accept(
                user_id, pending.document_id, storage_key=final_key, request_id=request_id
            )
        except BaseException:
            await self._storage.delete(final_key)
            raise
        if not outcome.accepted:
            await self._storage.delete(final_key)
            await self._discard(pending.storage_key)
        return outcome


class RetryService:
    """Read a document whose ingestion failed again (1.10)."""

    def __init__(self, retries: DocumentRetries, queue: JobQueue, limits: UsageLimits, policy_limit: int) -> None:
        self._retries = retries
        self._queue = queue
        self._limits = limits
        self._policy_limit = policy_limit

    async def retry(self, session: AnonymousSession, ip: str | None, document_id: uuid.UUID) -> UploadAccepted:
        """Queue another reading of a failed document. A document that isn't failed queues nothing
        (event_id null); an unsafe file or an upload that never completed is refused (NotRetryable)."""
        user_id = session.user_id
        await self._limits.check_upload(session.id, ip)
        ticket = await self._retries.reopen_failed(user_id, document_id, limit=self._policy_limit)
        if ticket is None:
            raise NotFound(DOCUMENT_NOT_FOUND)
        if ticket.reason is None:
            return UploadAccepted(event_id=None, policy_id=ticket.policy_id, document_id=document_id)
        data = ingest_event(user_id, ticket.policy_id, document_id, ingest_key=uuid.uuid4().hex)
        try:
            event_id = await self._queue.send(DOCUMENT_UPLOADED, data)
        except BaseException:
            await self._retries.restore_failure(user_id, ticket)
            raise
        return UploadAccepted(event_id=event_id, policy_id=ticket.policy_id, document_id=document_id)
