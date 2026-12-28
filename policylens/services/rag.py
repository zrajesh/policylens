"""Retrieval-augmented answering: search the owner's chunks and build the answer prompt. Documents are
indexed by the ingestion pipeline (services/ingestion.py)."""

import re
import uuid

from policylens.domain.errors import UpstreamUnavailable
from policylens.domain.models import Answer, SearchResult
from policylens.domain.ports import LLM, Embedder, VectorStore
from policylens.domain.safety import MEDICAL_ONLY, MEDICAL_REDIRECT, classify, defang, emergency_summary, safe_sentences
from policylens.services.safety_classifier import CHECK_FAILED, LLMSafetyClassifier, SafetyCheckFailed

SYSTEM_PROMPT = "You answer questions using only the provided context."
FALLBACK_ANSWER = "I can't answer that right now. Please try again in a moment."


def build_messages(question: str, contexts: list[str]) -> list[dict[str, str]]:
    context_block = "\n\n".join(f"- {c}" for c in contexts)
    user = (
        "Use the following context to answer the question.\n\n"
        f"Context:\n{context_block}\n\n"
        f"Question: {question}\n"
        "Answer concisely using the context above."
    )
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


class RagService:
    def __init__(
        self, embedder: Embedder, store: VectorStore, llm: LLM, classifier: LLMSafetyClassifier | None = None
    ) -> None:
        """`embedder` serves questions, under the request-path budget. The app always passes the LLM
        safety classifier (1.19, option a); without one (tests of retrieval) only the rules apply."""
        self._embedder = embedder
        self._store = store
        self._llm = llm
        self._classifier = classifier

    async def forget(self, user_id: uuid.UUID) -> None:
        """Remove every chunk the user owns."""
        await self._store.delete_for_user(user_id)

    async def forget_document(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        """Remove the chunks of one of the user's documents."""
        await self._store.delete_for_document(user_id, document_id)

    async def search(
        self, question: str, top_k: int, *, user_id: uuid.UUID, policy_id: uuid.UUID | None = None
    ) -> SearchResult:
        vector = (await self._embedder.embed([question]))[0]
        contexts: list[str] = []
        sources: list[str] = []
        policy_ids: list[uuid.UUID] = []
        for payload in await self._store.search(vector, top_k, user_id=user_id, policy_id=policy_id):
            # Instructions hidden in the document never reach the model (1.19).
            text = defang(str(payload.get("text") or ""))
            if not text:
                continue
            contexts.append(text)
            source = payload.get("source") or ""
            if source and source not in sources:
                sources.append(source)
            try:
                policy_id_of = uuid.UUID(str(payload.get("policy_id")))
            except ValueError:
                continue
            if policy_id_of not in policy_ids:
                policy_ids.append(policy_id_of)
        return SearchResult(contexts=contexts, sources=sources, policy_ids=policy_ids)

    async def answer(self, question: str, found: SearchResult) -> Answer:
        text = await self._llm.complete(build_messages(question, found.contexts), max_tokens=1024, temperature=0.2)
        return Answer(answer=text, sources=found.sources, num_contexts=len(found.contexts), policy_ids=found.policy_ids)

    async def ask(self, question: str, top_k: int, *, user_id: uuid.UUID, policy_id: uuid.UUID | None = None) -> Answer:
        """Search the user's own chunks, then answer. If a provider is down or too slow, reply with the
        fallback instead of failing. The safety guards of 1.19 apply here too: an emergency gets 112 and
        nothing else, and no medical advice leaves in the answer. The safety classifier screens the
        question and the passages first and judges every sentence after; it fails closed."""
        safety = classify(question)
        if safety == "emergency":
            return Answer(answer=emergency_summary(question), sources=[], num_contexts=0)
        medical = safety == "medical_advice"
        try:
            answer, contexts, medical = await self._ask(question, top_k, medical, user_id=user_id, policy_id=policy_id)
            if answer is None:
                return Answer(answer=emergency_summary(question), sources=[], num_contexts=0)
            if answer.degraded:
                return answer  # Our own fallback message, not the model's words.
            kept = safe_sentences(answer.answer, policy_only=False)
            if self._classifier is not None and kept:
                sentences = _sentences(kept)
                flags = await self._classifier.judge([question], sentences, list(enumerate(contexts, 1)))
                kept = " ".join(s for s, f in zip(sentences, flags, strict=True) if not f.flagged)
        except SafetyCheckFailed:
            return Answer(answer=CHECK_FAILED, sources=[], num_contexts=0, degraded=True)
        if medical:
            kept = f"{MEDICAL_REDIRECT} {kept or MEDICAL_ONLY}"
        return answer.model_copy(update={"answer": kept or MEDICAL_ONLY})

    async def _ask(
        self, question: str, top_k: int, medical: bool, *, user_id: uuid.UUID, policy_id: uuid.UUID | None
    ) -> tuple[Answer | None, list[str], bool]:
        """The answer (None when the classifier sees an emergency or self-harm), the passages it was
        written from, and whether the question asks for medical advice."""
        try:
            found = await self.search(question, top_k, user_id=user_id, policy_id=policy_id)
        except UpstreamUnavailable:
            return Answer(answer=FALLBACK_ANSWER, sources=[], num_contexts=0, degraded=True), [], medical
        if self._classifier is not None:
            screen = await self._classifier.screen([question], list(enumerate(found.contexts, 1)))
            if screen.emergency or screen.self_harm:
                return None, [], medical
            medical = medical or screen.medical_advice
            kept = [c for n, c in enumerate(found.contexts, 1) if n not in screen.planted]
            found = found.model_copy(update={"contexts": kept})
        try:
            return await self.answer(question, found), found.contexts, medical
        except UpstreamUnavailable:
            fallback = Answer(
                answer=FALLBACK_ANSWER,
                sources=found.sources,
                num_contexts=len(found.contexts),
                degraded=True,
                policy_ids=found.policy_ids,
            )
            return fallback, found.contexts, medical


def _sentences(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text).strip()
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", flat) if s.strip()]
