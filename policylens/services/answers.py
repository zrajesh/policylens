"""Ask (1.15): a question in one of the session's conversations, answered as a stream.

`prepare` does everything that can be refused before the stream starts (rate limit, the conversation
being the caller's, storing the question), so refusals are ordinary HTTP errors. `run` then yields the
answer's events: what it is doing, the summary piece by piece as the model writes it, the verified
answer contract, and its timings.

Pipeline: safety check (a pass-through until 1.19), rewrite a follow-up into a standalone question,
retrieve the caller's own chunks only (user id, the conversation's policy, and each ready document at
its current version), generate, then verify every citation against its passage; an answer that fails
verification becomes unclear. Nothing about the question or the answer is logged, only timings and
counts.
"""

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass

from policylens.domain.answers import (
    NO_POLICY_SUMMARY,
    PROMPT_VERSION,
    AnswerContract,
    Passage,
    SummaryStream,
    answer_messages,
    finalize,
    parse_reply,
    refusal,
    rewrite_messages,
)
from policylens.domain.errors import NotFound, UpstreamUnavailable
from policylens.domain.models import AnonymousSession, NewQuestion, OwnedConversation, StreamedAnswer
from policylens.domain.ports import LLM, AnswerSources, Conversations, Embedder, VectorStore
from policylens.services.limits import UsageLimits

log = logging.getLogger("policylens.answers")

CONVERSATION_NOT_FOUND = "We couldn't find that conversation."
POLICY_NOT_FOUND = "We couldn't find that policy."
FAILED_MESSAGE = "We couldn't finish this answer. Try asking again in a moment."
TOP_K = 8
EARLIER_QUESTIONS = 3
REWRITE_TIMEOUT_S = 4.0
ANSWER_MAX_TOKENS = 700


@dataclass(frozen=True)
class Status:
    stage: str
    sections: tuple[str, ...] = ()


@dataclass(frozen=True)
class Token:
    text: str


@dataclass(frozen=True)
class Final:
    message_id: uuid.UUID | None
    answer: AnswerContract


@dataclass(frozen=True)
class Done:
    message_id: uuid.UUID | None
    ttft_ms: int
    total_ms: int


@dataclass(frozen=True)
class Failed:
    code: str
    message: str


AnswerEvent = Status | Token | Final | Done | Failed


@dataclass(frozen=True)
class Prepared:
    session: AnonymousSession
    conversation: OwnedConversation
    question: NewQuestion
    text: str
    started: float


class AnswerService:
    def __init__(
        self,
        conversations: Conversations,
        sources: AnswerSources,
        embedder: Embedder,
        store: VectorStore,
        llm: LLM,
        limits: UsageLimits,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """`embedder` and `llm` serve the request path, under its budget."""
        self._conversations = conversations
        self._sources = sources
        self._embedder = embedder
        self._store = store
        self._llm = llm
        self._limits = limits
        self._clock = clock

    async def start_conversation(self, session: AnonymousSession, policy_id: uuid.UUID | None) -> OwnedConversation:
        made = await self._conversations.create(session.user_id, policy_id)
        if made is None:
            raise NotFound(POLICY_NOT_FOUND)
        return made

    async def prepare(
        self, session: AnonymousSession, ip: str | None, conversation_id: uuid.UUID, question: str
    ) -> Prepared:
        started = self._clock()
        conversation = await self._conversations.get_for_user(session.user_id, conversation_id)
        if conversation is None:
            raise NotFound(CONVERSATION_NOT_FOUND)
        await self._limits.check_question(session.id, ip)
        stored = await self._conversations.add_question(session.user_id, conversation_id, question)
        return Prepared(session=session, conversation=conversation, question=stored, text=question, started=started)

    def _ms(self, since: float) -> int:
        return max(0, round((self._clock() - since) * 1000))

    async def run(self, prepared: Prepared) -> AsyncIterator[AnswerEvent]:
        user_id = prepared.session.user_id
        yield Status("checking")
        earlier = await self._conversations.earlier_questions(
            user_id, prepared.conversation.id, prepared.question.message_id, EARLIER_QUESTIONS
        )
        question = prepared.text
        if earlier:
            yield Status("rewriting")
            question = await self._rewrite(earlier, question)
        yield Status("searching")
        try:
            passages = await self._retrieve(user_id, prepared.conversation.policy_id, question)
        except UpstreamUnavailable:
            yield Failed("upstream_unavailable", FAILED_MESSAGE)
            return
        first_token: float | None = None
        if not passages:
            contract, downgraded = refusal(NO_POLICY_SUMMARY), False
            first_token = self._clock()
            for word in _words(contract.summary):
                yield Token(word)
        else:
            sections = tuple(dict.fromkeys(p.section for p in passages if p.section))
            yield Status("writing", sections)
            reply = SummaryStream()
            try:
                async for piece in self._llm.stream(answer_messages(question, passages), ANSWER_MAX_TOKENS, 0.1):
                    shown = reply.feed(piece)
                    if shown:
                        first_token = first_token or self._clock()
                        yield Token(shown)
            except UpstreamUnavailable:
                yield Failed("upstream_unavailable", FAILED_MESSAGE)
                return
            yield Status("verifying")
            contract, downgraded = finalize(parse_reply(reply.text), passages)
        ttft_ms = max(0, round(((first_token or self._clock()) - prepared.started) * 1000))
        total_ms = self._ms(prepared.started)
        # Every policy the answer drew from: deleting one of them deletes the answer.
        policy_ids = list(dict.fromkeys(p.policy_id for p in passages))
        message_id = await self._conversations.add_streamed_answer(
            user_id,
            prepared.question,
            StreamedAnswer(
                summary=contract.summary,
                details={
                    "answer": contract.model_dump(mode="json"),
                    "downgraded": downgraded,
                    "ttft_ms": ttft_ms,
                    "passages": len(passages),
                },
                policy_ids=policy_ids,
                model=getattr(self._llm, "provider", None),
                prompt_version=PROMPT_VERSION,
                latency_ms=total_ms,
            ),
        )
        log.info(
            "answer streamed",
            extra={
                "ttft_ms": ttft_ms,
                "total_ms": total_ms,
                "verdict": contract.verdict,
                "citations": len(contract.citations),
                "passages": len(passages),
                "downgraded": downgraded,
                "stored": message_id is not None,
            },
        )
        yield Final(message_id, contract)
        yield Done(message_id, ttft_ms, total_ms)

    async def _rewrite(self, earlier: list[str], question: str) -> str:
        """The follow-up as a standalone question; the question as asked if the model is slow or down."""
        try:
            async with asyncio.timeout(REWRITE_TIMEOUT_S):
                pieces = [p async for p in self._llm.stream(rewrite_messages(earlier, question), 120, 0.0)]
        except (TimeoutError, UpstreamUnavailable):
            return question
        rewritten = "".join(pieces).strip()
        return rewritten[:2000] if rewritten else question

    async def _retrieve(self, user_id: uuid.UUID, policy_id: uuid.UUID | None, question: str) -> list[Passage]:
        documents = await self._sources.ready_versions(user_id, policy_id)
        if not documents:
            return []
        vector = (await self._embedder.embed([question]))[0]
        payloads = await self._store.search(vector, TOP_K, user_id=user_id, policy_id=policy_id, documents=documents)
        allowed = {str(d) for d, _ in documents}
        passages: list[Passage] = []
        for payload in payloads:
            # Belt and braces: the store filters on the owner already.
            if payload.get("user_id") != str(user_id) or str(payload.get("document_id")) not in allowed:
                continue
            passage = Passage.from_payload(len(passages) + 1, payload)
            if passage is not None:
                passages.append(passage)
        return passages


def _words(text: str) -> list[str]:
    words = text.split(" ")
    return [w if i == len(words) - 1 else f"{w} " for i, w in enumerate(words)]
