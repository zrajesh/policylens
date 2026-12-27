"""Acceptance tests for feature 1.13: policy summary extraction.

1. Every extracted field has a source citation.
2. Fields below the confidence threshold are marked needs review.
3. Field accuracy on the synthetic evaluation set is at least 90%.

The summary-card fields of PRD F3 are extracted when a policy is ingested, each with its source
(document, page, section, clause and a quote) and a confidence. GET /policies/{id}/summary shows them
to the policy's owner only. Synthetic data only.
"""

import uuid
from typing import Any

import pytest
from policylens.services.summary import CONFIDENCE_THRESHOLD, FIELD_KEYS, summarize

from policylens.services.structure import structure
from tests.policy_document import PolicyDocument, synthetic_policy
from tests.summary_eval_set import FIELDS, Case, build_case, evaluation_set
from tests.visitors import API, OpenSite, Visitor

pytestmark = pytest.mark.integration


async def ingest(visitor: Visitor, content: bytes, name: str = "wording.pdf") -> dict[str, Any]:
    done = await visitor.upload(name=name, content=content)
    assert done.status_code == 202, done.text
    body: dict[str, Any] = done.json()
    return body


async def summary(visitor: Visitor, policy_id: str) -> Any:
    return await visitor.request("GET", f"{API}/policies/{policy_id}/summary")


def matches(key: str, got: object, want: object) -> bool:
    if isinstance(want, list) and isinstance(got, list):
        return sorted(map(str, got)) == sorted(map(str, want)) if key == "key_sub_limits" else got == want
    return got == want


def test_the_summary_covers_every_field_of_the_card() -> None:
    assert tuple(FIELD_KEYS) == FIELDS


# 1. Every extracted field has a source citation.


async def test_every_extracted_field_has_a_source_citation(open_site: OpenSite) -> None:
    case = build_case(7)
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        body = await ingest(visitor, case.content)
        r = await summary(visitor, body["policy_id"])
        assert r.status_code == 200, r.text
        card = r.json()
        assert card["policy_id"] == body["policy_id"]
        assert [f["key"] for f in card["fields"]] == list(FIELDS)
        extracted = [f for f in card["fields"] if f["value"] is not None]
        assert len(extracted) >= 12
        for f in extracted:
            citation = f["citation"]
            assert citation is not None, f["key"]
            assert citation["document_id"] == body["document_id"]
            assert 1 <= citation["page"] <= len(case.pages)
            assert citation["section"]
            assert citation["quote"].strip()
            # The quote is really on that page of the document.
            page_text = " ".join(case.pages[citation["page"] - 1].split())
            assert " ".join(citation["quote"].split()) in page_text, (f["key"], citation["quote"])
            if citation["section"] != "Preamble":
                assert citation["clause_id"], f["key"]
            assert 0 <= f["confidence"] <= 1
            assert f["label"]


async def test_a_field_not_in_the_policy_has_no_value_and_needs_review(open_site: OpenSite) -> None:
    # The structural test policy has no insurer, plan or summary numbers in it.
    policy: PolicyDocument = synthetic_policy(8)
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        body = await ingest(visitor, policy.content)
        card = (await summary(visitor, body["policy_id"])).json()
        insurer = next(f for f in card["fields"] if f["key"] == "insurer")
        assert insurer["value"] is None and insurer["citation"] is None
        assert insurer["needs_review"] is True


async def test_only_the_owner_sees_the_summary(open_site: OpenSite) -> None:
    async with open_site() as site:
        owner, stranger = site.visitor(), site.visitor()
        await owner.start()
        await stranger.start()
        body = await ingest(owner, build_case(8).content)
        assert (await summary(stranger, body["policy_id"])).status_code == 404
        assert (await summary(owner, str(uuid.uuid4()))).status_code == 404
        assert (await summary(owner, "not-a-uuid")).status_code == 404
        assert (
            await owner.request("GET", f"{API}/policies/{body['policy_id']}/summary", cookie=False)
        ).status_code == 401


async def test_the_summary_is_gone_with_the_policy(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        body = await ingest(visitor, build_case(9).content)
        assert (await summary(visitor, body["policy_id"])).status_code == 200
        assert (await visitor.request("DELETE", f"{API}/policies/{body['policy_id']}")).status_code == 204
        assert (await summary(visitor, body["policy_id"])).status_code == 404
        rows = await site.scalar("select count(*) from policy_fields where policy_id = :p", p=body["policy_id"])
        assert rows == 0


async def test_a_policy_still_being_read_has_an_empty_summary(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        made = await visitor.request("POST", f"{API}/policies", json={"name": "Not yet uploaded"})
        r = await summary(visitor, made.json()["id"])
        assert r.status_code == 200
        assert r.json()["fields"] == []


# 2. Fields below the confidence threshold are marked needs review.


async def test_needs_review_follows_the_confidence_threshold(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        body = await ingest(visitor, build_case(10).content)
        card = (await summary(visitor, body["policy_id"])).json()
        assert card["confidence_threshold"] == CONFIDENCE_THRESHOLD
        for f in card["fields"]:
            assert f["needs_review"] is (f["value"] is None or f["confidence"] < CONFIDENCE_THRESHOLD), f


def test_a_field_stated_two_different_ways_is_marked_needs_review() -> None:
    pages = [
        "Health Plan - Policy Wording\nInsurer: Synthetic Assurance Ltd\n"
        "Section 2: Schedule of Benefits\n2.1 Co-payment. A co-payment of 10% applies to every claim.\n"
        "2.2 Co-payment for seniors. A co-payment of 20% applies to every claim."
    ]
    fields = {f.key: f for f in summarize(structure(pages, "w.pdf").chunks)}
    co_pay = fields["co_pay"]
    assert co_pay.value in (10, 20)
    assert co_pay.confidence < CONFIDENCE_THRESHOLD and co_pay.needs_review


def test_a_clearly_stated_field_is_not_marked_needs_review() -> None:
    pages = ["Section 2: Schedule of Benefits\n2.1 Co-payment. A co-payment of 20% applies to every claim."]
    co_pay = next(f for f in summarize(structure(pages, "w.pdf").chunks) if f.key == "co_pay")
    assert co_pay.value == 20 and co_pay.confidence >= CONFIDENCE_THRESHOLD and not co_pay.needs_review


# 3. Field accuracy on the synthetic evaluation set is at least 90%.


def accuracy(cases: list[Case]) -> tuple[float, list[tuple[int, str, object, object]]]:
    misses: list[tuple[int, str, object, object]] = []
    total = 0
    for index, case in enumerate(cases):
        got = {f.key: f.value for f in summarize(structure(case.pages, "wording.pdf").chunks)}
        for key in FIELDS:
            total += 1
            if not matches(key, got.get(key), case.truth[key]):
                misses.append((index, key, got.get(key), case.truth[key]))
    return 1 - len(misses) / total, misses


def test_field_accuracy_on_the_evaluation_set_is_at_least_90_percent() -> None:
    cases = evaluation_set(40)
    score, misses = accuracy(cases)
    assert score >= 0.90, f"accuracy {score:.1%}; first misses: {misses[:10]}"


async def test_the_running_app_extracts_the_same_values(open_site: OpenSite) -> None:
    """The evaluation, end to end: PDF upload, parser simulator, ingestion, stored fields, API."""
    cases = evaluation_set(5)
    async with open_site(SESSION_POLICY_LIMIT="10") as site:
        visitor = site.visitor()
        await visitor.start()
        right = total = 0
        for index, case in enumerate(cases):
            body = await ingest(visitor, case.content, name=f"policy-{index}.pdf")
            card = (await summary(visitor, body["policy_id"])).json()
            values = {f["key"]: f["value"] for f in card["fields"]}
            for key in FIELDS:
                total += 1
                right += matches(key, values.get(key), case.truth[key])
        assert right / total >= 0.90, f"{right}/{total}"
