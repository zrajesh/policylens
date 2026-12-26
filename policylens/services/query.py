"""Queue a session's questions and report the state of its own queued runs."""

import re

from policylens.domain.errors import InvalidInput
from policylens.domain.models import AnonymousSession, RunState
from policylens.domain.ports import JobQueue
from policylens.services.limits import UsageLimits

QUERY_EVENT = "rag/query_pdf_ai"
_EVENT_ID = re.compile(r"^[A-Za-z0-9]{10,40}$")


class QueryService:
    def __init__(self, queue: JobQueue, limits: UsageLimits) -> None:
        self._queue = queue
        self._limits = limits

    async def ask(self, session: AnonymousSession, ip: str | None, question: str, top_k: int) -> str:
        await self._limits.check_question(session.id, ip)
        return await self._queue.send(
            QUERY_EVENT, {"question": question, "top_k": top_k, "user_id": str(session.user_id)}
        )

    async def run_state(self, session: AnonymousSession, event_id: str) -> RunState:
        if not _EVENT_ID.match(event_id):
            raise InvalidInput("Invalid event id")
        return await self._queue.run_state(event_id, user_id=session.user_id)
