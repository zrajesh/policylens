"""Acceptance tests for feature 1.10: the ingestion pipeline.

1. A synthetic 40-page policy reaches ready, with chunks carrying user_id, policy_id, document_id,
   version, section, clause_id and pages.
2. No chunk crosses a section boundary.
3. Re-running ingestion for the same document creates no duplicates.
4. A parser failure ends in failed with a reason and can be retried.

The real app runs with every provider simulated, jobs in-process, real Postgres and Qdrant. Synthetic
data only.
"""

import uuid
from typing import Any

import pytest

from policylens.domain.errors import UpstreamUnavailable
from tests.policy_document import SECTIONS, PolicyDocument, synthetic_policy
from tests.visitors import API, OpenSite, Site, Visitor

pytestmark = pytest.mark.integration

UPLOADED = "document/uploaded"


async def points(site: Site, user_id: uuid.UUID, document_id: str) -> list[tuple[str, dict[str, Any]]]:
    """(id, payload) of every Qdrant point of one document, read with the owner filter."""
    from qdrant_client import AsyncQdrantClient
    from qdrant_client.models import FieldCondition, Filter, MatchValue

    client = AsyncQdrantClient(url=site.qdrant_url, timeout=10)
    try:
        flt = Filter(
            must=[
                FieldCondition(key="user_id", match=MatchValue(value=str(user_id))),
                FieldCondition(key="document_id", match=MatchValue(value=document_id)),
            ]
        )
        found: list[tuple[str, dict[str, Any]]] = []
        offset = None
        while True:
            batch, offset = await client.scroll(
                site.collection, scroll_filter=flt, limit=256, offset=offset, with_payload=True
            )
            found += [(str(p.id), p.payload or {}) for p in batch]
            if offset is None:
                return found
    finally:
        await client.close()


async def document(site: Site, document_id: str) -> dict[str, Any]:
    async with site.db.connect() as conn:
        from sqlalchemy import text

        row = (
            (
                await conn.execute(
                    text(
                        "select d.status, d.error, d.pages, d.version, p.status as policy_status"
                        " from documents d join policies p on p.id = d.policy_id where d.id = :d"
                    ),
                    {"d": document_id},
                )
            )
            .mappings()
            .first()
        )
    assert row is not None
    return dict(row)


async def ingest(visitor: Visitor, policy: PolicyDocument, name: str = "health shield wording.pdf") -> dict[str, Any]:
    done = await visitor.upload(name=name, content=policy.content)
    assert done.status_code == 202, done.text
    body: dict[str, Any] = done.json()
    return body


async def retry(visitor: Visitor, document_id: str) -> Any:
    return await visitor.request("POST", f"{API}/documents/{document_id}/retry")


@pytest.fixture(scope="module")
def policy() -> PolicyDocument:
    return synthetic_policy(40)


# 1. A synthetic 40-page policy reaches ready, with full chunk metadata.


async def test_a_40_page_policy_reaches_ready_with_chunk_metadata(open_site: OpenSite, policy: PolicyDocument) -> None:
    assert policy.pages == 40
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        body = await ingest(visitor, policy)
        row = await document(site, body["document_id"])
        assert row["status"] == "ready", row
        assert row["error"] is None
        assert row["policy_status"] == "ready"
        assert row["pages"] == 40

        user_id = await site.user_id(visitor)
        found = await points(site, user_id, body["document_id"])
        assert len(found) >= 40, "a 40-page policy is more than a handful of chunks"
        for _, payload in found:
            assert payload["user_id"] == str(user_id)
            assert payload["policy_id"] == body["policy_id"]
            assert payload["document_id"] == body["document_id"]
            assert payload["version"] == row["version"] == 1
            if payload["section"] == "Preamble":
                # The cover page before the first section belongs to no clause.
                assert payload["clause_id"] is None
                assert payload["pages"] == [1]
            else:
                assert payload["section"] in SECTIONS, payload["section"]
                assert payload["clause_id"] in policy.clauses, payload["clause_id"]
            assert payload["pages"], "every chunk names its pages"
            assert all(isinstance(p, int) and 1 <= p <= 40 for p in payload["pages"])
            assert payload["pages"] == sorted(payload["pages"])
            assert payload["text"].strip()
        # Every clause of the policy is indexed somewhere, and every section is present.
        indexed = {c for _, p in found for c in p["clause_ids"]}
        assert set(policy.clauses) <= indexed
        assert {p["section"] for _, p in found} - {"Preamble"} == set(SECTIONS)

        # The pages run to the end of the policy: the last clauses are on its last pages.
        assert max(max(p["pages"]) for _, p in found) >= 39


async def test_chunks_are_found_by_the_owner_only(open_site: OpenSite, policy: PolicyDocument) -> None:
    async with open_site() as site:
        owner, other = site.visitor(), site.visitor()
        await owner.start()
        await other.start()
        await ingest(owner, policy)
        assert (await owner.answer("What is the room rent limit?"))["num_contexts"] > 0
        assert (await other.answer("What is the room rent limit?"))["num_contexts"] == 0


# 2. No chunk crosses a section boundary.


async def test_no_chunk_crosses_a_section_boundary(open_site: OpenSite, policy: PolicyDocument) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        body = await ingest(visitor, policy)
        found = await points(site, await site.user_id(visitor), body["document_id"])
        assert found
        for _, payload in found:
            section = payload["section"]
            for clause_id in payload["clause_ids"]:
                assert policy.clauses[clause_id] == section, (clause_id, section)
            # No other section's heading is inside the chunk.
            for number, other in enumerate(SECTIONS, start=1):
                if other != section:
                    assert f"Section {number}: {other}" not in payload["text"]


async def test_the_benefits_table_stays_whole_in_one_chunk(open_site: OpenSite, policy: PolicyDocument) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        body = await ingest(visitor, policy)
        found = await points(site, await site.user_id(visitor), body["document_id"])
        holding = [p for _, p in found if "| Room rent |" in p["text"]]
        assert holding, "the table is indexed"
        whole = [p for p in holding if all(row in p["text"] for row in policy.table)]
        assert whole, "one chunk holds every row of the table"
        assert whole[0]["section"] == "Schedule of Benefits"


# 3. Re-running ingestion creates no duplicates.


async def test_rerunning_ingestion_for_the_same_document_creates_no_duplicates(
    open_site: OpenSite, policy: PolicyDocument
) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        body = await ingest(visitor, policy)
        user_id = await site.user_id(visitor)
        first = sorted(i for i, _ in await points(site, user_id, body["document_id"]))
        assert first
        event = {"user_id": str(user_id), "policy_id": body["policy_id"], "document_id": body["document_id"]}
        for _ in range(2):
            await site.app.state.jobs.send(UPLOADED, event)
        again = sorted(i for i, _ in await points(site, user_id, body["document_id"]))
        assert again == first
        assert await site.vector_count(user_id) == len(first)
        assert (await document(site, body["document_id"]))["status"] == "ready"
        # Retrying a document that is not failed queues nothing.
        r = await retry(visitor, body["document_id"])
        assert r.status_code == 202, r.text
        assert r.json()["event_id"] is None


# 4. A parser failure ends in failed with a reason and can be retried.


async def test_a_parser_failure_ends_in_failed_with_a_reason_and_can_be_retried(
    open_site: OpenSite, policy: PolicyDocument, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with open_site() as site:
        parser = site.app.state.providers.parser
        real = parser.parse

        async def broken(content: bytes, filename: str) -> Any:
            raise UpstreamUnavailable("parser could not read the document")

        monkeypatch.setattr(parser, "parse", broken)
        visitor = site.visitor()
        await visitor.start()
        body = await ingest(visitor, policy)
        run = await visitor.run(body["event_id"])
        assert run.json()["status"] == "Failed", run.text
        row = await document(site, body["document_id"])
        assert row["status"] == "failed"
        assert row["error"], "a failed document carries the reason shown to its owner"
        assert "read" in row["error"].lower() or "try again" in row["error"].lower(), row["error"]
        user_id = await site.user_id(visitor)
        assert await points(site, user_id, body["document_id"]) == []

        # Someone else can't retry it; neither can anyone retry an id that doesn't exist.
        stranger = site.visitor()
        await stranger.start()
        assert (await retry(stranger, body["document_id"])).status_code == 404
        assert (await retry(visitor, str(uuid.uuid4()))).status_code == 404
        assert (await retry(visitor, "not-a-uuid")).status_code in (404, 422)
        assert (await document(site, body["document_id"]))["status"] == "failed"

        # The parser recovers: Retry reads the document again and it reaches ready.
        monkeypatch.setattr(parser, "parse", real)
        r = await retry(visitor, body["document_id"])
        assert r.status_code == 202, r.text
        assert r.json()["event_id"]
        assert r.json()["document_id"] == body["document_id"]
        assert (await visitor.run(r.json()["event_id"])).json()["status"] == "Completed"
        row = await document(site, body["document_id"])
        assert row["status"] == "ready", row
        assert row["error"] is None
        assert row["policy_status"] == "ready"
        assert len(await points(site, user_id, body["document_id"])) >= 40


async def test_an_unreadable_pdf_fails_with_a_reason(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        broken = b"%PDF-1.7\n" + uuid.uuid4().hex.encode() + b" this is not really a PDF\n%%EOF\n"
        body = await ingest(visitor, PolicyDocument(content=broken, pages=0), name="broken.pdf")
        row = await document(site, body["document_id"])
        assert row["status"] == "failed"
        assert row["error"]
        assert (await retry(visitor, body["document_id"])).status_code == 202


async def test_an_infected_file_fails_and_cannot_be_retried(open_site: OpenSite, policy: PolicyDocument) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        infected = policy.content + b"\n% X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*\n"
        body = await ingest(visitor, PolicyDocument(content=infected, pages=40), name="infected.pdf")
        row = await document(site, body["document_id"])
        assert row["status"] == "failed"
        assert row["error"]
        assert await points(site, await site.user_id(visitor), body["document_id"]) == []
        r = await retry(visitor, body["document_id"])
        assert r.status_code == 409, r.text
