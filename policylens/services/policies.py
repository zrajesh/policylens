"""The policy library: create, list, read, rename and delete a session's policies.

Every call is scoped to the session's user. A policy that belongs to someone else gets the same
NotFound as one that never existed. Deleting a policy removes its vectors and files as well as its rows.
"""

import base64
import binascii
import json
import logging
import re
import uuid
from datetime import datetime

from policylens.domain.errors import NotFound, ValidationFailed
from policylens.domain.models import AnonymousSession, PageKey, PolicyPage, PolicyView
from policylens.domain.ports import PolicyLibrary, UploadStore, VectorStore

log = logging.getLogger(__name__)

NAME_MAX = 120
DEFAULT_NAME = "Untitled policy"
PAGE_DEFAULT = 20
PAGE_MAX = 100
CURSOR_MAX = 200
POLICY_NOT_FOUND = "We couldn't find that policy."
BAD_CURSOR = "This page link is no longer valid. Start again from the first page."
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def clean_name(raw: str) -> str:
    """A policy name with control characters removed and whitespace collapsed (may be empty)."""
    return " ".join(_CONTROL.sub(" ", raw).split())


def name_from_file(filename: str) -> str:
    """The name an uploaded policy starts with: its file name without the .pdf extension."""
    stem = re.sub(r"\.pdf$", "", filename, flags=re.IGNORECASE)
    return clean_name(stem)[:NAME_MAX].strip() or DEFAULT_NAME


def encode_cursor(key: PageKey) -> str:
    raw = json.dumps([key.created_at.isoformat(), str(key.id)], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> PageKey:
    """Raises ValidationFailed for anything encode_cursor did not make."""
    if len(cursor) > CURSOR_MAX:
        raise ValidationFailed(BAD_CURSOR)
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        created_at, key_id = json.loads(raw)
        key = PageKey(created_at=datetime.fromisoformat(created_at), id=uuid.UUID(key_id))
    except (binascii.Error, ValueError, TypeError):
        raise ValidationFailed(BAD_CURSOR) from None
    if key.created_at.tzinfo is None:
        raise ValidationFailed(BAD_CURSOR)
    return key


def parse_policy_id(raw: str) -> uuid.UUID:
    """A malformed id is answered like an unknown one."""
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise NotFound(POLICY_NOT_FOUND) from None


class PolicyService:
    def __init__(self, library: PolicyLibrary, uploads: UploadStore, vectors: VectorStore, policy_limit: int) -> None:
        self._library = library
        self._uploads = uploads
        self._vectors = vectors
        self._policy_limit = policy_limit

    async def create(self, session: AnonymousSession, name: str, request_id: str | None) -> PolicyView:
        return await self._library.create(session.user_id, name=name, limit=self._policy_limit, request_id=request_id)

    async def list(self, session: AnonymousSession, cursor: str | None, size: int = PAGE_DEFAULT) -> PolicyPage:
        after = decode_cursor(cursor) if cursor else None
        # One extra row tells whether another page follows.
        rows = await self._library.page(session.user_id, after=after, size=size + 1)
        items, more = rows[:size], len(rows) > size
        last = items[-1] if items else None
        next_cursor = encode_cursor(PageKey(created_at=last.created_at, id=last.id)) if more and last else None
        return PolicyPage(items=items, next_cursor=next_cursor)

    async def get(self, session: AnonymousSession, policy_id: uuid.UUID) -> PolicyView:
        found = await self._library.get(session.user_id, policy_id)
        if found is None:
            raise NotFound(POLICY_NOT_FOUND)
        return found

    async def rename(
        self, session: AnonymousSession, policy_id: uuid.UUID, name: str, request_id: str | None
    ) -> PolicyView:
        renamed = await self._library.rename(session.user_id, policy_id, name=name, request_id=request_id)
        if renamed is None:
            raise NotFound(POLICY_NOT_FOUND)
        return renamed

    async def delete(self, session: AnonymousSession, policy_id: uuid.UUID, request_id: str | None) -> None:
        """Vectors and files go before the rows, so a failure leaves the policy listed and deletable
        again; vectors are cleared once more afterwards, in case ingestion was writing meanwhile."""
        user_id = session.user_id
        files = await self._library.files(user_id, policy_id)
        if files is None:
            raise NotFound(POLICY_NOT_FOUND)
        for f in files:
            await self._vectors.delete_for_document(user_id, f.document_id)
            self._uploads.delete_key(f.storage_key)
        if not await self._library.delete(user_id, policy_id, request_id=request_id):
            raise NotFound(POLICY_NOT_FOUND)
        for f in files:
            await self._vectors.delete_for_document(user_id, f.document_id)
        log.info("policy deleted", extra={"policy_id": str(policy_id), "documents": len(files)})
