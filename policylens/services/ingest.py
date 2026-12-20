"""Accept a PDF upload: validate, store, and queue it for ingestion."""

import re
from collections.abc import AsyncIterator
from pathlib import PurePath

from policylens.domain.errors import InvalidInput, ServiceError
from policylens.domain.ports import JobQueue, UploadStore

INGEST_EVENT = "rag/ingest_pdf"
_PDF_MAGIC = b"%PDF-"
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_source_id(filename: str) -> str:
    return _UNSAFE.sub("_", PurePath(filename).name) or "document.pdf"


class IngestService:
    def __init__(self, uploads: UploadStore, queue: JobQueue, max_bytes: int) -> None:
        self._uploads = uploads
        self._queue = queue
        self._max_bytes = max_bytes

    async def submit(self, filename: str | None, content: AsyncIterator[bytes]) -> str:
        name = PurePath(filename or "document.pdf").name
        if not name.lower().endswith(".pdf"):
            raise InvalidInput("Only PDF files are supported")
        path = await self._uploads.save(content, self._max_bytes)
        try:
            if self._uploads.read_head(path, len(_PDF_MAGIC)) != _PDF_MAGIC:
                raise InvalidInput("File is not a valid PDF")
            return await self._queue.send(INGEST_EVENT, {"pdf_path": str(path), "source_id": safe_source_id(name)})
        except ServiceError:
            self._uploads.delete(path)
            raise
