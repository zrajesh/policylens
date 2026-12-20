"""Services tested against in-memory fakes of their ports."""

from pathlib import Path

import pytest

from policylens.domain.errors import InvalidInput, PayloadTooLarge, UpstreamUnavailable
from policylens.domain.models import Answer, ChunkedDocument, RunState, SearchResult
from policylens.repositories.uploads import LocalUploadStore
from policylens.services.ingest import INGEST_EVENT, IngestService, safe_source_id
from policylens.services.query import QUERY_EVENT, QueryService
from policylens.services.rag import RagService, build_messages, chunk_id
from tests.fakes import FakeChunker, FakeEmbedder, FakeLLM, FakeQueue, FakeStore, files_in, stream

PDF = b"%PDF-1.7 synthetic"


def ingest(tmp_path: Path, queue: FakeQueue, max_bytes: int = 1024) -> IngestService:
    return IngestService(LocalUploadStore(tmp_path), queue, max_bytes)


async def test_ingest_stores_file_and_queues_event(tmp_path: Path) -> None:
    queue = FakeQueue()
    event_id = await ingest(tmp_path, queue).submit("My Policy (2026).pdf", stream(PDF[:4], PDF[4:]))
    assert event_id == "01JABCDEFGHJKMNPQRSTVWXYZ0"
    [(name, data)] = queue.sent
    assert name == INGEST_EVENT
    assert data["source_id"] == "My_Policy_2026_.pdf"
    assert Path(data["pdf_path"]).read_bytes() == PDF
    assert Path(data["pdf_path"]).parent == tmp_path


@pytest.mark.parametrize("name", ["notes.txt", "policy.pdf.exe", "", None])
async def test_ingest_rejects_non_pdf_names(tmp_path: Path, name: str | None) -> None:
    queue = FakeQueue()
    if not name:
        # Missing name falls back to document.pdf, so it is checked by content instead.
        with pytest.raises(InvalidInput, match="not a valid PDF"):
            await ingest(tmp_path, queue).submit(name, stream(b"hello"))
    else:
        with pytest.raises(InvalidInput, match="Only PDF"):
            await ingest(tmp_path, queue).submit(name, stream(PDF))
    assert queue.sent == []
    assert files_in(tmp_path) == []


async def test_ingest_rejects_content_that_is_not_pdf(tmp_path: Path) -> None:
    with pytest.raises(InvalidInput, match="not a valid PDF"):
        await ingest(tmp_path, FakeQueue()).submit("fake.pdf", stream(b"<html>"))
    assert files_in(tmp_path) == []


async def test_ingest_rejects_oversized_upload_and_leaves_nothing(tmp_path: Path) -> None:
    with pytest.raises(PayloadTooLarge):
        await ingest(tmp_path, FakeQueue(), max_bytes=10).submit("big.pdf", stream(PDF, PDF))
    assert files_in(tmp_path) == []


async def test_ingest_accepts_upload_exactly_at_limit(tmp_path: Path) -> None:
    await ingest(tmp_path, FakeQueue(), max_bytes=len(PDF)).submit("edge.pdf", stream(PDF))
    assert len(files_in(tmp_path)) == 1


async def test_ingest_removes_file_when_queue_is_down(tmp_path: Path) -> None:
    with pytest.raises(UpstreamUnavailable):
        await ingest(tmp_path, FakeQueue(fail=True)).submit("a.pdf", stream(PDF))
    assert files_in(tmp_path) == []


def test_safe_source_id_strips_paths_and_unsafe_characters() -> None:
    assert safe_source_id("../../etc/passwd.pdf") == "passwd.pdf"
    assert safe_source_id("a b/c d.pdf") == "c_d.pdf"


async def test_query_queues_question() -> None:
    queue = FakeQueue()
    await QueryService(queue).ask("Is cataract covered?", 3)
    assert queue.sent == [(QUERY_EVENT, {"question": "Is cataract covered?", "top_k": 3})]


@pytest.mark.parametrize("bad", ["short", "has space here!", "x" * 41, "../../etc"])
async def test_run_state_rejects_bad_event_ids(bad: str) -> None:
    with pytest.raises(InvalidInput):
        await QueryService(FakeQueue()).run_state(bad)


async def test_run_state_returns_queue_state() -> None:
    queue = FakeQueue()
    queue.state = RunState(status="Completed", output={"answer": "yes"})
    state = await QueryService(queue).run_state("01JABCDEFGHJKM")
    assert state == RunState(status="Completed", output={"answer": "yes"})


async def test_rag_index_embeds_and_upserts_with_stable_ids() -> None:
    embedder, store = FakeEmbedder(), FakeStore()
    rag = RagService(FakeChunker([]), embedder, store, FakeLLM())
    result = await rag.index(ChunkedDocument(chunks=["one", "three"], source_id="p.pdf"))
    assert result.ingested == 2
    [(ids, vectors, payloads)] = store.upserts
    assert ids == [chunk_id("p.pdf", 0), chunk_id("p.pdf", 1)]
    assert chunk_id("p.pdf", 0) == chunk_id("p.pdf", 0) != chunk_id("q.pdf", 0)
    assert vectors == [[3.0, 1.0], [5.0, 1.0]]
    assert payloads == [{"source": "p.pdf", "text": "one"}, {"source": "p.pdf", "text": "three"}]


async def test_rag_index_of_empty_document_does_nothing() -> None:
    embedder, store = FakeEmbedder(), FakeStore()
    result = await RagService(FakeChunker([]), embedder, store, FakeLLM()).index(
        ChunkedDocument(chunks=[], source_id="e")
    )
    assert result.ingested == 0
    assert embedder.calls == [] and store.upserts == []


async def test_rag_load_uses_chunker() -> None:
    doc = await RagService(FakeChunker(["a", "b"]), FakeEmbedder(), FakeStore(), FakeLLM()).load("/x.pdf", "x.pdf")
    assert doc == ChunkedDocument(chunks=["a", "b"], source_id="x.pdf")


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
    found = await RagService(FakeChunker([]), FakeEmbedder(), store, FakeLLM()).search("cataract?", 5)
    assert found.contexts == ["Cataract: 40,000 per eye", "Room rent 1%", "Waiting period 2 years"]
    assert found.sources == ["a.pdf", "c.pdf"]
    assert store.searches[0][1] == 5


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
