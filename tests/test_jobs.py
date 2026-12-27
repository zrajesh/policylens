"""Background jobs see and return only ids, counts and statuses; the content stays in our own stores.

Inngest keeps event data and step and run outputs in its own history, which "Delete my data" and the
sweep can't reach, so these tests check that nothing else ever gets there.
"""

import json
import uuid
from types import SimpleNamespace
from typing import Any

import inngest
import pytest

from policylens.adapters.jobs import SimulatedJobQueue
from policylens.domain.errors import IngestionFailed, InvalidInput, UpstreamUnavailable
from policylens.domain.models import AnswerRef, IndexResult
from policylens.services.ingestion import INDEX_FAILED, MESSAGES, PARSE_FAILED, UNREADABLE, Ingestor
from policylens.services.jobs import JobRunner, ingest_request, question_request
from policylens.services.rag import RagService
from tests.fakes import (
    USER_A,
    USER_B,
    FakeConversations,
    FakeDocuments,
    FakeEmbedder,
    FakeLLM,
    FakeParser,
    FakePolicyFields,
    FakeScanner,
    FakeStorage,
    FakeStore,
    OwnedMemoryStore,
)

CLAUSE = "Cataract surgery is covered up to 40000 rupees per eye."
QUESTION = "Is cataract surgery covered?"
SECRETS = (CLAUSE, "40000", QUESTION, "cataract", "p.pdf", "policy text", "According to")


class EveryFileStorage(FakeStorage):
    """Storage that holds a synthetic PDF under every key, so each document's file is found."""

    async def get(self, key: str, max_bytes: int | None = None) -> bytes:
        return b"%PDF-1.7 synthetic"


def runner(
    store: Any = None, pages: list[str] | None = None, documents: FakeDocuments | None = None, parser: Any = None
) -> tuple[JobRunner, FakeDocuments, FakeConversations, Any]:
    store = store if store is not None else OwnedMemoryStore()
    documents = documents or FakeDocuments()
    conversations = FakeConversations()
    rag = RagService(FakeEmbedder(), store, FakeLLM())
    ingestor = Ingestor(
        FakeScanner(), parser or FakeParser([CLAUSE] if pages is None else pages), FakeEmbedder(), store
    )
    jobs = JobRunner(rag, ingestor, documents, conversations, EveryFileStorage(), FakePolicyFields())
    return jobs, documents, conversations, store


def event(target: Any) -> dict[str, str]:
    return {"user_id": str(target.user_id), "policy_id": str(target.policy_id), "document_id": str(target.document_id)}


def assert_opaque(value: object) -> None:
    text = json.dumps(value, default=str).lower()
    for secret in SECRETS:
        assert secret.lower() not in text, secret


def test_result_models_hold_only_ids_and_counts() -> None:
    assert set(IndexResult.model_fields) == {"ingested"}
    assert set(AnswerRef.model_fields) == {"message_id"}


async def test_indexing_reads_the_row_marks_progress_and_returns_a_count() -> None:
    jobs, documents, _, store = runner()
    target = documents.add(USER_A)
    result = await jobs.index(event(target))
    assert result == IndexResult(ingested=1)
    assert_opaque(result.model_dump())
    assert [(status, error) for _, status, error in documents.statuses] == [
        ("scanning", None),
        ("parsing", None),
        ("indexing", None),
        ("ready", None),
    ]
    [(vector, payload)] = store.points.values()
    assert payload["source"] == "p.pdf" and payload["user_id"] == str(USER_A)


async def test_a_document_that_cant_be_read_is_marked_failed_with_a_plain_message() -> None:
    broken = FakeParser(error=InvalidInput("The file could not be read as a PDF"))
    for parser in (FakeParser([]), FakeParser(["", "  "]), broken):
        jobs, documents, _, store = runner(parser=parser)
        target = documents.add(USER_A)
        with pytest.raises(IngestionFailed) as caught:
            await jobs.index(event(target))
        assert caught.value.message == MESSAGES[UNREADABLE]
        assert documents.statuses[-1][1:] == ("failed", MESSAGES[UNREADABLE])
        assert documents.reasons[-1] == UNREADABLE
        assert store.points == {}


async def test_indexing_a_document_that_is_gone_or_someone_elses_does_nothing() -> None:
    jobs, documents, _, store = runner()
    target = documents.add(USER_A)
    theirs = event(target) | {"user_id": str(USER_B)}
    assert await jobs.index(theirs) == IndexResult(ingested=0)
    assert await jobs.index(event(target) | {"policy_id": str(uuid.uuid4())}) == IndexResult(ingested=0)
    assert await jobs.index(event(target) | {"document_id": str(uuid.uuid4())}) == IndexResult(ingested=0)
    assert store.points == {} and documents.statuses == []


async def test_chunks_of_a_document_deleted_during_indexing_are_dropped() -> None:
    jobs, documents, _, store = runner()
    documents.vanish_after_first_read = True
    target = documents.add(USER_A)
    assert await jobs.index(event(target)) == IndexResult(ingested=0)
    assert store.points == {}


async def test_answering_reads_the_question_stores_the_answer_and_returns_its_id() -> None:
    jobs, documents, conversations, _ = runner()
    await jobs.index(event(documents.add(USER_A)))
    asked = await conversations.add_question(USER_A, None, QUESTION)
    ref = await jobs.answer({"user_id": str(USER_A), "message_id": str(asked.message_id), "top_k": 3})
    assert ref.message_id is not None
    assert_opaque(ref.model_dump(mode="json"))
    stored = await conversations.answer(USER_A, ref.message_id)
    assert stored is not None and stored.num_contexts == 1 and stored.sources == ["p.pdf"]


async def test_answering_searches_only_the_owners_chunks() -> None:
    store = FakeStore()
    jobs, _, conversations, _ = runner(store=store)
    asked = await conversations.add_question(USER_B, None, QUESTION)
    await jobs.answer({"user_id": str(USER_B), "message_id": str(asked.message_id), "top_k": 2})
    assert store.filters == [(USER_B, None)]


async def test_a_question_of_someone_else_or_deleted_gets_no_answer() -> None:
    store = FakeStore()
    jobs, _, conversations, _ = runner(store=store)
    asked = await conversations.add_question(USER_A, None, QUESTION)
    for data in (
        {"user_id": str(USER_B), "message_id": str(asked.message_id)},
        {"user_id": str(USER_A), "message_id": str(uuid.uuid4())},
    ):
        assert await jobs.answer(data) == AnswerRef(message_id=None)
    assert store.filters == [] and conversations.answers == {}


@pytest.mark.parametrize("missing", ["user_id", "policy_id", "document_id"])
def test_an_ingest_event_without_an_owner_is_refused(missing: str) -> None:
    data = {"user_id": str(USER_A), "policy_id": str(uuid.uuid4()), "document_id": str(uuid.uuid4())}
    with pytest.raises(InvalidInput, match=missing):
        ingest_request({k: v for k, v in data.items() if k != missing})
    with pytest.raises(InvalidInput, match=missing):
        ingest_request(data | {missing: "not-a-uuid"})


@pytest.mark.parametrize("missing", ["user_id", "message_id"])
def test_a_question_event_without_ids_is_refused(missing: str) -> None:
    data = {"user_id": str(USER_A), "message_id": str(uuid.uuid4()), "top_k": 3}
    with pytest.raises(InvalidInput, match=missing):
        question_request({k: v for k, v in data.items() if k != missing})


def test_top_k_is_kept_within_bounds() -> None:
    base = {"user_id": str(USER_A), "message_id": str(uuid.uuid4())}
    assert question_request(base).top_k == 5
    assert question_request(base | {"top_k": 999}).top_k == 20
    assert question_request(base | {"top_k": 0}).top_k == 1
    with pytest.raises(InvalidInput):
        question_request(base | {"top_k": "many"})


class RecordingStep:
    def __init__(self) -> None:
        self.outputs: list[tuple[str, Any]] = []

    async def run(self, step_id: str, handler: Any, output_type: Any = None) -> Any:
        result = await handler()
        self.outputs.append((step_id, result.model_dump(mode="json")))
        return result


async def test_inngest_steps_and_runs_return_only_ids_and_counts() -> None:
    from policylens.core.settings import Settings
    from policylens.workflows import build_functions, build_inngest_client

    jobs, documents, conversations, _ = runner()
    target = documents.add(USER_A)
    asked = await conversations.add_question(USER_A, None, QUESTION)
    functions = {
        fn.id.lower(): fn
        for fn in build_functions(build_inngest_client(Settings()), lambda: jobs, lambda: None)  # type: ignore[arg-type,return-value]
    }
    events = {
        "ingest": event(target),
        "query": {"user_id": str(USER_A), "message_id": str(asked.message_id), "top_k": 3},
    }
    for kind, data in events.items():
        fn = next(f for fid, f in functions.items() if kind in fid)
        step = RecordingStep()
        returned = await fn._handler(SimpleNamespace(event=SimpleNamespace(data=data), step=step))  # type: ignore[arg-type]
        assert len(step.outputs) == 1, f"{kind}: one step, so no intermediate content is memoized"
        assert_opaque({"steps": step.outputs, "returned": returned})
    assert conversations.answers, "the answer was stored in our own rows"


async def test_a_failed_ingestion_is_not_retried_and_its_error_is_plain() -> None:
    from policylens.core.settings import Settings
    from policylens.workflows import build_functions, build_inngest_client

    jobs, documents, _, _ = runner(pages=[])
    target = documents.add(USER_A)
    fn = next(
        f
        for f in build_functions(build_inngest_client(Settings()), lambda: jobs, lambda: None)  # type: ignore[arg-type,return-value]
        if "ingest" in f.id.lower()
    )
    with pytest.raises(inngest.NonRetriableError) as caught:
        await fn._handler(SimpleNamespace(event=SimpleNamespace(data=event(target)), step=RecordingStep()))  # type: ignore[arg-type]
    assert str(caught.value) == MESSAGES[UNREADABLE]


async def test_the_in_process_runner_keeps_only_ids_too() -> None:
    jobs, documents, conversations, _ = runner()
    target = documents.add(USER_A)
    sim = SimulatedJobQueue({"ingest": jobs.index, "query": jobs.answer})
    await sim.send("ingest", event(target))
    asked = await conversations.add_question(USER_A, None, QUESTION)
    await sim.send("query", {"user_id": str(USER_A), "message_id": str(asked.message_id), "top_k": 3})
    history = sim.history()
    assert [state.status for _, _, state in history] == ["Completed", "Completed"]
    assert_opaque([(name, data, state.output) for name, data, state in history])


async def test_a_stored_file_that_does_not_match_its_checked_hash_is_never_indexed() -> None:
    jobs, documents, _, store = runner()
    target = documents.add(USER_A)
    documents.targets[(USER_A, target.document_id)] = target.model_copy(update={"sha256": "0" * 64})
    with pytest.raises(IngestionFailed):
        await jobs.index(event(target))
    assert documents.statuses[-1][1] == "failed"
    assert store.points == {}


async def test_a_failed_document_is_not_read_again_by_a_repeated_event() -> None:
    parser = FakeParser([CLAUSE])
    jobs, documents, _, store = runner(parser=parser)
    target = documents.add(USER_A)
    documents.targets[(USER_A, target.document_id)] = target.model_copy(update={"status": "failed"})
    assert await jobs.index(event(target)) == IndexResult(ingested=0)
    assert parser.calls == 0 and documents.statuses == [] and store.points == {}


async def test_ready_records_the_page_count_and_failure_records_the_reason() -> None:
    jobs, documents, _, _ = runner(pages=["Section 1: Coverage\n1.1 Cover. Yes.", "1.2 More. Yes."])
    target = documents.add(USER_A)
    await jobs.index(event(target))
    assert documents.pages[target.document_id] == 2
    assert documents.reasons[-1] is None

    jobs, documents, _, _ = runner(parser=FakeParser(error=UpstreamUnavailable("parser down")))
    target = documents.add(USER_A)
    with pytest.raises(IngestionFailed):
        await jobs.index(event(target))
    assert documents.statuses[-1][1:] == ("failed", MESSAGES[PARSE_FAILED])
    assert documents.reasons[-1] == PARSE_FAILED


async def test_an_unexpected_error_still_ends_in_failed_with_no_chunks_left() -> None:
    class Exploding(OwnedMemoryStore):
        async def upsert(self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]]) -> None:
            await super().upsert(ids, vectors, payloads)
            raise RuntimeError("boom")

    jobs, documents, _, store = runner(store=Exploding())
    target = documents.add(USER_A)
    with pytest.raises(IngestionFailed):
        await jobs.index(event(target))
    assert documents.statuses[-1][1] == "failed" and documents.reasons[-1] == INDEX_FAILED
    assert store.points == {}


async def test_a_stored_file_that_cant_be_read_fails_with_a_retryable_reason() -> None:
    class Missing(FakeStorage):
        async def get(self, key: str, max_bytes: int | None = None) -> bytes:
            raise UpstreamUnavailable("storage down")

    jobs, documents, _, _ = runner()
    jobs._storage = Missing()
    target = documents.add(USER_A)
    with pytest.raises(IngestionFailed) as caught:
        await jobs.index(event(target))
    assert caught.value.retryable and documents.reasons[-1] == PARSE_FAILED


async def test_an_abandoned_run_marks_its_document_failed_unless_it_finished() -> None:
    jobs, documents, _, _ = runner()
    stuck = documents.add(USER_A)
    documents.targets[(USER_A, stuck.document_id)] = stuck.model_copy(update={"status": "parsing"})
    await jobs.abandon(event(stuck))
    assert documents.statuses[-1] == (stuck.document_id, "failed", MESSAGES[PARSE_FAILED])
    assert documents.reasons[-1] == PARSE_FAILED

    for final in ("ready", "failed"):
        done = documents.add(USER_A)
        documents.targets[(USER_A, done.document_id)] = done.model_copy(update={"status": final})
        before = len(documents.statuses)
        await jobs.abandon(event(done))
        assert len(documents.statuses) == before
    # Someone else's id does nothing.
    await jobs.abandon(event(stuck) | {"user_id": str(USER_B)})


async def test_the_ingest_workflow_marks_abandoned_runs_failed_on_failure() -> None:
    from policylens.core.settings import Settings
    from policylens.workflows import build_functions, build_inngest_client

    jobs, documents, _, _ = runner()
    target = documents.add(USER_A)
    fn = next(
        f
        for f in build_functions(build_inngest_client(Settings()), lambda: jobs, lambda: None)  # type: ignore[arg-type,return-value]
        if "ingest" in f.id.lower()
    )
    config = fn.get_config("http://app")
    assert config.main.concurrency and config.main.concurrency[0].key == "event.data.document_id"
    assert config.main.rate_limit and config.main.rate_limit.key == "event.data.ingest_key"
    assert config.on_failure is not None
    failed = {"event": {"name": "document/uploaded", "data": event(target)}, "error": {"message": "timed out"}}
    await fn._opts.on_failure(SimpleNamespace(event=SimpleNamespace(data=failed)))  # type: ignore[misc,arg-type]
    assert documents.statuses[-1][1] == "failed"
