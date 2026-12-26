"""Accept a PDF upload for a session: validate, store, record its policy and document, queue ingestion."""

import hashlib
import re
from collections.abc import AsyncIterator, Callable
from pathlib import PurePath

from policylens.domain.errors import InvalidInput
from policylens.domain.models import AnonymousSession, UploadAccepted
from policylens.domain.ports import JobQueue, PolicyStore, UploadStore
from policylens.services.limits import UsageLimits
from policylens.services.policies import name_from_file

INGEST_EVENT = "rag/ingest_pdf"
_PDF_MAGIC = b"%PDF-"
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def safe_source_id(filename: str) -> str:
    return _UNSAFE.sub("_", PurePath(filename).name) or "document.pdf"


def display_name(filename: str) -> str:
    """The name shown in citations: the file's own name without any path or control characters, at most
    255 characters. It is kept on the document row and never sent to background jobs."""
    name = " ".join(_CONTROL.sub(" ", PurePath(filename).name).split())
    return name[:255] or "document.pdf"


async def _hashed(content: AsyncIterator[bytes], update: Callable[[bytes], object]) -> AsyncIterator[bytes]:
    async for chunk in content:
        update(chunk)
        yield chunk


class IngestService:
    def __init__(
        self,
        uploads: UploadStore,
        policies: PolicyStore,
        queue: JobQueue,
        limits: UsageLimits,
        max_bytes: int,
        policy_limit: int,
    ) -> None:
        self._uploads = uploads
        self._policies = policies
        self._queue = queue
        self._limits = limits
        self._max_bytes = max_bytes
        self._policy_limit = policy_limit

    async def submit(
        self,
        session: AnonymousSession,
        ip: str | None,
        filename: str | None,
        content: AsyncIterator[bytes],
        *,
        request_id: str | None = None,
    ) -> UploadAccepted:
        name = PurePath(filename or "document.pdf").name
        if not name.lower().endswith(".pdf"):
            raise InvalidInput("Only PDF files are supported")
        digest = hashlib.sha256()
        path = await self._uploads.save(_hashed(content, digest.update), self._max_bytes)
        try:
            if self._uploads.read_head(path, len(_PDF_MAGIC)) != _PDF_MAGIC:
                raise InvalidInput("File is not a valid PDF")
            sha256 = digest.hexdigest()
            # A duplicate or an upload over the cap is refused before it counts against the rate limit.
            await self._policies.check_can_add(session.user_id, sha256=sha256, limit=self._policy_limit)
            await self._limits.check_upload(session.id, ip)
            # Committed first, so the job always finds the rows; undone if the event can't be queued.
            created = await self._policies.add_policy_with_document(
                session.user_id,
                storage_key=path.name,
                sha256=sha256,
                filename=display_name(name),
                limit=self._policy_limit,
                name=name_from_file(display_name(name)),
                request_id=request_id,
            )
            try:
                # Only ids: Inngest keeps event data beyond the reach of "Delete my data" and the sweep.
                event_id = await self._queue.send(
                    INGEST_EVENT,
                    {
                        "user_id": str(session.user_id),
                        "policy_id": str(created.policy_id),
                        "document_id": str(created.document_id),
                    },
                )
            except BaseException:
                await self._policies.remove_upload(session.user_id, created.policy_id)
                raise
        except BaseException:
            self._uploads.delete(path)
            raise
        return UploadAccepted(event_id=event_id, policy_id=created.policy_id, document_id=created.document_id)
