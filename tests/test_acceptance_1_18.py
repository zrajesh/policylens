"""Acceptance tests for feature 1.18: the document viewer (the API half).

1. A citation opens the correct page (the page the quote is on) on the synthetic set at least 95% of
   the time. The viewer finds and highlights the quote on that page (frontend e2e, e2e/viewer.spec.ts).
2. The viewer is not in the initial bundle (frontend e2e).
3. Another user's document URL is refused.

`GET /api/v1/documents/{document_id}/file` returns `{url, expires_at, filename, pages}`: a short-lived
signed link to the session's own stored PDF. Real app, every provider simulated, real Postgres and
Qdrant. Synthetic data only.
"""

import io
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from pypdf import PdfReader

from tests.policy_document import _TOPICS, PolicyDocument, synthetic_policy
from tests.test_acceptance_1_15 import answer_of, ask, conversation, ready_policy
from tests.visitors import API, OpenSite, Visitor

pytestmark = pytest.mark.integration

# The longest a file link may stay valid.
LINK_MAX = timedelta(minutes=5)


def normal(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


async def file_link(visitor: Visitor, document_id: str) -> dict[str, Any]:
    r = await visitor.request("GET", f"{API}/documents/{document_id}/file")
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def fetch(visitor: Visitor, url: str) -> Any:
    # The link is the only credential: it is fetched without the session cookie.
    return await visitor.request("GET", url, cookie=False)


async def test_the_owner_gets_a_short_lived_link_to_their_own_file(open_site: OpenSite) -> None:
    policy = synthetic_policy(target_pages=3)
    async with open_site() as site:
        a = site.visitor()
        await a.start()
        mine = await ready_policy(a, policy, name="shield.pdf")
        link = await file_link(a, mine["document_id"])
        assert set(link) == {"url", "expires_at", "filename", "pages"}
        assert link["filename"] == "shield.pdf"
        assert link["pages"] == policy.pages
        expires = datetime.fromisoformat(link["expires_at"])
        assert datetime.now(UTC) < expires <= datetime.now(UTC) + LINK_MAX + timedelta(seconds=5)

        got = await fetch(a, link["url"])
        assert got.status_code == 200, got.text
        assert got.headers["content-type"].startswith("application/pdf")
        assert got.content == policy.content
        # A file link is never cached by a shared cache.
        assert "no-store" in got.headers.get("cache-control", "") or "private" in got.headers.get("cache-control", "")


async def test_another_users_document_url_is_refused(open_site: OpenSite) -> None:
    async with open_site() as site:
        a, b = site.visitor(), site.visitor()
        await a.start()
        await b.start()
        mine = await ready_policy(a, synthetic_policy(target_pages=2))
        theirs = await ready_policy(b, synthetic_policy(target_pages=2))
        path = f"{API}/documents/{mine['document_id']}/file"

        refused = await b.request("GET", path)
        assert refused.status_code == 404, refused.text
        unknown = await b.request("GET", f"{API}/documents/{uuid.uuid4()}/file")
        assert unknown.status_code == 404
        # Refused the same way: B can't tell A's document from one that doesn't exist.
        assert refused.json()["error"]["message"] == unknown.json()["error"]["message"]
        assert (await a.request("GET", path, cookie=False)).status_code == 401
        assert (await b.request("GET", f"{API}/documents/not-an-id/file")).status_code in (404, 422)

        # A signed link can't be bent to another file: swapping in A's key, or stretching its expiry,
        # breaks the signature.
        b_link = urlsplit((await file_link(b, theirs["document_id"]))["url"])
        a_link = urlsplit((await file_link(a, mine["document_id"]))["url"])
        swapped = f"{a_link.path}?{b_link.query}"
        assert (await fetch(b, swapped)).status_code == 403
        query = {k: v[0] for k, v in parse_qs(b_link.query).items()}
        query["expires"] = str(int(query["expires"]) + 3600)
        assert (await fetch(b, f"{b_link.path}?{urlencode(query)}")).status_code == 403
        # An upload link's PUT signature never reads a file.
        query = {k: v[0] for k, v in parse_qs(b_link.query).items()} | {"method": "PUT"}
        assert (await fetch(b, f"{b_link.path}?{urlencode(query)}")).status_code == 403


async def test_only_a_kept_file_has_a_link(open_site: OpenSite) -> None:
    async with open_site() as site:
        a = site.visitor()
        await a.start()
        created = await a.request("POST", f"{API}/policies", json={"name": "Waiting"})
        assert created.status_code == 201, created.text
        declared = await a.request(
            "POST",
            f"{API}/policies/{created.json()['id']}/documents",
            json={"filename": "w.pdf", "size_bytes": 1000, "sha256": "a" * 64, "content_type": "application/pdf"},
        )
        assert declared.status_code == 201, declared.text
        # Still waiting for its file: there is nothing to show yet.
        waiting = await a.request("GET", f"{API}/documents/{declared.json()['document_id']}/file")
        assert waiting.status_code == 404


async def test_a_deleted_policys_file_link_stops_working(open_site: OpenSite) -> None:
    async with open_site() as site:
        a = site.visitor()
        await a.start()
        mine = await ready_policy(a, synthetic_policy(target_pages=2))
        link = await file_link(a, mine["document_id"])
        assert (await a.request("DELETE", f"{API}/policies/{mine['policy_id']}")).status_code == 204
        assert (await a.request("GET", f"{API}/documents/{mine['document_id']}/file")).status_code == 404
        assert (await fetch(a, link["url"])).status_code in (403, 404)


def page_texts(policy: PolicyDocument) -> list[str]:
    return [normal(page.extract_text() or "") for page in PdfReader(io.BytesIO(policy.content)).pages]


SYNTHETIC_QUESTIONS = [
    *(f"Is {topic} covered?" for topics in _TOPICS.values() for topic in topics),
    "What is the room rent limit?",
    "Is there a co-payment on claims?",
    "How do I make a cashless claim?",
    "What documents are needed for reimbursement?",
]


@pytest.mark.parametrize("seed", [3, 11])
async def test_a_citation_names_the_page_its_quote_is_on(open_site: OpenSite, seed: int) -> None:
    """The synthetic set: every topic of two multi-page policies, whose clauses often run across a
    page break. A citation's page must be the page its quote starts on."""
    policy = synthetic_policy(target_pages=6, seed=seed)
    pages = page_texts(policy)
    async with open_site() as site:
        a = site.visitor()
        await a.start()
        mine = await ready_policy(a, policy)
        chat = await conversation(a, mine["policy_id"])
        cited = right = 0
        misses: list[tuple[str, int, str]] = []
        for question in SYNTHETIC_QUESTIONS:
            for citation in answer_of(await ask(a, chat, question))["citations"]:
                cited += 1
                quote = normal(citation["quote"])
                page = pages[citation["page"] - 1] if 0 < citation["page"] <= len(pages) else ""
                # The quote starts on its page (it may run on to the next one).
                head = quote[: min(len(quote), 40)]
                if head in page:
                    right += 1
                else:
                    misses.append((question, citation["page"], quote[:60]))
        assert cited >= 25, cited
        assert right / cited >= 0.95, (right, cited, misses)
