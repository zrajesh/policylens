"""Store a session's questions, queue them for answering, and report its own runs.

The question is a user message in a conversation the session owns; the job event carries only its
id. GET /runs reads the answer back from Postgres, so the answer text never passes through Inngest.
"""

import re
import uuid

from policylens.domain.errors import InvalidInput, NotFound
from policylens.domain.models import AnonymousSession, QueryAccepted, RunState
from policylens.domain.ports import ConversationStore, JobQueue
from policylens.services.limits import UsageLimits

QUERY_EVENT = "rag/query_pdf_ai"
_EVENT_ID = re.compile(r"^[A-Za-z0-9]{10,40}$")
RUN_NOT_FOUND = "We couldn't find that run."


class QueryService:
    def __init__(self, queue: JobQueue, limits: UsageLimits, conversations: ConversationStore) -> None:
        self._queue = queue
        self._limits = limits
        self._conversations = conversations

    async def ask(
        self,
        session: AnonymousSession,
        ip: str | None,
        question: str,
        top_k: int,
        conversation_id: uuid.UUID | None = None,
    ) -> QueryAccepted:
        await self._limits.check_question(session.id, ip)
        # Committed first, so the job always finds the question; undone if the job can't be queued. The
        # event carries only ids, never the question.
        stored = await self._conversations.add_question(session.user_id, conversation_id, question)
        try:
            event_id = await self._queue.send(
                QUERY_EVENT, {"user_id": str(session.user_id), "message_id": str(stored.message_id), "top_k": top_k}
            )
        except BaseException:
            await self._conversations.remove_question(session.user_id, stored)
            raise
        return QueryAccepted(event_id=event_id, conversation_id=stored.conversation_id, message_id=stored.message_id)

    async def run_state(self, session: AnonymousSession, event_id: str) -> RunState:
        if not _EVENT_ID.match(event_id):
            raise InvalidInput("Invalid event id")
        state = await self._queue.run_state(event_id, user_id=session.user_id)
        output = state.output
        if isinstance(output, dict) and "message_id" in output:
            # A question's run reports only the answer's id; the answer itself is read, owner-scoped, here.
            if not output["message_id"]:
                return RunState(status=state.status, output=None)
            try:
                message_id = uuid.UUID(str(output["message_id"]))
            except ValueError:
                raise NotFound(RUN_NOT_FOUND) from None
            answer = await self._conversations.answer(session.user_id, message_id)
            if answer is None:
                raise NotFound(RUN_NOT_FOUND)
            return RunState(status=state.status, output=answer.model_dump(exclude={"policy_ids"}))
        return state
