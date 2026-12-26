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
from datetime import UTC, datetime

from policylens.domain.errors import NotFound, ValidationFailed
from policylens.domain.models import AnonymousSession, PageKey, PolicyPage, PolicyView
from policylens.domain.ports import ObjectStorage, PolicyLibrary, VectorStore

log = logging.getLogger(__name__)

NAME_MAX = 120
DEFAULT_NAME = "Untitled policy"
PAGE_DEFAULT = 20
PAGE_MAX = 100
CURSOR_MAX = 200
POLICY_NOT_FOUND = "We couldn't find that policy."
BAD_CURSOR = "This page link is no longer valid. Start again from the first page."
# Control characters, and the invisible ones that can disguise a name: zero-width, bidi controls, BOM.
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]+")
_CURSOR = re.compile(r"[A-Za-z0-9_-]+")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_EARLIEST = datetime(2000, 1, 1, tzinfo=UTC)
_LATEST = datetime(9000, 1, 1, tzinfo=UTC)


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
    if len(cursor) > CURSOR_MAX or not _CURSOR.fullmatch(cursor):
        raise ValidationFailed(BAD_CURSOR)
    try:
        decoded = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except (binascii.Error, ValueError):
        raise ValidationFailed(BAD_CURSOR) from None
    if not (isinstance(decoded, list) and len(decoded) == 2 and all(isinstance(v, str) for v in decoded)):
        raise ValidationFailed(BAD_CURSOR)
    created_at, key_id = decoded
    try:
        at = datetime.fromisoformat(created_at)
        key = PageKey(created_at=at, id=canonical_uuid(key_id))
    except ValueError:
        raise ValidationFailed(BAD_CURSOR) from None
    # Only times a policy could have been created at: aware, and well inside what Postgres stores.
    if at.tzinfo is None or not (_EARLIEST <= at <= _LATEST):
        raise ValidationFailed(BAD_CURSOR)
    return key


def canonical_uuid(raw: str) -> uuid.UUID:
    """A UUID in its one canonical spelling (lowercase, dashed). Raises ValueError for anything else,
    so a resource has exactly one URL."""
    if not _UUID.fullmatch(raw):
        raise ValueError("not a canonical uuid")
    return uuid.UUID(raw)


def parse_policy_id(raw: str) -> uuid.UUID:
    """A malformed id is answered like an unknown one."""
    try:
        return canonical_uuid(raw)
    except ValueError:
        raise NotFound(POLICY_NOT_FOUND) from None


class PolicyService:
    def __init__(self, library: PolicyLibrary, storage: ObjectStorage, vectors: VectorStore, policy_limit: int) -> None:
        self._library = library
        self._storage = storage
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
            await self._storage.delete(f.storage_key)
        if not await self._library.delete(user_id, policy_id, request_id=request_id):
            raise NotFound(POLICY_NOT_FOUND)
        for f in files:
            await self._vectors.delete_for_document(user_id, f.document_id)
        log.info("policy deleted", extra={"policy_id": str(policy_id), "documents": len(files)})
