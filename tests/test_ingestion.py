"""The ingestion pipeline (1.10): structure detection, clause-aware chunking, and the Ingestor's
statuses, failures and idempotency. Pure and in-memory; synthetic data only."""

import uuid
from typing import Any

import pytest

from policylens.domain.errors import IngestionFailed, InvalidInput, NotFound, NotRetryable, UpstreamUnavailable
from policylens.domain.models import DocumentRef, RetryTicket
from policylens.services.ingestion import (
    INDEX_FAILED,
    MESSAGES,
    PARSE_FAILED,
    UNREADABLE,
    UNSAFE,
    Ingestor,
    chunk_point_id,
)
from policylens.services.structure import (
    MAX_TOKENS,
    MIN_TOKENS,
    PREAMBLE,
    build_glossary,
    count_tokens,
    heading,
    split_sections,
    structure,
)
from policylens.services.uploads import RetryService
from tests.fakes import USER_A, USER_B, FakeEmbedder, FakeParser, FakeQueue, FakeScanner, OwnedMemoryStore, anon_session

REF = DocumentRef(user_id=USER_A, policy_id=uuid.uuid4(), document_id=uuid.uuid4(), source="wording.pdf")


def clause(clause_id: str, words: int, topic: str = "cover") -> str:
    return f"{clause_id} {topic.capitalize()}. " + " ".join(f"{topic}{i % 7}" for i in range(words)) + "."


# Structure -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Section 3: Exclusions", ("Exclusions", "3")),
        ("SECTION 4 - WAITING PERIODS", ("Waiting Periods", "4")),
        ("Definitions", ("Definitions", None)),
        ("2. Coverage", ("Coverage", "2")),
        ("What is not covered", ("What is not covered", None)),
        ("Schedule of Benefits", ("Schedule of Benefits", None)),
        ("Section 9: Portability", ("Portability", "9")),
    ],
)
def test_headings_are_recognised(line: str, expected: tuple[str, str | None]) -> None:
    assert heading(line) == expected


@pytest.mark.parametrize(
    "line",
    [
        "The exclusions below apply to every insured person.",
        "3.4 Cosmetic treatment is excluded.",
        "Section 3: see clause 4.2 for details of what is excluded from this policy and why.",
        "Coverage is subject to the sum insured, as described in the schedule of this policy, for each year.",
    ],
)
def test_sentences_are_not_headings(line: str) -> None:
    assert heading(line) is None


def test_clauses_follow_their_section_number_and_numbers_in_text_are_not_clauses() -> None:
    pages = ["Section 2: Coverage\n2.1 Room rent. The limit is\n1.5 Lakh per year in total.\n2.2 Ambulance. Covered."]
    [section] = [s for s in split_sections(pages) if s.title == "Coverage"]
    assert [c.clause_id for c in section.clauses] == ["2.1", "2.2"]
    assert "1.5 Lakh" in section.clauses[0].text


def test_text_before_the_first_heading_is_the_preamble_with_no_clause() -> None:
    result = structure(["Synthetic Health Shield\nPolicy wording\nSection 1: Coverage\n1.1 Cover. Text."], "w.pdf")
    first = result.chunks[0]
    assert first.section == PREAMBLE and first.clause_id is None and first.clause_ids == []
    assert first.context == "From the Preamble section of w.pdf."


def test_no_chunk_crosses_a_section_even_when_both_are_tiny() -> None:
    pages = ["Section 1: Coverage\n1.1 Cover. Short.\nSection 2: Exclusions\n2.1 Excluded. Short."]
    chunks = structure(pages, "w.pdf").chunks
    assert [(c.section, c.clause_ids) for c in chunks] == [("Coverage", ["1.1"]), ("Exclusions", ["2.1"])]


def test_chunks_pack_whole_clauses_between_the_token_bounds() -> None:
    body = "\n".join(clause(f"1.{i}", 90) for i in range(1, 30))
    chunks = structure([f"Section 1: Coverage\n{body}"], "w.pdf").chunks
    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk.tokens <= MAX_TOKENS
        assert count_tokens(chunk.text) <= MAX_TOKENS
    assert all(c.tokens >= MIN_TOKENS for c in chunks), [c.tokens for c in chunks]
    # Every clause is in exactly one chunk, in order.
    ids = [i for c in chunks for i in c.clause_ids]
    assert ids == [f"1.{i}" for i in range(1, 30)]


def test_a_clause_longer_than_the_maximum_is_cut_at_sentence_ends() -> None:
    sentences = " ".join(f"Sentence {i} explains the benefit limit in plain words for the insured." for i in range(200))
    chunks = structure([f"Section 1: Coverage\n1.1 Long. {sentences}"], "w.pdf").chunks
    assert len(chunks) >= 3
    assert all(c.tokens <= MAX_TOKENS for c in chunks)
    assert all(c.clause_ids == ["1.1"] for c in chunks)
    assert all(c.text.rstrip().endswith(".") for c in chunks)


def test_a_table_is_never_split_even_inside_a_long_clause() -> None:
    table = ["| Benefit | Limit |", "| --- | --- |", *[f"| Item {i} | {i * 100} rupees |" for i in range(40)]]
    prose = " ".join(f"Sentence {i} sets out a rule." for i in range(150))
    page = "\n".join(["Section 6: Schedule of Benefits", f"6.1 Limits. {prose}", *table, f"More text. {prose}"])
    chunks = structure([page], "w.pdf").chunks
    holding = [c for c in chunks if "| Item 0 |" in c.text]
    assert len(holding) == 1
    assert all(row in holding[0].text for row in table)


def test_pages_are_tracked_across_page_breaks() -> None:
    pages = ["Section 1: Coverage\n1.1 Cover. Starts here", "and ends on the next page.\n1.2 Next. Text."]
    [chunk] = structure(pages, "w.pdf").chunks
    assert chunk.pages == [1, 2] and chunk.page_start == 1 and chunk.page_end == 2


def test_the_glossary_comes_from_definitions_and_chunks_carry_the_terms_they_use() -> None:
    pages = [
        'Section 1: Definitions\n1.1 Hospital. "Hospital" means a registered institution. More.\n'
        '1.2 "Room Rent" means the daily charge for a room.\n'
        "Section 2: Coverage\n2.1 Stay. Room rent in a hospital is covered."
    ]
    result = structure(pages, "w.pdf")
    assert set(result.glossary) == {"Hospital", "Room Rent"}
    assert result.glossary["Room Rent"].startswith('"Room Rent" means')
    coverage = next(c for c in result.chunks if c.section == "Coverage")
    assert sorted(coverage.terms) == ["Hospital", "Room Rent"]
    assert build_glossary(split_sections(['Section 2: Coverage\n2.1 "Thing" means x.'])) == {}


def test_context_names_the_section_file_and_clauses() -> None:
    chunks = structure(["Section 3: Exclusions\n3.1 A. x.\n3.2 B. y."], "wording.pdf").chunks
    assert chunks[0].context == "From the Exclusions section of wording.pdf, clauses 3.1 to 3.2."
    assert chunks[0].embedding_text().startswith(chunks[0].context + "\n")


def test_empty_or_blank_pages_give_no_chunks() -> None:
    assert structure([], "w.pdf").chunks == []
    assert structure(["", "   \n  "], "w.pdf").chunks == []


def test_structure_is_deterministic() -> None:
    pages = ["Section 1: Coverage\n" + "\n".join(clause(f"1.{i}", 120) for i in range(1, 12))]
    assert structure(pages, "w.pdf") == structure(pages, "w.pdf")


# Ingestor --------------------------------------------------------------------------------------

PAGES = ["Section 1: Coverage\n1.1 Cover. Cataract surgery is covered.\nSection 2: Exclusions\n2.1 Out. Cosmetic."]


class Recorder:
    def __init__(self) -> None:
        self.statuses: list[str] = []

    async def __call__(self, status: str) -> None:
        self.statuses.append(status)


class FlakyStore(OwnedMemoryStore):
    def __init__(self) -> None:
        super().__init__()
        self.fail_upsert = False

    async def upsert(self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]]) -> None:
        await super().upsert(ids, vectors, payloads)
        if self.fail_upsert:
            raise UpstreamUnavailable("vector store down")


def ingestor(store: Any = None, parser: Any = None, scanner: Any = None, embedder: Any = None) -> tuple[Ingestor, Any]:
    store = store if store is not None else OwnedMemoryStore()
    built = Ingestor(scanner or FakeScanner(), parser or FakeParser(PAGES), embedder or FakeEmbedder(), store)
    return built, store


async def test_ingest_reports_each_stage_and_indexes_owned_chunks_with_metadata() -> None:
    pipeline, store = ingestor()
    progress = Recorder()
    result = await pipeline.ingest(b"%PDF", REF, version=3, progress=progress)
    assert progress.statuses == ["scanning", "parsing", "indexing"]
    assert result.chunks == 2 and result.pages == 1
    payloads = sorted((p for _, p in store.points.values()), key=lambda p: p["position"])
    assert [(p["section"], p["clause_id"]) for p in payloads] == [("Coverage", "1.1"), ("Exclusions", "2.1")]
    for p in payloads:
        assert p["user_id"] == str(USER_A) and p["policy_id"] == str(REF.policy_id)
        assert p["document_id"] == str(REF.document_id) and p["version"] == 3
        assert p["pages"] == [1] and p["source"] == "wording.pdf"
        assert len(p["chunk_hash"]) == 64 and p["context"].startswith("From the ")
    assert set(store.points) == {chunk_point_id(REF.document_id, 0), chunk_point_id(REF.document_id, 1)}


async def test_the_embedded_text_carries_the_context_line() -> None:
    embedder = FakeEmbedder()
    pipeline, _ = ingestor(embedder=embedder)
    await pipeline.ingest(b"%PDF", REF, version=1, progress=Recorder())
    [batch] = embedder.calls
    assert batch[0].startswith("From the Coverage section of wording.pdf, clause 1.1.\n")


async def test_chunk_ids_are_per_document_and_position() -> None:
    other = uuid.uuid4()
    assert chunk_point_id(REF.document_id, 0) == chunk_point_id(REF.document_id, 0)
    assert chunk_point_id(REF.document_id, 0) != chunk_point_id(REF.document_id, 1)
    assert chunk_point_id(REF.document_id, 0) != chunk_point_id(other, 0)


async def test_reingesting_replaces_the_old_chunks_and_leaves_other_documents_alone() -> None:
    store = OwnedMemoryStore()
    parser = FakeParser(["Section 1: Coverage\n" + "\n".join(clause(f"1.{i}", 200) for i in range(1, 10))])
    pipeline, _ = ingestor(store=store, parser=parser)
    other = REF.model_copy(update={"document_id": uuid.uuid4()})
    await pipeline.ingest(b"%PDF", other, version=1, progress=Recorder())
    await pipeline.ingest(b"%PDF", REF, version=1, progress=Recorder())
    first = {i for i, (_, p) in store.points.items() if p["document_id"] == str(REF.document_id)}
    assert len(first) > 2
    # The same document, now shorter: stale chunks from the longer reading must go.
    parser.pages = PAGES
    await pipeline.ingest(b"%PDF", REF, version=1, progress=Recorder())
    mine = [p for _, p in store.points.values() if p["document_id"] == str(REF.document_id)]
    assert len(mine) == 2
    assert any(p["document_id"] == str(other.document_id) for _, p in store.points.values())


async def test_running_twice_gives_identical_points() -> None:
    pipeline, store = ingestor()
    await pipeline.ingest(b"%PDF", REF, version=1, progress=Recorder())
    before = dict(store.points)
    await pipeline.ingest(b"%PDF", REF, version=1, progress=Recorder())
    assert store.points == before


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"scanner": FakeScanner(clean=False)}, UNSAFE),
        ({"scanner": FakeScanner(error=UpstreamUnavailable("scan down"))}, PARSE_FAILED),
        ({"parser": FakeParser(error=UpstreamUnavailable("parser down"))}, PARSE_FAILED),
        ({"parser": FakeParser(error=InvalidInput("The file could not be read as a PDF"))}, UNREADABLE),
        ({"parser": FakeParser([])}, UNREADABLE),
        ({"parser": FakeParser(["   "])}, UNREADABLE),
    ],
)
async def test_failures_carry_a_reason_and_a_plain_message(kwargs: dict[str, Any], reason: str) -> None:
    pipeline, store = ingestor(**kwargs)
    with pytest.raises(IngestionFailed) as caught:
        await pipeline.ingest(b"%PDF", REF, version=1, progress=Recorder())
    assert caught.value.reason == reason
    assert caught.value.message == MESSAGES[reason]
    assert caught.value.retryable is (reason != UNSAFE)
    assert store.points == {}


async def test_an_unsafe_file_is_never_parsed() -> None:
    parser = FakeParser(PAGES)
    pipeline, _ = ingestor(parser=parser, scanner=FakeScanner(clean=False))
    with pytest.raises(IngestionFailed):
        await pipeline.ingest(b"%PDF", REF, version=1, progress=Recorder())
    assert parser.calls == 0


async def test_an_index_failure_leaves_no_partial_chunks() -> None:
    store = FlakyStore()
    pipeline, _ = ingestor(store=store)
    store.fail_upsert = True
    with pytest.raises(IngestionFailed) as caught:
        await pipeline.ingest(b"%PDF", REF, version=1, progress=Recorder())
    assert caught.value.reason == INDEX_FAILED
    assert store.points == {}


async def test_an_embedder_that_returns_too_few_vectors_fails_the_index() -> None:
    class Short(FakeEmbedder):
        async def embed(self, texts: list[str]) -> list[list[float]]:
            return (await super().embed(texts))[:-1]

    pipeline, store = ingestor(embedder=Short())
    with pytest.raises(IngestionFailed) as caught:
        await pipeline.ingest(b"%PDF", REF, version=1, progress=Recorder())
    assert caught.value.reason == INDEX_FAILED
    assert store.points == {}


async def test_large_documents_are_embedded_in_batches() -> None:
    embedder = FakeEmbedder()
    pages = ["\n".join(f"Section {i}: Part {i}\n{i}.1 Clause. Covered." for i in range(1, 151))]
    pipeline, store = ingestor(parser=FakeParser(pages), embedder=embedder)
    result = await pipeline.ingest(b"%PDF", REF, version=1, progress=Recorder())
    assert result.chunks == 150
    assert [len(batch) for batch in embedder.calls] == [64, 64, 22]
    assert len(store.points) == 150


# Retry -----------------------------------------------------------------------------------------


class FakeRetries:
    def __init__(self, ticket: RetryTicket | None | Exception) -> None:
        self.ticket = ticket
        self.restored: list[RetryTicket] = []
        self.calls: list[tuple[uuid.UUID, uuid.UUID, int]] = []

    async def reopen_failed(self, user_id: uuid.UUID, document_id: uuid.UUID, *, limit: int) -> RetryTicket | None:
        self.calls.append((user_id, document_id, limit))
        if isinstance(self.ticket, Exception):
            raise self.ticket
        return self.ticket

    async def restore_failure(self, user_id: uuid.UUID, ticket: RetryTicket) -> None:
        self.restored.append(ticket)


class OpenLimits:
    def __init__(self) -> None:
        self.checked = 0

    async def check_upload(self, session_id: uuid.UUID, ip: str | None) -> None:
        self.checked += 1


def retry_service(retries: FakeRetries, queue: Any = None) -> tuple[RetryService, Any, OpenLimits]:
    queue = queue or FakeQueue()
    limits = OpenLimits()
    return RetryService(retries, queue, limits, policy_limit=5), queue, limits  # type: ignore[arg-type]


DOC = uuid.uuid4()
TICKET = RetryTicket(policy_id=uuid.uuid4(), document_id=DOC, error=MESSAGES[PARSE_FAILED], reason=PARSE_FAILED)


async def test_retry_reopens_a_failed_document_and_queues_ids_with_a_fresh_key() -> None:
    service, queue, limits = retry_service(FakeRetries(TICKET))
    first = await service.retry(anon_session(USER_A), "198.18.0.1", DOC)
    await service.retry(anon_session(USER_A), "198.18.0.1", DOC)
    assert first.event_id and first.document_id == DOC and first.policy_id == TICKET.policy_id
    assert limits.checked == 2
    [(name, data), (_, again)] = queue.sent
    assert name == "document/uploaded"
    assert set(data) == {"user_id", "policy_id", "document_id", "ingest_key"}
    assert data["user_id"] == str(USER_A) and data["document_id"] == str(DOC)
    assert data["ingest_key"] != again["ingest_key"] != str(DOC)


async def test_retry_of_a_document_that_is_not_failed_queues_nothing() -> None:
    ticket = TICKET.model_copy(update={"error": None, "reason": None})
    service, queue, _ = retry_service(FakeRetries(ticket))
    accepted = await service.retry(anon_session(USER_A), None, DOC)
    assert accepted.event_id is None and queue.sent == []


async def test_retry_of_an_unknown_or_someone_elses_document_is_not_found() -> None:
    retries = FakeRetries(None)
    service, queue, _ = retry_service(retries)
    with pytest.raises(NotFound):
        await service.retry(anon_session(USER_B), None, DOC)
    assert retries.calls == [(USER_B, DOC, 5)]
    assert queue.sent == []


async def test_retry_refusals_pass_through_and_queue_nothing() -> None:
    service, queue, _ = retry_service(FakeRetries(NotRetryable("flagged")))
    with pytest.raises(NotRetryable):
        await service.retry(anon_session(USER_A), None, DOC)
    assert queue.sent == []


async def test_a_retry_that_cant_be_queued_puts_the_failure_back() -> None:
    class Down(FakeQueue):
        async def send(self, name: str, data: dict[str, Any]) -> str:
            raise UpstreamUnavailable("queue down")

    retries = FakeRetries(TICKET)
    service, _, _ = retry_service(retries, Down())
    with pytest.raises(UpstreamUnavailable):
        await service.retry(anon_session(USER_A), None, DOC)
    assert retries.restored == [TICKET]
