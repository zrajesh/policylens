"""Regressions from the first evaluation of 1.9 (direct upload), over HTTP against the real app.

1. The signed upload link stayed writable after complete, so a checked file could be swapped for
   unchecked bytes before (or after) ingestion read it.
2. Uploads that failed or were abandoned held a policy slot each, until the session had to be wiped.
"""

import hashlib
import uuid
from pathlib import Path

import pytest

from tests.test_acceptance_0_3 import synthetic_pdf
from tests.visitors import API, OpenSite

pytestmark = pytest.mark.integration


def pdf(text: str) -> bytes:
    return synthetic_pdf(f"{text} Copy {uuid.uuid4().hex[:12]}.")


def declaration(content: bytes) -> dict[str, object]:
    return {
        "filename": "wording.pdf",
        "size_bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "content_type": "application/pdf",
    }


async def test_a_put_after_complete_cannot_change_the_kept_file(open_site: OpenSite, tmp_path: Path) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        policy = (await visitor.request("POST", f"{API}/policies", json={"name": "Swap"})).json()["id"]
        content = pdf("Cataract surgery is covered up to 40000 rupees per eye.")
        ticket = (await visitor.request("POST", f"{API}/policies/{policy}/documents", json=declaration(content))).json()
        link = ticket["upload"]
        assert (await site.http.put(link["url"], content=content, headers=link["headers"])).status_code == 200
        done = await visitor.request("POST", f"{API}/documents/{ticket['document_id']}/complete")
        assert done.status_code == 202, done.text

        # The link is still within its 10 minutes: whatever it writes now is never read.
        swapped = b"MZ" + b"\x00" * 300_000
        await site.http.put(link["url"], content=swapped, headers=link["headers"])
        again = await visitor.request("POST", f"{API}/documents/{ticket['document_id']}/complete")
        assert again.status_code == 202
        user = await site.user_id(visitor)
        [kept] = await site.storage_keys(user)
        assert kept.startswith(f"documents/{user}/")
        stored = next(p for p in (site.sim_dir / "storage").rglob("*") if p.as_posix().endswith(kept))
        assert stored.read_bytes() == content
        assert (await visitor.answer())["num_contexts"] > 0


async def test_failed_and_abandoned_uploads_do_not_lock_the_session_out(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        # Three uploads that never finish: declared, but the file never arrives (tab closed, offline).
        for i in range(3):
            policy = (await visitor.request("POST", f"{API}/policies", json={"name": f"Dropped {i}"})).json()["id"]
            started = await visitor.request("POST", f"{API}/policies/{policy}/documents", json=declaration(pdf(str(i))))
            assert started.status_code == 201
        refused = await visitor.request("POST", f"{API}/policies", json={"name": "Fourth"})
        assert refused.status_code == 409  # while their links are live, they hold their slots
        # Once their links expire, they free their slots by themselves.
        user = await site.user_id(visitor)
        await site.execute(
            "update documents set upload_expires_at = now() - interval '1 second' where user_id = :u", u=user
        )
        r = await visitor.upload("Room rent is capped at 1 percent of the sum insured.")
        assert r.status_code == 202, r.text
        statuses = await site.scalar(
            "select string_agg(status, ',' order by created_at) from policies where user_id = :u", u=user
        )
        assert statuses == "failed,failed,failed,ready"
        assert (await visitor.request("GET", f"{API}/session")).json()["policy_count"] == 1


async def test_a_rejected_upload_frees_its_slot_even_without_the_app_cleaning_up(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        for i in range(3):
            policy = (await visitor.request("POST", f"{API}/policies", json={"name": f"Bad {i}"})).json()["id"]
            content = pdf(f"bad {i}")
            ticket = (
                await visitor.request("POST", f"{API}/policies/{policy}/documents", json=declaration(content))
            ).json()
            link = ticket["upload"]
            await site.http.put(link["url"], content=content[:-1] + b"?", headers=link["headers"])
            done = await visitor.request("POST", f"{API}/documents/{ticket['document_id']}/complete")
            assert done.json()["error"]["code"] == "hash_mismatch"
        assert (await visitor.request("GET", f"{API}/session")).json()["policy_count"] == 0
        assert (await visitor.upload()).status_code == 202
