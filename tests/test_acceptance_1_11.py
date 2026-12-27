"""Acceptance tests for feature 1.11: processing status.

1. Status updates appear live without refresh.
2. Failed documents show the reason and Retry works.
3. Library shows loading, empty, error with retry, data and refetching states (frontend tests; here the
   data behind it: the session's documents, its own only).

The stream is GET /api/v1/documents/events (text/event-stream): a `documents` event with the session's
documents at once and again whenever one changes. The tests shorten its lifetime so the in-process
client can read the whole response. Synthetic data only.
"""

import asyncio
import json
import uuid
from typing import Any

import pytest

from policylens.domain.errors import UpstreamUnavailable
from tests.visitors import API, OpenSite, Visitor

pytestmark = pytest.mark.integration

FAST_STREAM = {"STATUS_POLL_S": "0.02", "STATUS_STREAM_MAX_S": "1.5"}


def events(body: str) -> list[tuple[str, Any]]:
    """(event name, parsed data) of every event in an SSE body; comments and retry lines are skipped."""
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


async def stream(visitor: Visitor, **kwargs: Any) -> Any:
    return await visitor.request("GET", f"{API}/documents/events", **kwargs)


def snapshots(body: str) -> list[list[dict[str, Any]]]:
    return [data["items"] for name, data in events(body) if name == "documents"]


def statuses(snaps: list[list[dict[str, Any]]], document_id: str) -> list[str]:
    seen: list[str] = []
    for items in snaps:
        for item in items:
            if item["id"] == document_id and (not seen or seen[-1] != item["status"]):
                seen.append(item["status"])
    return seen


# 1. Status updates appear live without refresh.


async def test_status_changes_stream_live_from_upload_to_ready(
    open_site: OpenSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with open_site(**FAST_STREAM) as site:
        parser = site.app.state.providers.parser
        real = parser.parse
        reached = asyncio.Event()
        release = asyncio.Event()

        async def slow(content: bytes, filename: str) -> Any:
            reached.set()
            await release.wait()
            return await real(content, filename)

        monkeypatch.setattr(parser, "parse", slow)
        visitor = site.visitor()
        await visitor.start()
        listening = asyncio.create_task(stream(visitor))
        await asyncio.sleep(0.2)
        uploading = asyncio.create_task(visitor.upload(name="star-health.pdf"))
        await asyncio.wait_for(reached.wait(), 10)
        await asyncio.sleep(0.3)  # the stream sees the document while it is being read
        release.set()
        done = await uploading
        assert done.status_code == 202, done.text
        r = await listening
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].startswith("text/event-stream")
        assert r.headers["cache-control"] == "no-store"
        assert "retry:" in r.text
        snaps = snapshots(r.text)
        assert snaps[0] == [], "the first event is the library as it was when the stream opened"
        seen = statuses(snaps, done.json()["document_id"])
        assert "parsing" in seen, seen
        assert seen[-1] == "ready", seen
        assert seen.index("parsing") < seen.index("ready")
        last = next(item for item in snaps[-1] if item["id"] == done.json()["document_id"])
        assert last["policy_id"] == done.json()["policy_id"]
        assert last["policy_name"] == "star-health"
        assert last["filename"] == "star-health.pdf"
        assert last["error"] is None
        assert last["retryable"] is False
        # An event is sent only when something changed.
        assert all(a != b for a, b in zip(snaps, snaps[1:], strict=False))


async def test_the_stream_needs_a_session_and_shows_only_the_sessions_own_documents(open_site: OpenSite) -> None:
    async with open_site(**FAST_STREAM) as site:
        owner = site.visitor()
        await owner.start()
        stranger = site.visitor()
        await stranger.start()
        done = await owner.upload()
        assert done.status_code == 202, done.text
        assert (await stream(owner, cookie=False)).status_code == 401
        assert (await owner.request("GET", f"{API}/documents", cookie=False)).status_code == 401
        theirs = await stream(stranger)
        assert theirs.status_code == 200
        assert all(items == [] for items in snapshots(theirs.text))
        listed = await stranger.request("GET", f"{API}/documents")
        assert listed.status_code == 200
        assert listed.json()["items"] == []
        mine = await owner.request("GET", f"{API}/documents")
        assert [item["id"] for item in mine.json()["items"]] == [done.json()["document_id"]]
        assert mine.json()["items"][0]["status"] == "ready"


async def test_the_stream_ends_when_the_session_is_deleted(open_site: OpenSite) -> None:
    async with open_site(STATUS_POLL_S="0.02", STATUS_STREAM_MAX_S="30") as site:
        visitor = site.visitor()
        await visitor.start()
        token = visitor.token
        listening = asyncio.create_task(stream(visitor))
        await asyncio.sleep(0.3)
        assert (await visitor.request("DELETE", f"{API}/session")).status_code == 204
        r = await asyncio.wait_for(listening, 5)
        assert r.status_code == 200
        assert token not in r.text


# 2. Failed documents show the reason and Retry works.


async def test_a_failed_document_streams_its_reason_and_retry_streams_it_to_ready(
    open_site: OpenSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with open_site(**FAST_STREAM) as site:
        parser = site.app.state.providers.parser
        real = parser.parse

        async def broken(content: bytes, filename: str) -> Any:
            raise UpstreamUnavailable("parser could not read the document")

        monkeypatch.setattr(parser, "parse", broken)
        visitor = site.visitor()
        await visitor.start()
        done = await visitor.upload(name="wording.pdf")
        assert done.status_code == 202, done.text
        document_id = done.json()["document_id"]
        listed = (await visitor.request("GET", f"{API}/documents")).json()["items"]
        failed = next(item for item in listed if item["id"] == document_id)
        assert failed["status"] == "failed"
        assert failed["error"], "the reason is shown to its owner"
        assert failed["retryable"] is True

        monkeypatch.setattr(parser, "parse", real)
        listening = asyncio.create_task(stream(visitor))
        await asyncio.sleep(0.2)
        retried = await visitor.request("POST", f"{API}/documents/{document_id}/retry")
        assert retried.status_code == 202, retried.text
        snaps = snapshots((await listening).text)
        seen = statuses(snaps, document_id)
        assert seen[0] == "failed" and seen[-1] == "ready", seen
        last = next(item for item in snaps[-1] if item["id"] == document_id)
        assert last["error"] is None


async def test_an_unsafe_file_shows_its_reason_and_is_not_retryable(open_site: OpenSite) -> None:
    async with open_site(**FAST_STREAM) as site:
        visitor = site.visitor()
        await visitor.start()
        from tests.test_acceptance_0_3 import synthetic_pdf

        infected = synthetic_pdf(f"Policy {uuid.uuid4().hex}") + (
            b"\n% X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*\n"
        )
        done = await visitor.upload(name="infected.pdf", content=infected)
        assert done.status_code == 202, done.text
        items = (await visitor.request("GET", f"{API}/documents")).json()["items"]
        item = next(i for i in items if i["id"] == done.json()["document_id"])
        assert item["status"] == "failed"
        assert item["error"]
        assert item["retryable"] is False
