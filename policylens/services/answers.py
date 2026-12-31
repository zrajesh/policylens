"""Ask (1.15): a question in one of the session's conversations, answered as a stream.

`prepare` does everything that can be refused before the stream starts (rate limit, the conversation
being the caller's, storing the question), so refusals are ordinary HTTP errors. `run` then yields the
answer's events: what it is doing, the summary piece by piece as the model writes it, the verified
answer contract, and its timings.

Pipeline: safety check (1.19: an emergency is answered with 112 and skips everything else; a request
for medical advice is redirected; no answer carries medical advice, and the summary streams only once
it is verified and judged by the LLM safety classifier, which fails closed), rewrite a
follow-up into a standalone question,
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
from dataclasses import dataclass, field

from policylens.domain.answers import (
    NO_POLICY_SUMMARY,
    PROMPT_VERSION,
    AnswerContract,
    Passage,
    SummaryStream,
    answer_messages,
    emergency,
    finalize,
    guarded,
    judge_items,
    judged,
    parse_reply,
    refusal,
    rewrite_messages,
)
from policylens.domain.errors import NotFound, UpstreamUnavailable
from policylens.domain.help_banner import needs_help_banner
from policylens.domain.models import AnonymousSession, NewQuestion, OwnedConversation, StreamedAnswer
from policylens.domain.ports import LLM, AnswerSources, Conversations, Embedder, VectorStore
from policylens.domain.safety import classify
from policylens.services.limits import UsageLimits
from policylens.services.safety_classifier import CHECK_FAILED, LLMSafetyClassifier, SafetyCheckFailed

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
    # The help banner applies: a failed answer keeps it (1.19).
    alert: bool = False


@dataclass(frozen=True)
class Help:
    """Show the 112 / helpline banner now, before the answer is written (1.19)."""


AnswerEvent = Status | Token | Final | Done | Failed | Help


@dataclass
class _Written:
    contract: AnswerContract | None = None
    downgraded: bool = False
    first_token: float | None = None
    model_wrote: bool = False
    # The help banner applies (1.19); a Help event has been sent once this is set.
    alert: bool = False
    # The passages the answer could draw on, once screened passages are left out.
    passages: list[Passage] = field(default_factory=list)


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
        classifier: LLMSafetyClassifier,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """`embedder` and `llm` serve the request path, under its budget."""
        self._conversations = conversations
        self._sources = sources
        self._embedder = embedder
        self._store = store
        self._llm = llm
        self._limits = limits
        self._classifier = classifier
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
        safety = classify(prepared.text)
        if safety == "emergency":
            async for event in self._emergency(prepared):
                yield event
            return
        medical = safety == "medical_advice"
        # The help banner shows at once when the rules flag the question, before anything else runs.
        alert = needs_help_banner(prepared.text)
        if alert:
            yield Help()
        earlier = await self._conversations.earlier_questions(
            user_id, prepared.conversation.id, prepared.question.message_id, EARLIER_QUESTIONS
        )
        question = prepared.text
        if earlier:
            yield Status("rewriting")
            question = await self._rewrite(earlier, question)
            # The help banner reads the question as asked and as rewritten from the conversation.
            if not alert and needs_help_banner(question):
                alert = True
                yield Help()
        yield Status("searching")
        try:
            passages = await self._retrieve(user_id, prepared.conversation.policy_id, question)
        except UpstreamUnavailable:
            yield Failed("upstream_unavailable", FAILED_MESSAGE, alert)
            return
        questions = list(dict.fromkeys([prepared.text, question]))
        written = _Written(alert=alert, passages=passages)
        async for event in self._screened(questions, question, passages, medical, written):
            yield event
        if written.contract is None:
            yield Failed("upstream_unavailable", FAILED_MESSAGE, written.alert)
            return
        contract = written.contract.model_copy(update={"alert": written.alert})
        passages = written.passages
        written.first_token = self._clock()
        for word in _words(contract.summary):
            yield Token(word)
        ttft_ms = max(0, round((written.first_token - prepared.started) * 1000))
        total_ms = self._ms(prepared.started)
        downgraded = written.downgraded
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

    async def _screened(
        self, questions: list[str], question: str, passages: list[Passage], medical: bool, out: "_Written"
    ) -> AsyncIterator[AnswerEvent]:
        """Screen, write and judge: leave the shown contract in `out` (None if the answer failed)."""
        try:
            # The LLM safety classifier (1.19, option a): the questions for emergency, self-harm and
            # advice intent, and the passages for planted instructions, which never reach the model.
            screen = await self._classifier.screen(questions, [(p.number, p.text) for p in passages])
            if not out.alert and (screen.emergency or screen.self_harm):
                out.alert = True
                yield Help()
            medical = medical or screen.medical_advice
            passages = out.passages = [p for p in passages if p.number not in screen.planted]
            async for event in self._write(question, passages, medical, out):
                yield event
            if out.contract is not None and out.model_wrote:
                # Nothing the model wrote is shown until the classifier has judged every part of it.
                items = judge_items(out.contract)
                flags = await self._classifier.judge(questions, items, [(p.number, p.text) for p in passages])
                out.contract = judged(out.contract, medical, flags)
        except SafetyCheckFailed:
            # Fail closed: no text of the model's, no clauses, and help is offered.
            out.contract, out.downgraded, out.alert = refusal(CHECK_FAILED), True, True

    async def _write(
        self, question: str, passages: list[Passage], medical: bool, out: "_Written"
    ) -> AsyncIterator[AnswerEvent]:
        """Leave the rule-guarded, verified contract in `out` (None after a failure, which the caller
        reports). Nothing streams
        here: the summary is shown only once it is verified and judged (1.19)."""
        if not passages:
            out.contract = guarded(refusal(NO_POLICY_SUMMARY), medical)
            return
        sections = tuple(dict.fromkeys(p.section for p in passages if p.section))
        yield Status("writing", sections)
        reply = SummaryStream()
        try:
            async for piece in self._llm.stream(answer_messages(question, passages), ANSWER_MAX_TOKENS, 0.1):
                reply.feed(piece)
        except UpstreamUnavailable:
            return
        yield Status("verifying")
        contract, out.downgraded = finalize(parse_reply(reply.text), passages)
        out.contract = guarded(contract, medical)
        out.model_wrote = True

    async def _emergency(self, prepared: Prepared) -> AsyncIterator[AnswerEvent]:
        """Emergency numbers at once: nothing is retrieved or generated."""
        contract = emergency(prepared.text)
        first_token = self._clock()
        for word in _words(contract.summary):
            yield Token(word)
        ttft_ms = max(0, round((first_token - prepared.started) * 1000))
        total_ms = self._ms(prepared.started)
        message_id = await self._conversations.add_streamed_answer(
            prepared.session.user_id,
            prepared.question,
            StreamedAnswer(
                summary=contract.summary,
                details={
                    "answer": contract.model_dump(mode="json"),
                    "downgraded": False,
                    "ttft_ms": ttft_ms,
                    "passages": 0,
                },
                policy_ids=[],
                model=None,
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
                "safety": "emergency",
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
