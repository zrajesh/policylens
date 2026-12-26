"""Services tested against in-memory fakes of their ports."""

import uuid

import pytest

from policylens.adapters.ratelimit import InMemoryRateLimiter
from policylens.domain.errors import (
    InvalidInput,
    NotFound,
    RateLimited,
    UpstreamUnavailable,
)
from policylens.domain.models import Answer, ChunkedDocument, DocumentRef, RunState, SearchResult
from policylens.services.limits import Limits, UsageLimits
from policylens.services.query import QUERY_EVENT, QueryService
from policylens.services.rag import RagService, build_messages, chunk_id
from policylens.services.uploads import display_name
from tests.fakes import (
    USER_A,
    USER_B,
    FakeChunker,
    FakeConversations,
    FakeEmbedder,
    FakeLLM,
    FakeQueue,
    FakeStore,
    anon_session,
)

PDF = b"%PDF-1.7 synthetic"
OPEN = Limits(
    window_s=3600,
    uploads_per_session=100,
    uploads_per_ip=100,
    questions_per_session=100,
    questions_per_ip=100,
    sessions_per_ip=100,
)
REF = DocumentRef(user_id=USER_A, policy_id=uuid.uuid4(), document_id=uuid.uuid4(), source="p.pdf")


def limits(**overrides: int) -> UsageLimits:
    return UsageLimits(InMemoryRateLimiter(), Limits(**(vars(OPEN) | overrides)))


@pytest.mark.parametrize(
    ("given", "shown"),
    [
        ("../../secret/My Policy.pdf", "My Policy.pdf"),
        ("a\x00b\nc.pdf", "a b c.pdf"),
        ("x" * 300 + ".pdf", "x" * 255),
        ("", "document.pdf"),
    ],
)
def test_display_names_have_no_path_or_control_characters(given: str, shown: str) -> None:
    assert display_name(given) == shown


async def test_query_stores_the_question_and_queues_only_ids() -> None:
    queue, conversations = FakeQueue(), FakeConversations()
    accepted = await QueryService(queue, limits(), conversations).ask(
        anon_session(USER_A), None, "Is cataract covered?", 3
    )
    assert queue.sent == [(QUERY_EVENT, {"user_id": str(USER_A), "message_id": str(accepted.message_id), "top_k": 3})]
    owner, stored = conversations.questions[accepted.message_id]
    assert (owner, stored.content, stored.conversation_id) == (USER_A, "Is cataract covered?", accepted.conversation_id)


async def test_a_question_that_cant_be_queued_is_not_kept() -> None:
    conversations = FakeConversations()
    with pytest.raises(UpstreamUnavailable):
        await QueryService(FakeQueue(fail=True), limits(), conversations).ask(anon_session(), None, "Covered?", 3)
    assert conversations.questions == {} and len(conversations.removed) == 1


async def test_questions_are_rate_limited_per_session() -> None:
    service = QueryService(FakeQueue(), limits(questions_per_session=2), FakeConversations())
    session = anon_session()
    for ip in ("198.18.0.1", "198.18.0.2"):
        await service.ask(session, ip, "Covered?", 3)
    with pytest.raises(RateLimited):
        await service.ask(session, "198.18.0.3", "Covered?", 3)
    # Another session is unaffected.
    await service.ask(anon_session(USER_B), "198.18.0.4", "Covered?", 3)


@pytest.mark.parametrize("bad", ["short", "has space here!", "x" * 41, "../../etc"])
async def test_run_state_rejects_bad_event_ids(bad: str) -> None:
    queue = FakeQueue()
    with pytest.raises(InvalidInput):
        await QueryService(queue, limits(), FakeConversations()).run_state(anon_session(), bad)
    assert queue.lookups == []


async def test_run_state_is_looked_up_for_the_caller_only() -> None:
    queue = FakeQueue()
    service = QueryService(queue, limits(), FakeConversations())
    mine = anon_session(USER_A)
    await service.ask(mine, None, "Covered?", 3)
    queue.state = RunState(status="Completed", output={"ingested": 4})
    assert await service.run_state(mine, "01JABCDEFGHJKM") == RunState(status="Completed", output={"ingested": 4})
    with pytest.raises(NotFound):
        await service.run_state(anon_session(USER_B), "01JABCDEFGHJKM")
    assert [user for _, user in queue.lookups] == [USER_A, USER_B]


async def test_a_question_run_reads_its_answer_from_the_owners_rows() -> None:
    queue, conversations = FakeQueue(), FakeConversations()
    service = QueryService(queue, limits(), conversations)
    mine = anon_session(USER_A)
    await service.ask(mine, None, "Covered?", 3)
    answer = Answer(answer="Yes, after 2 years.", sources=["p.pdf"], num_contexts=2)
    answer_id = await conversations.add_answer(USER_A, next(iter(conversations.questions.values()))[1], answer)
    queue.state = RunState(status="Completed", output={"message_id": str(answer_id)})
    state = await service.run_state(mine, "01JABCDEFGHJKM")
    assert state == RunState(status="Completed", output=answer.model_dump(exclude={"policy_ids"}))
    # A run that names an answer the caller doesn't own reads as not found.
    other_id = await conversations.add_answer(USER_B, next(iter(conversations.questions.values()))[1], answer)
    queue.state = RunState(status="Completed", output={"message_id": str(other_id)})
    with pytest.raises(NotFound):
        await service.run_state(mine, "01JABCDEFGHJKM")
    queue.state = RunState(status="Completed", output={"message_id": "not-a-uuid"})
    with pytest.raises(NotFound):
        await service.run_state(mine, "01JABCDEFGHJKM")
    # An answer not written (its question was deleted meanwhile) gives no output.
    queue.state = RunState(status="Completed", output={"message_id": None})
    assert (await service.run_state(mine, "01JABCDEFGHJKM")).output is None


async def test_rag_index_embeds_and_upserts_owned_chunks_with_stable_ids() -> None:
    embedder, store = FakeEmbedder(), FakeStore()
    rag = RagService(FakeChunker([]), embedder, store, FakeLLM())
    result = await rag.index(ChunkedDocument(chunks=["one", "three"], ref=REF))
    assert result.ingested == 2
    [(ids, vectors, payloads)] = store.upserts
    assert ids == [chunk_id(REF.document_id, 0), chunk_id(REF.document_id, 1)]
    other = uuid.uuid4()
    assert chunk_id(REF.document_id, 0) == chunk_id(REF.document_id, 0) != chunk_id(other, 0)
    assert vectors == [[3.0, 1.0], [5.0, 1.0]]
    owner = {"user_id": str(USER_A), "policy_id": str(REF.policy_id), "document_id": str(REF.document_id)}
    assert payloads == [owner | {"source": "p.pdf", "text": "one"}, owner | {"source": "p.pdf", "text": "three"}]


def test_chunk_ids_do_not_depend_on_the_file_name() -> None:
    a = DocumentRef(user_id=USER_A, policy_id=uuid.uuid4(), document_id=uuid.uuid4(), source="policy.pdf")
    b = DocumentRef(user_id=USER_B, policy_id=uuid.uuid4(), document_id=uuid.uuid4(), source="policy.pdf")
    assert chunk_id(a.document_id, 0) != chunk_id(b.document_id, 0)


async def test_rag_index_of_empty_document_does_nothing() -> None:
    embedder, store = FakeEmbedder(), FakeStore()
    result = await RagService(FakeChunker([]), embedder, store, FakeLLM()).index(ChunkedDocument(chunks=[], ref=REF))
    assert result.ingested == 0
    assert embedder.calls == [] and store.upserts == []


async def test_rag_load_uses_chunker() -> None:
    doc = await RagService(FakeChunker(["a", "b"]), FakeEmbedder(), FakeStore(), FakeLLM()).load(b"%PDF-1.7", REF)
    assert doc == ChunkedDocument(chunks=["a", "b"], ref=REF)


async def test_rag_search_skips_empty_text_and_dedupes_sources() -> None:
    store = FakeStore(
        [
            {"text": "Cataract: 40,000 per eye", "source": "a.pdf"},
            {"text": "", "source": "b.pdf"},
            {"text": "Room rent 1%", "source": "a.pdf"},
            {"text": "Waiting period 2 years", "source": "c.pdf"},
            {"source": "d.pdf"},
        ]
    )
    found = await RagService(FakeChunker([]), FakeEmbedder(), store, FakeLLM()).search("cataract?", 5, user_id=USER_A)
    assert found.contexts == ["Cataract: 40,000 per eye", "Room rent 1%", "Waiting period 2 years"]
    assert found.sources == ["a.pdf", "c.pdf"]
    assert store.searches[0][1] == 5
    assert store.filters == [(USER_A, None)]


async def test_rag_forget_deletes_the_users_chunks() -> None:
    store = FakeStore()
    await RagService(FakeChunker([]), FakeEmbedder(), store, FakeLLM()).forget(USER_B)
    assert store.deleted_for == [USER_B]


def test_build_messages_puts_context_and_question_in_prompt() -> None:
    system, user = build_messages("Is it covered?", ["clause one", "clause two"])
    assert system["role"] == "system" and "only the provided context" in system["content"]
    assert user["role"] == "user"
    assert "- clause one\n\n- clause two" in user["content"]
    assert "Question: Is it covered?" in user["content"]


async def test_rag_answer_asks_the_llm_with_the_found_context() -> None:
    llm = FakeLLM("Covered after 2 years.")
    found = SearchResult(contexts=["Waiting period 2 years"], sources=["c.pdf"])
    answer = await RagService(FakeChunker([]), FakeEmbedder(), FakeStore(), llm).answer("Waiting period?", found)
    assert answer == Answer(answer="Covered after 2 years.", sources=["c.pdf"], num_contexts=1)
    [messages] = llm.calls
    assert messages == build_messages("Waiting period?", ["Waiting period 2 years"])
