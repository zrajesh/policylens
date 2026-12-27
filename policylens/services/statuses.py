"""Processing status (1.11): the session's documents, now and as they change.

The stream polls the session's own documents (one indexed query) and sends the list again only when it
changed, so the browser sees every stage without reloading. It needs no shared pub/sub: any API instance
can serve any stream. A stream lasts at most `max_s` and then ends; the browser reconnects and gets the
list as it is then. It ends early once the session is gone (deleted or expired).
"""

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass

from pydantic import BaseModel

from policylens.domain.models import AnonymousSession, DocumentStatusView
from policylens.domain.ports import DocumentStatuses

# Newest documents listed; far more than a session can hold (a few policies, each with a few files).
LIST_LIMIT = 100
# A comment line this often keeps proxies from closing a quiet stream.
HEARTBEAT_S = 15.0
# How long the browser waits before reconnecting after a stream ends.
RECONNECT_MS = 3000


class DocumentList(BaseModel):
    items: list[DocumentStatusView]


@dataclass(frozen=True)
class Snapshot:
    """The list changed (or the stream just opened)."""

    documents: DocumentList


@dataclass(frozen=True)
class Heartbeat:
    """Nothing changed for a while."""


StreamItem = Snapshot | Heartbeat


class DocumentStatusService:
    def __init__(
        self,
        statuses: DocumentStatuses,
        *,
        poll_s: float,
        max_s: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._statuses = statuses
        self._poll_s = poll_s
        self._max_s = max_s
        self._clock = clock

    async def list(self, session: AnonymousSession) -> DocumentList:
        return DocumentList(items=await self._statuses.for_user(session.user_id, limit=LIST_LIMIT))

    async def stream(
        self, session: AnonymousSession, still_live: Callable[[], Awaitable[bool]]
    ) -> AsyncIterator[StreamItem]:
        """The list at once, then again whenever it changes, with a heartbeat when quiet. Stops after
        `max_s`, or as soon as `still_live` says the session ended."""
        started = self._clock()
        last: DocumentList | None = None
        quiet_since = started
        while True:
            if not await still_live():
                return
            current = await self.list(session)
            now = self._clock()
            if current != last:
                last = current
                quiet_since = now
                yield Snapshot(current)
            elif now - quiet_since >= HEARTBEAT_S:
                quiet_since = now
                yield Heartbeat()
            if now - started >= self._max_s:
                return
            await asyncio.sleep(self._poll_s)
