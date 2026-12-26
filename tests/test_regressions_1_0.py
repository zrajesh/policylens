"""Regression tests for the first independent evaluation of feature 1.0.

1. Delete my data and the sweep must reach everything: Inngest keeps event payloads and step and run
   outputs beyond our control, so those hold only opaque ids, counts and statuses. Questions and
   answers live in Postgres, owned by the session's user, and go with the purge.
2. A failed ingestion does not use a policy slot, and the same file twice does not take a second one.
3. (frontend, UploadPanel.test.tsx) A refused upload offers no Retry that can't work.
4. A window that refuses doesn't charge the other one, and a refused upload doesn't use upload quota.
"""

import json
import uuid
from typing import Any

import pytest

from policylens.adapters.ratelimit import InMemoryRateLimiter
from policylens.domain.errors import RateLimited
from policylens.services.limits import Limits, UsageLimits
from tests.test_acceptance_0_3 import synthetic_pdf
from tests.visitors import API, OpenSite, Site, Visitor

pytestmark = pytest.mark.integration

DOCUMENT_TEXT = "Ambulance cover is 2500 rupees per hospitalisation."
QUESTION = "What is the ambulance cover per hospitalisation?"
FILE_NAME = "my-family-floater.pdf"
ID_KEYS = {"user_id", "policy_id", "document_id", "message_id", "conversation_id", "top_k"}


async def _upload(visitor: Visitor, text: str = DOCUMENT_TEXT, name: str = FILE_NAME) -> Any:
    return await visitor.request(
        "POST", f"{API}/upload", files={"file": (name, synthetic_pdf(text), "application/pdf")}
    )


async def _messages_of(site: Site, user_id: uuid.UUID) -> list[uuid.UUID]:
    async with site.db.connect() as conn:
        from sqlalchemy import text

        rows = await conn.execute(
            text("select m.id from messages m join conversations c on c.id = m.conversation_id where c.user_id = :u"),
            {"u": user_id},
        )
        return [r[0] for r in rows]


# 1. Inngest holds only ids --------------------------------------------------------------------------


async def test_job_events_and_outputs_hold_only_ids_counts_and_statuses(open_site: OpenSite) -> None:
    async with open_site() as site:
        jobs = getattr(site.app.state, "jobs", None)
        history = getattr(jobs, "history", None)
        assert history is not None, "the in-process job runner records what it was sent and returned"
        visitor = site.visitor()
        await visitor.start()
        uploaded = await _upload(visitor)
        assert uploaded.status_code == 202, uploaded.text
        answer = await visitor.answer(QUESTION)
        assert "2500" in answer["answer"], "the answer still reaches its owner through GET /runs"
        assert answer["sources"] == [FILE_NAME]

        runs = history()
        assert len(runs) >= 2
        secrets = [DOCUMENT_TEXT, "Ambulance cover", QUESTION, "ambulance", answer["answer"], FILE_NAME, "pdf_path"]
        for name, data, state in runs:
            assert set(data) <= ID_KEYS, f"{name} carries {set(data) - ID_KEYS}"
            stored = json.dumps({"data": data, "output": state.output}, default=str).lower()
            for secret in secrets:
                assert secret.lower() not in stored, f"{name} keeps {secret!r}"


async def test_questions_and_answers_are_stored_and_purged_with_the_session(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        assert (await _upload(visitor)).status_code == 202
        await visitor.answer(QUESTION)
        user_id = await site.user_id(visitor)
        messages = await _messages_of(site, user_id)
        assert len(messages) == 2, "the question and its answer are kept in Postgres"
        contents = {
            await site.scalar("select role || ':' || content from messages where id = :m", m=m) for m in messages
        }
        assert f"user:{QUESTION}" in contents

        assert (await visitor.request("DELETE", f"{API}/session")).status_code == 204
        assert await site.scalar("select count(*) from conversations where user_id = :u", u=user_id) == 0
        assert await site.scalar("select count(*) from messages where id = any(:ids)", ids=messages) == 0


async def test_another_session_cant_read_an_answer_through_its_run(open_site: OpenSite) -> None:
    async with open_site() as site:
        a, b = site.visitor(), site.visitor()
        await a.start()
        await b.start()
        asked = await a.ask(QUESTION)
        assert asked.status_code == 202
        assert (await b.run(asked.json()["event_id"])).status_code == 404
        assert (await a.run(asked.json()["event_id"])).status_code == 200


async def test_documents_record_their_name_and_status(open_site: OpenSite) -> None:
    async with open_site() as site:
        columns = await site.scalar(
            "select count(*) from information_schema.columns "
            "where table_name = 'documents' and column_name = 'filename'"
        )
        assert columns == 1, "documents.filename holds the name, instead of the job event"
        visitor = site.visitor()
        await visitor.start()
        ids = (await _upload(visitor)).json()
        row = await site.scalar(
            "select d.filename || '/' || d.status || '/' || p.status from documents d "
            "join policies p on p.id = d.policy_id where d.id = :d",
            d=uuid.UUID(ids["document_id"]),
        )
        assert row == f"{FILE_NAME}/ready/ready"


# 2. Failed and duplicate uploads don't use policy slots ---------------------------------------------


async def test_a_failed_ingestion_is_marked_and_does_not_use_a_slot(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        broken = await visitor.request(
            "POST", f"{API}/upload", files={"file": ("broken.pdf", b"%PDF-1.4 not really a pdf", "application/pdf")}
        )
        assert broken.status_code == 202
        status = await site.scalar(
            "select status || '/' || coalesce(error, '') from documents where id = :d",
            d=uuid.UUID(broken.json()["document_id"]),
        )
        assert status.startswith("failed/") and len(status) > len("failed/")
        run = await visitor.run(broken.json()["event_id"])
        assert run.json()["status"] == "Failed"
        for i in range(3):
            assert (await _upload(visitor, f"Clause {i} of a readable policy.")).status_code == 202
        refused = await _upload(visitor, "One policy too many.")
        assert refused.status_code == 409
        assert refused.json()["error"]["code"] == "policy_limit_reached"
        info = (await visitor.request("GET", f"{API}/session")).json()
        assert info["policy_count"] == 3


async def test_the_same_file_twice_is_refused_without_using_a_slot(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        assert (await _upload(visitor)).status_code == 202
        again = await _upload(visitor, name="renamed-copy.pdf")
        assert again.status_code == 409
        assert again.json()["error"]["code"] == "duplicate_document"
        assert "already" in again.json()["error"]["message"]
        assert (await visitor.request("GET", f"{API}/session")).json()["policy_count"] == 1
        # Someone else may add the same file.
        other = site.visitor()
        await other.start()
        assert (await _upload(other)).status_code == 202


# 4. Fair rate limiting ---------------------------------------------------------------------------------


async def test_refused_uploads_do_not_use_upload_quota(open_site: OpenSite) -> None:
    async with open_site(RATE_UPLOADS_PER_SESSION="2") as site:
        visitor = site.visitor()
        await visitor.start()
        assert (await _upload(visitor)).status_code == 202
        for _ in range(3):
            assert (await _upload(visitor)).status_code == 409
        assert (await _upload(visitor, "A different policy.")).status_code == 202


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _limits(limiter: InMemoryRateLimiter, **overrides: int) -> UsageLimits:
    values = {
        "window_s": 3600,
        "uploads_per_session": 5,
        "uploads_per_ip": 5,
        "questions_per_session": 5,
        "questions_per_ip": 5,
        "sessions_per_ip": 5,
    } | overrides
    return UsageLimits(limiter, Limits(**values))


async def test_an_ip_refusal_does_not_charge_the_session() -> None:
    limiter = InMemoryRateLimiter(Clock())
    limits = _limits(limiter, uploads_per_ip=1, uploads_per_session=2)
    session = uuid.uuid4()
    await limits.check_upload(session, "198.18.9.1")
    for _ in range(3):
        with pytest.raises(RateLimited):
            await limits.check_upload(session, "198.18.9.1")
    # The session used 1 of its 2; refusals by the IP window did not count against it.
    await limits.check_upload(session, "198.18.9.2")


async def test_retry_after_comes_from_the_window_that_refused() -> None:
    clock = Clock()
    limiter = InMemoryRateLimiter(clock)
    limits = _limits(limiter, questions_per_session=1, questions_per_ip=100)
    session = uuid.uuid4()
    await limits.check_question(session, "198.18.9.3")  # the session window opens at t=0
    clock.now = 600
    with pytest.raises(RateLimited) as caught:
        await limits.check_question(session, "198.18.9.4")  # a fresh IP window opens at t=600
    assert caught.value.retry_after_s == 3000


async def test_the_session_ended_message_does_not_ask_for_a_reload(open_site: OpenSite) -> None:
    async with open_site() as site:
        r = await site.visitor().request("GET", f"{API}/session")
        assert r.status_code == 401
        assert "reload" not in r.json()["error"]["message"].lower()
