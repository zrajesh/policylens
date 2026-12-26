"""Accept a PDF upload for a session: validate, store, record its policy and document, queue ingestion."""

import hashlib
import re
from collections.abc import AsyncIterator, Callable
from pathlib import PurePath

from policylens.domain.errors import InvalidInput
from policylens.domain.models import AnonymousSession, UploadAccepted
from policylens.domain.ports import JobQueue, PolicyStore, UploadStore
from policylens.services.limits import UsageLimits

INGEST_EVENT = "rag/ingest_pdf"
_PDF_MAGIC = b"%PDF-"
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_source_id(filename: str) -> str:
    return _UNSAFE.sub("_", PurePath(filename).name) or "document.pdf"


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
        self, session: AnonymousSession, ip: str | None, filename: str | None, content: AsyncIterator[bytes]
    ) -> UploadAccepted:
        name = PurePath(filename or "document.pdf").name
        if not name.lower().endswith(".pdf"):
            raise InvalidInput("Only PDF files are supported")
        await self._limits.check_upload(session.id, ip)
        digest = hashlib.sha256()
        path = await self._uploads.save(_hashed(content, digest.update), self._max_bytes)
        try:
            if self._uploads.read_head(path, len(_PDF_MAGIC)) != _PDF_MAGIC:
                raise InvalidInput("File is not a valid PDF")
            # The rows commit only if the event was queued; otherwise they roll back with the file removed.
            async with self._policies.add_policy_with_document(
                session.user_id, storage_key=path.name, sha256=digest.hexdigest(), limit=self._policy_limit
            ) as created:
                event_id = await self._queue.send(
                    INGEST_EVENT,
                    {
                        "user_id": str(session.user_id),
                        "policy_id": str(created.policy_id),
                        "document_id": str(created.document_id),
                        "pdf_path": str(path),
                        "source_id": safe_source_id(name),
                    },
                )
        except BaseException:
            self._uploads.delete(path)
            raise
        return UploadAccepted(event_id=event_id, policy_id=created.policy_id, document_id=created.document_id)
