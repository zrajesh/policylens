"""Acceptance tests for feature 1.9: direct upload to storage.

1. A 20 MB PDF uploads without passing through the API.
2. Non-PDF, oversized and mismatched-hash uploads are rejected with clear reasons.
3. Duplicate uploads are detected by hash and reported, not silently dropped.

The flow: POST /policies/{id}/documents declares the file (name, size, SHA-256, type) and gets a signed
upload URL valid for 10 minutes; the browser PUTs the file straight to storage; POST
/documents/{id}/complete checks what arrived (size, type, PDF header, SHA-256) and emits
document/uploaded. Locally the storage simulator stands in for R2. Synthetic data only.
"""

import hashlib
import io
import time
import uuid
from collections.abc import Awaitable, Callable, MutableMapping
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
import pytest

from tests.test_acceptance_0_3 import synthetic_pdf
from tests.visitors import API, CSRF, OpenSite, Site, Visitor

pytestmark = pytest.mark.integration

POLICIES = f"{API}/policies"
MB = 1024 * 1024


def big_pdf(size: int) -> bytes:
    """A valid PDF of about `size` bytes: one page of text plus an uncompressed filler stream."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject

    base = synthetic_pdf(f"Room rent is capped at 1 percent of the sum insured. {uuid.uuid4().hex}")
    writer = PdfWriter(clone_from=io.BytesIO(base))
    filler = DecodedStreamObject()
    filler.set_data(b"0" * size)
    writer._root_object[NameObject("/PLFiller")] = writer._add_object(filler)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def unique_pdf(text: str = "Cataract surgery is covered up to 40000 rupees per eye.") -> bytes:
    return synthetic_pdf(f"{text} Copy {uuid.uuid4().hex[:12]}.")


def sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


async def new_policy(visitor: Visitor, name: str = "Family floater") -> str:
    r = await visitor.request("POST", POLICIES, json={"name": name})
    assert r.status_code == 201, r.text
    policy_id: str = r.json()["id"]
    return policy_id


def declaration(content: bytes, **overrides: Any) -> dict[str, Any]:
    return {
        "filename": "policy wording.pdf",
        "size_bytes": len(content),
        "sha256": sha(content),
        "content_type": "application/pdf",
    } | overrides


async def start(visitor: Visitor, policy_id: str, content: bytes, **overrides: Any) -> httpx.Response:
    return await visitor.request("POST", f"{POLICIES}/{policy_id}/documents", json=declaration(content, **overrides))


async def put(http: httpx.AsyncClient, ticket: dict[str, Any], content: bytes) -> httpx.Response:
    """What the browser does: PUT the file to the signed URL with the headers it came with, no cookie."""
    upload = ticket["upload"]
    return await http.request(upload["method"], upload["url"], content=content, headers=upload["headers"])


async def complete(visitor: Visitor, document_id: str) -> httpx.Response:
    return await visitor.request("POST", f"{API}/documents/{document_id}/complete")


async def upload(
    site: Site, visitor: Visitor, policy_id: str, content: bytes, sent: bytes | None = None, **overrides: Any
) -> httpx.Response:
    """Declare `content`, PUT `sent` (default: the same bytes), then complete. Returns the complete response."""
    started = await start(visitor, policy_id, content, **overrides)
    assert started.status_code == 201, started.text
    ticket = started.json()
    stored = await put(site.http, ticket, content if sent is None else sent)
    assert stored.status_code in (200, 201, 204), stored.text
    return await complete(visitor, ticket["document_id"])


async def document_row(site: Site, document_id: str) -> dict[str, Any]:
    async with site.db.connect() as conn:
        from sqlalchemy import text

        row = (
            (
                await conn.execute(
                    text("select status, error, sha256, storage_key from documents where id = :d"), {"d": document_id}
                )
            )
            .mappings()
            .first()
        )
    assert row is not None
    return dict(row)


def stored_objects(sim_dir: Path) -> list[Path]:
    root = sim_dir / "storage"
    return [p for p in root.rglob("*") if p.is_file() and not p.name.startswith(".")] if root.exists() else []


def counting(app: Any, seen: MutableMapping[str, int]) -> Callable[..., Awaitable[None]]:
    """Wrap the ASGI app and add up the request body bytes received under each path prefix."""

    async def wrapped(scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await app(scope, receive, send)
            return
        prefix = "api" if scope["path"].startswith(f"{API}/") else "other"

        async def counted() -> Any:
            message = await receive()
            if message["type"] == "http.request":
                seen[prefix] = seen.get(prefix, 0) + len(message.get("body", b""))
            return message

        await app(scope, counted, send)

    return wrapped


# The contract.


async def test_start_returns_a_signed_put_url_valid_for_ten_minutes(open_site: OpenSite, tmp_path: Path) -> None:
    async with open_site(SIM_DIR=str(tmp_path / "sim")) as site:
        visitor = site.visitor()
        await visitor.start()
        policy_id = await new_policy(visitor)
        content = unique_pdf()
        before = time.time()
        r = await start(visitor, policy_id, content)
        assert r.status_code == 201, r.text
        ticket = r.json()
        assert ticket["policy_id"] == policy_id
        assert ticket["status"] == "awaiting_upload"
        assert ticket["upload"]["method"] == "PUT"
        assert ticket["upload"]["headers"] == {"Content-Type": "application/pdf"}
        expires = datetime.fromisoformat(ticket["upload"]["expires_at"]).timestamp()
        assert before + 595 <= expires <= time.time() + 605
        # The URL is storage's, not an API route, and carries no session.
        assert not urlsplit(ticket["upload"]["url"]).path.startswith(f"{API}/")
        assert visitor.token not in ticket["upload"]["url"]


async def test_a_pdf_goes_from_start_to_put_to_complete_and_is_indexed(open_site: OpenSite, tmp_path: Path) -> None:
    async with open_site(SIM_DIR=str(tmp_path / "sim")) as site:
        visitor = site.visitor()
        await visitor.start()
        policy_id = await new_policy(visitor)
        r = await upload(site, visitor, policy_id, unique_pdf())
        assert r.status_code == 202, r.text
        body = r.json()
        assert body["policy_id"] == policy_id
        assert body["event_id"]
        run = await visitor.run(body["event_id"])
        assert run.json()["status"] == "Completed", run.text
        assert (await document_row(site, body["document_id"]))["status"] == "ready"
        assert (await visitor.answer())["num_contexts"] > 0


# 1. A 20 MB PDF uploads without passing through the API.


async def test_a_20_mb_pdf_uploads_without_passing_through_the_api(open_site: OpenSite, tmp_path: Path) -> None:
    sim = tmp_path / "sim"
    async with open_site(SIM_DIR=str(sim)) as site:
        seen: dict[str, int] = {}
        transport = httpx.ASGITransport(app=counting(site.app, seen), client=("10.0.0.1", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="https://testserver") as http:
            visitor = Visitor(http, site.visitor().ip)
            site.visitors.append(visitor)
            await visitor.start()
            policy_id = await new_policy(visitor)
            content = big_pdf(20 * MB)
            assert len(content) >= 20 * MB
            r = await upload(
                Site(**{**site.__dict__, "http": http}), visitor, policy_id, content, filename="big wording.pdf"
            )
            assert r.status_code == 202, r.text
        # Every byte of the file went to storage; the API saw only small JSON bodies.
        assert seen.get("api", 0) < 64 * 1024, seen
        assert seen.get("other", 0) >= len(content)
        assert [p.read_bytes() == content for p in stored_objects(sim)] == [True]


async def test_the_old_upload_route_through_the_api_is_gone(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        r = await visitor.request("POST", f"{API}/upload", files={"file": ("p.pdf", unique_pdf(), "application/pdf")})
        assert r.status_code in (404, 405), r.text


async def test_the_signed_url_refuses_tampering_and_expiry(open_site: OpenSite, tmp_path: Path) -> None:
    async with open_site(SIM_DIR=str(tmp_path / "sim")) as site:
        visitor = site.visitor()
        await visitor.start()
        policy_id = await new_policy(visitor)
        content = unique_pdf()
        ticket = (await start(visitor, policy_id, content)).json()
        url = urlsplit(ticket["upload"]["url"])
        query = dict(parse_qsl(url.query))

        def with_query(**changes: str) -> str:
            return str(urlunsplit(url._replace(query=urlencode(query | changes))))

        headers = ticket["upload"]["headers"]
        forged = await site.http.put(with_query(sig="0" * 64), content=content, headers=headers)
        later = await site.http.put(
            with_query(expires=str(int(query["expires"]) + 3600)), content=content, headers=headers
        )
        other_type = await site.http.put(
            ticket["upload"]["url"], content=content, headers={"Content-Type": "text/html"}
        )
        other_key = await site.http.put(
            urlunsplit(url._replace(path=url.path.rsplit("/", 1)[0] + "/other.pdf")), content=content, headers=headers
        )
        for refused in (forged, later, other_type, other_key):
            assert refused.status_code == 403, refused.text
        assert stored_objects(tmp_path / "sim") == []


# 2. Non-PDF, oversized and mismatched-hash uploads are rejected with clear reasons.


@pytest.mark.parametrize(
    "overrides",
    [{"content_type": "text/plain"}, {"filename": "notes.txt"}, {"content_type": "application/x-msdownload"}],
)
async def test_a_declared_non_pdf_is_refused_before_any_upload(open_site: OpenSite, overrides: dict[str, Any]) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        policy_id = await new_policy(visitor)
        r = await start(visitor, policy_id, unique_pdf(), **overrides)
        assert r.status_code == 422, r.text
        error = r.json()["error"]
        assert error["code"] == "not_a_pdf"
        assert "PDF" in error["message"]


async def test_a_declared_oversized_file_is_refused_before_any_upload(open_site: OpenSite) -> None:
    async with open_site(MAX_UPLOAD_BYTES=str(25 * MB)) as site:
        visitor = site.visitor()
        await visitor.start()
        policy_id = await new_policy(visitor)
        r = await start(visitor, policy_id, unique_pdf(), size_bytes=25 * MB + 1)
        assert r.status_code == 413, r.text
        error = r.json()["error"]
        assert error["code"] == "file_too_large"
        assert "25 MB" in error["message"]


@pytest.mark.parametrize(
    "overrides", [{"sha256": "abc"}, {"sha256": "G" * 64}, {"size_bytes": 0}, {"size_bytes": -5}, {"filename": ""}]
)
async def test_a_malformed_declaration_is_a_validation_error(open_site: OpenSite, overrides: dict[str, Any]) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        policy_id = await new_policy(visitor)
        r = await start(visitor, policy_id, unique_pdf(), **overrides)
        assert r.status_code == 422, r.text
        assert r.json()["error"]["code"] == "validation_error"


async def test_a_file_that_is_not_a_pdf_inside_is_rejected_on_complete(open_site: OpenSite, tmp_path: Path) -> None:
    sim = tmp_path / "sim"
    async with open_site(SIM_DIR=str(sim)) as site:
        visitor = site.visitor()
        await visitor.start()
        policy_id = await new_policy(visitor)
        fake = b"MZ\x90\x00 an executable pretending to be a PDF " + uuid.uuid4().bytes
        r = await upload(site, visitor, policy_id, fake)
        assert r.status_code == 422, r.text
        error = r.json()["error"]
        assert error["code"] == "not_a_pdf"
        assert "PDF" in error["message"]
        document_id = await only_document_id(site, visitor)
        row = await document_row(site, document_id)
        assert (row["status"], row["error"]) == ("failed", error["message"])
        assert stored_objects(sim) == []  # the rejected file is not kept


async def test_a_file_larger_than_the_limit_is_rejected_on_complete(open_site: OpenSite, tmp_path: Path) -> None:
    sim = tmp_path / "sim"
    async with open_site(SIM_DIR=str(sim), MAX_UPLOAD_BYTES=str(64 * 1024)) as site:
        visitor = site.visitor()
        await visitor.start()
        policy_id = await new_policy(visitor)
        small = unique_pdf()
        oversized = big_pdf(200 * 1024)
        # Declared small (and the declared hash matches what is sent), but what arrives is over the limit.
        r = await upload(site, visitor, policy_id, small, sent=oversized, sha256=sha(oversized))
        assert r.status_code == 413, r.text
        error = r.json()["error"]
        assert error["code"] == "file_too_large"
        assert "64 KB" in error["message"]
        assert stored_objects(sim) == []


async def test_a_file_whose_hash_does_not_match_is_rejected_on_complete(open_site: OpenSite, tmp_path: Path) -> None:
    sim = tmp_path / "sim"
    async with open_site(SIM_DIR=str(sim)) as site:
        visitor = site.visitor()
        await visitor.start()
        policy_id = await new_policy(visitor)
        declared = unique_pdf("Maternity is covered after a waiting period of 9 months.")
        swapped = unique_pdf("Maternity is covered after a waiting period of 2 months.")
        assert len(declared) == len(swapped)
        r = await upload(site, visitor, policy_id, declared, sent=swapped)
        assert r.status_code == 422, r.text
        error = r.json()["error"]
        assert error["code"] == "hash_mismatch"
        assert "upload it again" in error["message"].lower()
        assert stored_objects(sim) == []
        assert (await document_row(site, await only_document_id(site, visitor)))["status"] == "failed"


async def test_a_file_whose_size_does_not_match_is_rejected_on_complete(open_site: OpenSite, tmp_path: Path) -> None:
    async with open_site(SIM_DIR=str(tmp_path / "sim")) as site:
        visitor = site.visitor()
        await visitor.start()
        policy_id = await new_policy(visitor)
        content = unique_pdf()
        r = await upload(site, visitor, policy_id, content, sent=content + b"\n% trailing bytes")
        assert r.status_code == 422, r.text
        assert r.json()["error"]["code"] == "size_mismatch"


async def test_complete_before_the_file_arrives_says_so_and_can_be_retried(open_site: OpenSite, tmp_path: Path) -> None:
    async with open_site(SIM_DIR=str(tmp_path / "sim")) as site:
        visitor = site.visitor()
        await visitor.start()
        policy_id = await new_policy(visitor)
        content = unique_pdf()
        ticket = (await start(visitor, policy_id, content)).json()
        early = await complete(visitor, ticket["document_id"])
        assert early.status_code == 409, early.text
        assert early.json()["error"]["code"] == "upload_missing"
        assert (await put(site.http, ticket, content)).status_code in (200, 201, 204)
        done = await complete(visitor, ticket["document_id"])
        assert done.status_code == 202, done.text


async def test_a_rejected_upload_frees_its_hash_for_a_good_copy(open_site: OpenSite, tmp_path: Path) -> None:
    async with open_site(SIM_DIR=str(tmp_path / "sim")) as site:
        visitor = site.visitor()
        await visitor.start()
        policy_id = await new_policy(visitor)
        content = unique_pdf()
        bad = await upload(site, visitor, policy_id, content, sent=content[:-1] + b"X")
        assert bad.status_code == 422
        good = await upload(site, visitor, policy_id, content)
        assert good.status_code == 202, good.text


# 3. Duplicate uploads are detected by hash and reported, not silently dropped.


async def test_a_duplicate_is_reported_when_it_is_declared(open_site: OpenSite, tmp_path: Path) -> None:
    async with open_site(SIM_DIR=str(tmp_path / "sim")) as site:
        visitor = site.visitor()
        await visitor.start()
        first_policy = await new_policy(visitor, "First")
        content = unique_pdf()
        first = await upload(site, visitor, first_policy, content)
        assert first.status_code == 202, first.text
        second_policy = await new_policy(visitor, "Second")
        r = await start(visitor, second_policy, content, filename="renamed copy.pdf")
        assert r.status_code == 409, r.text
        error = r.json()["error"]
        assert error["code"] == "duplicate_document"
        assert "already added" in error["message"]
        assert error["details"] == {"policy_id": first_policy, "document_id": first.json()["document_id"]}


async def test_a_duplicate_raced_past_the_declaration_is_reported_on_complete(
    open_site: OpenSite, tmp_path: Path
) -> None:
    sim = tmp_path / "sim"
    async with open_site(SIM_DIR=str(sim)) as site:
        visitor = site.visitor()
        await visitor.start()
        policy_id = await new_policy(visitor)
        content = unique_pdf()
        # Two tabs declare the same file before either finishes.
        a = (await start(visitor, policy_id, content)).json()
        b = (await start(visitor, policy_id, content)).json()
        for ticket in (a, b):
            assert (await put(site.http, ticket, content)).status_code in (200, 201, 204)
        assert (await complete(visitor, a["document_id"])).status_code == 202
        r = await complete(visitor, b["document_id"])
        assert r.status_code == 409, r.text
        error = r.json()["error"]
        assert error["code"] == "duplicate_document"
        assert error["details"] == {"policy_id": policy_id, "document_id": a["document_id"]}
        assert (await document_row(site, b["document_id"]))["status"] == "failed"
        assert len(stored_objects(sim)) == 1  # only the kept copy remains


async def test_the_same_file_in_two_sessions_is_not_a_duplicate(open_site: OpenSite, tmp_path: Path) -> None:
    async with open_site(SIM_DIR=str(tmp_path / "sim")) as site:
        content = unique_pdf()
        for _ in range(2):
            visitor = site.visitor()
            await visitor.start()
            r = await upload(site, visitor, await new_policy(visitor), content)
            assert r.status_code == 202, r.text


# Scoping: a session only ever reaches its own policies and documents.


async def test_another_session_cannot_start_or_complete_an_upload(open_site: OpenSite, tmp_path: Path) -> None:
    async with open_site(SIM_DIR=str(tmp_path / "sim")) as site:
        a, b = site.visitor(), site.visitor()
        await a.start()
        await b.start()
        policy_id = await new_policy(a)
        content = unique_pdf()
        ticket = (await start(a, policy_id, content)).json()
        assert (await put(site.http, ticket, content)).status_code in (200, 201, 204)
        assert (await start(b, policy_id, unique_pdf())).status_code == 404
        theirs = await complete(b, ticket["document_id"])
        nobody = await complete(b, str(uuid.uuid4()))
        assert theirs.status_code == nobody.status_code == 404
        assert (await complete(a, ticket["document_id"])).status_code == 202


async def test_uploads_need_a_session_and_the_csrf_header(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        policy_id = await new_policy(visitor)
        path = f"{POLICIES}/{policy_id}/documents"
        assert (await visitor.request("POST", path, cookie=False, json=declaration(b"%PDF-"))).status_code == 401
        assert (await visitor.request("POST", path, csrf=False, json=declaration(b"%PDF-"))).status_code == 403
        done = f"{API}/documents/{uuid.uuid4()}/complete"
        assert (await visitor.request("POST", done, cookie=False)).status_code == 401
        assert CSRF  # the visitor sends it by default


async def only_document_id(site: Site, visitor: Visitor) -> str:
    user = await site.user_id(visitor)
    document_id = await site.scalar("select id::text from documents where user_id = :u", u=user)
    assert document_id
    return str(document_id)
