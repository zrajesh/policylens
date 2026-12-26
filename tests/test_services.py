"""Services tested against in-memory fakes of their ports."""

import hashlib
import uuid
from pathlib import Path

import pytest

from policylens.adapters.ratelimit import InMemoryRateLimiter
from policylens.domain.errors import (
    DuplicateDocument,
    InvalidInput,
    NotFound,
    PayloadTooLarge,
    PolicyLimitReached,
    RateLimited,
    Unauthenticated,
    UpstreamUnavailable,
)
from policylens.domain.models import Answer, ChunkedDocument, DocumentRef, RunState, SearchResult
from policylens.repositories.uploads import LocalUploadStore
from policylens.services.ingest import INGEST_EVENT, IngestService, display_name, safe_source_id
from policylens.services.limits import Limits, UsageLimits
from policylens.services.query import QUERY_EVENT, QueryService
from policylens.services.rag import RagService, build_messages, chunk_id
from tests.fakes import (
    USER_A,
    USER_B,
    FakeChunker,
    FakeConversations,
    FakeEmbedder,
    FakeLLM,
    FakePolicies,
    FakeQueue,
    FakeStore,
    anon_session,
    files_in,
    stream,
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


def ingest(
    tmp_path: Path,
    queue: FakeQueue,
    max_bytes: int = 1024,
    policies: FakePolicies | None = None,
    usage: UsageLimits | None = None,
) -> IngestService:
    return IngestService(
        LocalUploadStore(tmp_path), policies or FakePolicies(), queue, usage or limits(), max_bytes, policy_limit=3
    )


async def test_ingest_stores_file_records_rows_and_queues_an_owned_event(tmp_path: Path) -> None:
    queue, policies = FakeQueue(), FakePolicies()
    session = anon_session(USER_A)
    accepted = await ingest(tmp_path, queue, policies=policies).submit(
        session, "198.18.0.1", "My Policy (2026).pdf", stream(PDF[:4], PDF[4:])
    )
    assert accepted.event_id == "01JABCDEFGHJKMNPQRSTVWXYZ0"
    [(name, data)] = queue.sent
    assert name == INGEST_EVENT
    # Only ids reach the job queue: no path, no file name, no content.
    assert data == {
        "user_id": str(USER_A),
        "policy_id": str(accepted.policy_id),
        "document_id": str(accepted.document_id),
    }
    [(owner, created, storage_key, sha256)] = policies.rows
    assert owner == USER_A
    assert (created.policy_id, created.document_id) == (accepted.policy_id, accepted.document_id)
    assert (tmp_path / storage_key).read_bytes() == PDF
    assert sha256 == hashlib.sha256(PDF).hexdigest()
    assert policies.filenames[created.document_id] == "My Policy (2026).pdf"


@pytest.mark.parametrize("name", ["notes.txt", "policy.pdf.exe", "", None])
async def test_ingest_rejects_non_pdf_names(tmp_path: Path, name: str | None) -> None:
    queue = FakeQueue()
    if not name:
        # Missing name falls back to document.pdf, so it is checked by content instead.
        with pytest.raises(InvalidInput, match="not a valid PDF"):
            await ingest(tmp_path, queue).submit(anon_session(), None, name, stream(b"hello"))
    else:
        with pytest.raises(InvalidInput, match="Only PDF"):
            await ingest(tmp_path, queue).submit(anon_session(), None, name, stream(PDF))
    assert queue.sent == []
    assert files_in(tmp_path) == []


async def test_ingest_rejects_content_that_is_not_pdf(tmp_path: Path) -> None:
    with pytest.raises(InvalidInput, match="not a valid PDF"):
        await ingest(tmp_path, FakeQueue()).submit(anon_session(), None, "fake.pdf", stream(b"<html>"))
    assert files_in(tmp_path) == []


async def test_ingest_rejects_oversized_upload_and_leaves_nothing(tmp_path: Path) -> None:
    with pytest.raises(PayloadTooLarge):
        await ingest(tmp_path, FakeQueue(), max_bytes=10).submit(anon_session(), None, "big.pdf", stream(PDF, PDF))
    assert files_in(tmp_path) == []


async def test_ingest_accepts_upload_exactly_at_limit(tmp_path: Path) -> None:
    await ingest(tmp_path, FakeQueue(), max_bytes=len(PDF)).submit(anon_session(), None, "edge.pdf", stream(PDF))
    assert len(files_in(tmp_path)) == 1


async def test_ingest_rolls_back_rows_and_removes_file_when_queue_is_down(tmp_path: Path) -> None:
    policies = FakePolicies()
    with pytest.raises(UpstreamUnavailable):
        await ingest(tmp_path, FakeQueue(fail=True), policies=policies).submit(
            anon_session(), None, "a.pdf", stream(PDF)
        )
    assert files_in(tmp_path) == []
    assert policies.rows == [] and len(policies.removed) == 1


async def test_ingest_refuses_a_fourth_policy_and_leaves_no_file(tmp_path: Path) -> None:
    queue = FakeQueue()
    with pytest.raises(PolicyLimitReached):
        await ingest(tmp_path, queue, policies=FakePolicies(existing=3)).submit(
            anon_session(), None, "a.pdf", stream(PDF)
        )
    assert files_in(tmp_path) == []
    assert queue.sent == []


async def test_ingest_for_a_user_deleted_meanwhile_is_unauthenticated(tmp_path: Path) -> None:
    with pytest.raises(Unauthenticated):
        await ingest(tmp_path, FakeQueue(), policies=FakePolicies(known_users=[])).submit(
            anon_session(), None, "a.pdf", stream(PDF)
        )
    assert files_in(tmp_path) == []


async def test_ingest_is_rate_limited_and_leaves_no_file(tmp_path: Path) -> None:
    service = ingest(tmp_path, FakeQueue(), usage=limits(uploads_per_session=1))
    session = anon_session()
    await service.submit(session, "198.18.0.1", "a.pdf", stream(PDF))
    with pytest.raises(RateLimited) as caught:
        await service.submit(session, "198.18.0.2", "b.pdf", stream(PDF + b" another"))
    assert 0 < caught.value.retry_after_s <= 3600
    assert len(files_in(tmp_path)) == 1


async def test_a_duplicate_is_refused_before_it_uses_upload_quota(tmp_path: Path) -> None:
    usage = limits(uploads_per_session=2)
    service = ingest(tmp_path, FakeQueue(), usage=usage)
    session = anon_session()
    await service.submit(session, None, "a.pdf", stream(PDF))
    for _ in range(3):
        with pytest.raises(DuplicateDocument):
            await service.submit(session, None, "copy.pdf", stream(PDF))
    await service.submit(session, None, "b.pdf", stream(PDF + b" another"))
    assert len(files_in(tmp_path)) == 2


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


def test_safe_source_id_strips_paths_and_unsafe_characters() -> None:
    assert safe_source_id("../../etc/passwd.pdf") == "passwd.pdf"
    assert safe_source_id("a b/c d.pdf") == "c_d.pdf"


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
    doc = await RagService(FakeChunker(["a", "b"]), FakeEmbedder(), FakeStore(), FakeLLM()).load("/x.pdf", REF)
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
