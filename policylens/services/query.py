"""Queue questions and report the state of queued runs."""

import re

from policylens.domain.errors import InvalidInput
from policylens.domain.models import RunState
from policylens.domain.ports import JobQueue

QUERY_EVENT = "rag/query_pdf_ai"
_EVENT_ID = re.compile(r"^[A-Za-z0-9]{10,40}$")


class QueryService:
    def __init__(self, queue: JobQueue) -> None:
        self._queue = queue

    async def ask(self, question: str, top_k: int) -> str:
        return await self._queue.send(QUERY_EVENT, {"question": question, "top_k": top_k})

    async def run_state(self, event_id: str) -> RunState:
        if not _EVENT_ID.match(event_id):
            raise InvalidInput("Invalid event id")
        return await self._queue.run_state(event_id)
