"""The document viewer's file (1.18): a short-lived signed link to one of the session's own PDFs.

The API never streams the file itself. It checks the document is the session's and ready, then hands
out a GET link signed for LINK_TTL; the browser reads the bytes straight from storage. Another session's
document, an unknown one and one not ready yet are refused alike (404), so their existence never shows.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from policylens.domain.errors import NotFound
from policylens.domain.models import AnonymousSession, DocumentFileLink
from policylens.domain.ports import DocumentFiles, ObjectStorage

# Long enough to fetch a 20 MB file on a slow link, short enough that a copied link soon stops working.
LINK_TTL = timedelta(minutes=2)
DOCUMENT_NOT_FOUND = "Document not found."
FALLBACK_NAME = "Policy document.pdf"


def _now() -> datetime:
    return datetime.now(UTC)


class DocumentFileService:
    def __init__(self, documents: DocumentFiles, storage: ObjectStorage, clock: Callable[[], datetime] = _now) -> None:
        self._documents = documents
        self._storage = storage
        self._clock = clock

    async def file_link(self, session: AnonymousSession, document_id: uuid.UUID) -> DocumentFileLink:
        stored = await self._documents.stored(session.user_id, document_id)
        if stored is None:
            raise NotFound(DOCUMENT_NOT_FOUND)
        expires_at = self._clock() + LINK_TTL
        url = self._storage.presign_get(stored.storage_key, int(LINK_TTL.total_seconds()))
        return DocumentFileLink(
            url=url, expires_at=expires_at, filename=stored.filename or FALLBACK_NAME, pages=stored.pages
        )
