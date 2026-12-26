"""Regression tests for the first evaluation of the policies API (1.8).

- A forged but well-formed cursor was a 500; it must be a 422 like any other bad cursor.
- Deleting a policy left the answers built from it readable through GET /runs and in the messages table.
- Non-canonical spellings of an id reached the policy.
"""

import base64
import json
import uuid

import pytest

from tests.visitors import API, OpenSite

pytestmark = pytest.mark.integration

POLICIES = f"{API}/policies"


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


@pytest.mark.parametrize(
    "raw",
    [
        b'["2020-01-01T00:00:00+00:00",123]',
        b'["2020-01-01T00:00:00+00:00",true]',
        b'["2020-01-01T00:00:00+00:00",["a"]]',
        b'["9999-12-31T23:59:59-14:00","00000000-0000-0000-0000-000000000001"]',
        b'["0001-01-01T00:00:00+14:00","00000000-0000-0000-0000-000000000001"]',
    ],
)
async def test_a_forged_cursor_is_a_422_not_a_500(open_site: OpenSite, raw: bytes) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        r = await visitor.request("GET", POLICIES, params={"cursor": b64(raw)})
        assert r.status_code == 422, r.text
        assert r.json()["error"]["code"] == "validation_error"


async def test_only_the_canonical_id_reaches_a_policy(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        made = (await visitor.request("POST", POLICIES, json={"name": "One URL"})).json()
        pid = uuid.UUID(made["id"])
        assert (await visitor.request("GET", f"{POLICIES}/{pid}")).status_code == 200
        for spelling in (str(pid).upper(), pid.hex, f"{{{pid}}}", f"urn:uuid:{pid}"):
            assert (await visitor.request("GET", f"{POLICIES}/{spelling}")).status_code == 404, spelling


async def test_deleting_a_policy_deletes_the_answers_built_from_it(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        user = await site.user_id(visitor)
        gone = await visitor.upload("Cataract surgery is covered up to 40000 rupees per eye.", name="Gone.pdf")
        kept = await visitor.upload("Dental treatment is excluded unless caused by an accident.", name="Kept.pdf")
        for upload in (gone, kept):
            assert (await visitor.run(upload.json()["event_id"])).json()["status"] == "Completed"

        # An answer asked across all policies that drew on the policy about to go.
        asked = await visitor.ask("Is cataract surgery covered?")
        assert asked.status_code == 202
        cited_run = await visitor.run(asked.json()["event_id"])
        assert cited_run.json()["status"] == "Completed"
        assert "Gone.pdf" in cited_run.json()["output"]["sources"]
        # An answer that drew only on the policy that stays.
        kept_conversation = await site.scalar("insert into conversations (user_id) values (:u) returning id", u=user)
        kept_answer = await site.scalar(
            "insert into messages (conversation_id, role, content, answer_json) "
            "values (:c, 'assistant', 'Dental is excluded.', cast(:j as jsonb)) returning id",
            c=kept_conversation,
            j=json.dumps({"sources": ["Kept.pdf"], "policy_ids": [kept.json()["policy_id"]]}),
        )
        # A conversation about the deleted policy itself.
        about = await site.scalar(
            "insert into conversations (user_id, policy_id) values (:u, :p) returning id",
            u=user,
            p=uuid.UUID(gone.json()["policy_id"]),
        )
        await site.execute(
            "insert into messages (conversation_id, role, content) values (:c, 'user', 'Synthetic question')", c=about
        )

        r = await visitor.request("DELETE", f"{POLICIES}/{gone.json()['policy_id']}")
        assert r.status_code == 204

        # The answers that drew on the deleted policy can no longer be read, by any route.
        assert (await visitor.run(asked.json()["event_id"])).status_code == 404
        remaining = await site.scalar(
            "select count(*) from messages m join conversations c on c.id = m.conversation_id "
            "where c.user_id = :u and (m.content ilike '%cataract%' or m.answer_json::text ilike '%Gone.pdf%')",
            u=user,
        )
        assert remaining == 0
        assert await site.scalar("select count(*) from conversations where id = :c", c=about) == 0
        # Answers built only from the policy that stays are untouched.
        assert await site.scalar("select count(*) from messages where id = :m", m=kept_answer) == 1
