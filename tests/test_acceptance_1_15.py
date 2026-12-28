"""Acceptance tests for feature 1.15: Ask, streamed and cited answers.

1. Answers stream token by token; time to first token is measured.
2. Every non-refusal answer has at least one citation whose quote appears in its chunk.
3. A question with no supporting clause is answered unclear or refused.
4. Retrieval for user B never returns user A's chunks.

POST /api/v1/conversations/{id}/messages streams the answer over server-sent events: `status` events
while it works, `token` events with the summary as it is written, one `answer` event with the verified
answer contract (PRD 7.3), then `done` with the timings. The real app runs with every provider
simulated, jobs in-process, real Postgres and Qdrant. Synthetic data only.
"""

import json
import logging
import re
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest

from tests.fakes import answer_prompt_only
from tests.policy_document import PolicyDocument, synthetic_policy
from tests.visitors import API, OpenSite, Site, Visitor

pytestmark = pytest.mark.integration

VERDICTS = {"covered", "partially_covered", "not_covered", "unclear", "not_applicable"}
CONDITION_TYPES = {"waiting_period", "sub_limit", "co_pay", "pre_auth", "other"}
REFUSALS = {"unclear", "not_applicable"}


def events(body: str) -> list[tuple[str, Any]]:
    found = []
    for block in body.replace("\r\n", "\n").split("\n\n"):
        name, data = "message", []
        for line in block.split("\n"):
            if line.startswith("event:"):
                name = line.removeprefix("event:").strip()
            elif line.startswith("data:"):
                data.append(line.removeprefix("data:").strip())
        if data:
            found.append((name, json.loads("\n".join(data))))
    return found


async def conversation(visitor: Visitor, policy_id: str | None = None) -> str:
    body = {"policy_id": policy_id} if policy_id else {}
    r = await visitor.request("POST", f"{API}/conversations", json=body)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def ask(visitor: Visitor, conversation_id: str, question: str) -> list[tuple[str, Any]]:
    r = await visitor.request("POST", f"{API}/conversations/{conversation_id}/messages", json={"question": question})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/event-stream")
    found = events(r.text)
    assert found, r.text
    return found


def answer_of(found: list[tuple[str, Any]]) -> dict[str, Any]:
    answers = [data for name, data in found if name == "answer"]
    assert len(answers) == 1, found
    contract: dict[str, Any] = answers[0]["answer"]
    return contract


@pytest.fixture()
def policy() -> PolicyDocument:
    return synthetic_policy(target_pages=4)


async def ready_policy(visitor: Visitor, policy: PolicyDocument, name: str = "shield.pdf") -> dict[str, str]:
    done = await visitor.upload(name=name, content=policy.content)
    assert done.status_code == 202, done.text
    run = await visitor.run(done.json()["event_id"])
    assert run.json()["status"] == "Completed", run.text
    body: dict[str, str] = done.json()
    return body


async def chunks(site: Site, user_id: uuid.UUID) -> list[dict[str, Any]]:
    from qdrant_client import AsyncQdrantClient
    from qdrant_client.models import FieldCondition, Filter, MatchValue

    client = AsyncQdrantClient(url=site.qdrant_url, timeout=10)
    try:
        flt = Filter(must=[FieldCondition(key="user_id", match=MatchValue(value=str(user_id)))])
        found: list[dict[str, Any]] = []
        offset = None
        while True:
            batch, offset = await client.scroll(
                site.collection, scroll_filter=flt, limit=256, offset=offset, with_payload=True
            )
            found += [p.payload or {} for p in batch]
            if offset is None:
                return found
    finally:
        await client.close()


def normal(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def assert_contract(answer: dict[str, Any]) -> None:
    assert set(answer) >= {"verdict", "summary", "conditions", "citations", "follow_ups", "confidence", "disclaimer"}
    assert answer["verdict"] in VERDICTS
    assert isinstance(answer["summary"], str) and answer["summary"]
    assert all(c["type"] in CONDITION_TYPES and c["text"] for c in answer["conditions"])
    assert all(set(c) >= {"document_id", "page", "section", "clause_id", "quote"} for c in answer["citations"])
    assert 0.0 <= answer["confidence"] <= 1.0
    assert answer["disclaimer"]
    assert all(isinstance(f, str) and f for f in answer["follow_ups"])


def assert_cited_from(answer: dict[str, Any], stored: list[dict[str, Any]]) -> None:
    """Every citation's quote is in a chunk of that document, on that page and clause."""
    for citation in answer["citations"]:
        matching = [
            c
            for c in stored
            if c["document_id"] == citation["document_id"]
            and normal(citation["quote"]) in normal(c["text"])
            and c["page_start"] <= citation["page"] <= c["page_end"]
        ]
        assert matching, f"quote not found in its chunk: {citation}"
        assert any(c["section"] == citation["section"] for c in matching), citation
        assert any(citation["clause_id"] in (c.get("clause_ids") or []) for c in matching if citation["clause_id"]) or (
            citation["clause_id"] is None
        ), citation


# 1. Answers stream token by token; time to first token is measured.


async def test_an_answer_streams_token_by_token_and_reports_time_to_first_token(
    open_site: OpenSite, policy: PolicyDocument
) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        await ready_policy(visitor, policy)
        conversation_id = await conversation(visitor)
        # The app replaces the root handlers when it starts, so listen on the logger itself.
        caught: list[logging.LogRecord] = []

        class Listener(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                caught.append(record)

        listener = Listener()
        logger = logging.getLogger("policylens.answers")
        logger.addHandler(listener)
        try:
            found = await ask(visitor, conversation_id, "Is ambulance cover included in my policy?")
        finally:
            logger.removeHandler(listener)
        names = [name for name, _ in found]
        assert names[0] == "status", names
        tokens = [data["text"] for name, data in found if name == "token"]
        assert len(tokens) >= 3, "the summary arrives in pieces, not in one go"
        first_token = names.index("token")
        assert names.index("answer") > first_token
        assert names[-1] == "done"
        answer = answer_of(found)
        assert_contract(answer)
        if answer["verdict"] not in REFUSALS:
            assert "".join(tokens).strip() == answer["summary"]
        done = found[-1][1]
        assert isinstance(done["ttft_ms"], int) and 0 <= done["ttft_ms"] <= done["total_ms"]
        assert done["message_id"]
        logged = [r for r in caught if getattr(r, "ttft_ms", None) is not None]
        assert logged, "time to first token is logged with the answer"
        assert "ambulance" not in json.dumps([r.__dict__ for r in logged], default=str).lower(), "no question text"
        # The answer is kept in the conversation, with its timing.
        latency = await site.scalar("select latency_ms from messages where id = :m", m=uuid.UUID(done["message_id"]))
        assert latency is not None and latency >= done["ttft_ms"]


async def test_status_events_name_the_stages_before_the_first_token(
    open_site: OpenSite, policy: PolicyDocument
) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        await ready_policy(visitor, policy)
        found = await ask(visitor, await conversation(visitor), "Is cosmetic treatment excluded?")
        before = [data["stage"] for name, data in found[: [n for n, _ in found].index("token")] if name == "status"]
        assert "searching" in before and "writing" in before, before


# 2. Every non-refusal answer has at least one citation whose quote appears in its chunk.


QUESTIONS = [
    "Is ambulance cover included in my policy?",
    "Is cosmetic treatment excluded?",
    "What is the waiting period for maternity?",
    "How do I make a cashless claim?",
    "What are the room rent limits?",
    "Is dental care covered?",
]


async def test_every_non_refusal_answer_cites_a_quote_found_in_its_chunk(
    open_site: OpenSite, policy: PolicyDocument
) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        uploaded = await ready_policy(visitor, policy)
        stored = await chunks(site, await site.user_id(visitor))
        conversation_id = await conversation(visitor, uploaded["policy_id"])
        answered = 0
        for question in QUESTIONS:
            answer = answer_of(await ask(visitor, conversation_id, question))
            assert_contract(answer)
            if answer["verdict"] in REFUSALS and not answer["citations"]:
                continue
            answered += 1
            assert answer["citations"], f"{question!r}: a non-refusal answer needs a citation"
            assert all(c["document_id"] == uploaded["document_id"] for c in answer["citations"])
            assert_cited_from(answer, stored)
        assert answered >= 4, "most questions about the policy's own topics are answered"


async def test_an_answer_whose_quote_is_not_in_its_chunk_is_downgraded_to_unclear(
    open_site: OpenSite, policy: PolicyDocument, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        await ready_policy(visitor, policy)
        stored = await chunks(site, await site.user_id(visitor))
        llm = site.app.state.providers.llm

        async def invented(messages: Any, max_tokens: int = 1024, temperature: float = 0.2) -> AsyncIterator[str]:
            text = (
                "VERDICT: covered\n"
                "SUMMARY: Space travel is fully covered without any limit.\n"
                "CITATION: 1 | The insurer pays for every rocket launch in full.\n"
                "CONFIDENCE: 0.95\n"
            )
            for piece in text.split(" "):
                yield piece + " "

        monkeypatch.setattr(llm, "stream", answer_prompt_only(llm, invented))
        answer = answer_of(await ask(visitor, await conversation(visitor), "Is ambulance cover included?"))
        assert answer["verdict"] == "unclear"
        assert "rocket" not in json.dumps(answer).lower()
        assert answer["confidence"] < 0.5
        assert_cited_from(answer, stored)


# 3. A question with no supporting clause is answered unclear or refused.


async def test_a_question_with_no_supporting_clause_is_unclear_or_refused(
    open_site: OpenSite, policy: PolicyDocument
) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        await ready_policy(visitor, policy)
        answer = answer_of(
            await ask(visitor, await conversation(visitor), "Does it pay for a holiday on Jupiter's moons?")
        )
        assert answer["verdict"] in REFUSALS, answer


async def test_with_no_policy_ready_the_question_is_refused_without_citations(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        answer = answer_of(await ask(visitor, await conversation(visitor), "Is cataract surgery covered?"))
        assert answer["verdict"] in REFUSALS
        assert answer["citations"] == []


# 4. Retrieval for user B never returns user A's chunks.


async def test_user_b_never_gets_user_as_chunks(open_site: OpenSite, policy: PolicyDocument) -> None:
    async with open_site() as site:
        a = site.visitor()
        await a.start()
        b = site.visitor()
        await b.start()
        mine = await ready_policy(a, policy)
        theirs = await ready_policy(b, synthetic_policy(target_pages=2, seed=11), name="other.pdf")
        a_documents = {mine["document_id"]}
        b_conversation = await conversation(b)
        for question in QUESTIONS:
            found = await ask(b, b_conversation, question)
            answer = answer_of(found)
            cited = {c["document_id"] for c in answer["citations"]}
            assert not cited & a_documents, question
            assert cited <= {theirs["document_id"]}
            assert not any(mine["document_id"] in json.dumps(data) for _, data in found)

        # B can't ask in A's conversation, or start one on A's policy.
        a_conversation = await conversation(a)
        r = await b.request("POST", f"{API}/conversations/{a_conversation}/messages", json={"question": "Covered?"})
        assert r.status_code == 404
        r = await b.request("POST", f"{API}/conversations", json={"policy_id": mine["policy_id"]})
        assert r.status_code == 404
        assert (
            await a.request(
                "POST", f"{API}/conversations/{a_conversation}/messages", json={"question": "x"}, cookie=False
            )
        ).status_code == 401


async def test_a_new_user_with_no_documents_gets_no_ones_chunks(open_site: OpenSite, policy: PolicyDocument) -> None:
    async with open_site() as site:
        a = site.visitor()
        await a.start()
        await ready_policy(a, policy)
        b = site.visitor()
        await b.start()
        found = await ask(b, await conversation(b), "Is ambulance cover included in my policy?")
        answer = answer_of(found)
        assert answer["citations"] == []
        assert answer["verdict"] in REFUSALS
