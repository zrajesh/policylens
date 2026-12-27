"""Acceptance tests for feature 1.16: conversations.

1. Conversations are private to their owner.
2. History reloads with verdicts and citations intact.

`GET /api/v1/conversations?policy_id=&cursor=&limit=` lists the session's conversations, newest first,
across all policies or about one; `GET /api/v1/conversations/{id}` reads one and
`GET /api/v1/conversations/{id}/messages?cursor=&limit=` its history, oldest first. Real app, every
provider simulated, real Postgres and Qdrant. Synthetic data only.
"""

import uuid
from typing import Any

import pytest

from tests.policy_document import PolicyDocument, synthetic_policy
from tests.test_acceptance_1_15 import answer_of, ask, conversation, ready_policy
from tests.visitors import API, OpenSite, Visitor

pytestmark = pytest.mark.integration


@pytest.fixture()
def policy() -> PolicyDocument:
    return synthetic_policy(target_pages=4)


async def listing(visitor: Visitor, **params: Any) -> dict[str, Any]:
    r = await visitor.request("GET", f"{API}/conversations", params=params)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def history(visitor: Visitor, conversation_id: str, **params: Any) -> dict[str, Any]:
    r = await visitor.request("GET", f"{API}/conversations/{conversation_id}/messages", params=params)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def test_a_conversation_is_listed_and_read_only_by_its_owner(open_site: OpenSite, policy: PolicyDocument) -> None:
    async with open_site() as site:
        a, b = site.visitor(), site.visitor()
        await a.start()
        await b.start()
        mine = await ready_policy(a, policy)
        about_policy = await conversation(a, mine["policy_id"])
        await ask(a, about_policy, "Is cataract surgery covered?")

        assert [c["id"] for c in (await listing(a))["items"]] == [about_policy]
        assert (await listing(b))["items"] == []

        for path in (f"/conversations/{about_policy}", f"/conversations/{about_policy}/messages"):
            theirs = await b.request("GET", f"{API}{path}")
            assert theirs.status_code == 404, (path, theirs.text)
            unknown = await b.request("GET", f"{API}{path.replace(about_policy, str(uuid.uuid4()))}")
            assert unknown.status_code == 404
            # Refused the same way: B can't tell A's conversation from one that doesn't exist.
            assert theirs.json()["error"]["message"] == unknown.json()["error"]["message"]
            anonymous = await a.request("GET", f"{API}{path}", cookie=False)
            assert anonymous.status_code == 401

        # Filtering by someone else's policy is refused like an unknown policy, and lists nothing.
        by_their_policy = await b.request("GET", f"{API}/conversations", params={"policy_id": mine["policy_id"]})
        assert by_their_policy.status_code == 404
        assert (await a.request("GET", f"{API}/conversations", cookie=False)).status_code == 401


async def test_conversations_are_listed_per_policy_or_across_all_with_a_cursor(
    open_site: OpenSite, policy: PolicyDocument
) -> None:
    async with open_site() as site:
        a = site.visitor()
        await a.start()
        mine = await ready_policy(a, policy)
        across = [await conversation(a) for _ in range(2)]
        about = [await conversation(a, mine["policy_id"]) for _ in range(2)]
        await ask(a, about[1], "Is cataract surgery covered?")

        everything = await listing(a)
        assert [c["id"] for c in everything["items"]] == [*reversed(about), *reversed(across)]
        assert everything["next_cursor"] is None
        first = everything["items"][0]
        assert set(first) == {"id", "policy_id", "title", "verdicts", "created_at", "updated_at"}
        assert first["policy_id"] == mine["policy_id"]
        # A conversation is named after its first question; the verdicts of its answers come with it.
        assert first["title"] == "Is cataract surgery covered?"
        assert len(first["verdicts"]) == 1
        assert everything["items"][1]["title"] is None and everything["items"][1]["verdicts"] == []

        only_policy = await listing(a, policy_id=mine["policy_id"])
        assert [c["id"] for c in only_policy["items"]] == list(reversed(about))

        seen: list[str] = []
        page = await listing(a, limit=3)
        seen += [c["id"] for c in page["items"]]
        assert page["next_cursor"]
        page = await listing(a, limit=3, cursor=page["next_cursor"])
        seen += [c["id"] for c in page["items"]]
        assert page["next_cursor"] is None
        assert seen == [c["id"] for c in everything["items"]]

        for bad in ({"limit": 0}, {"limit": 101}, {"cursor": "not-a-cursor"}, {"policy_id": "nope"}):
            r = await a.request("GET", f"{API}/conversations", params=bad)
            assert r.status_code in (404, 422), (bad, r.text)
            assert r.status_code == (404 if "policy_id" in bad else 422), bad


async def test_history_reloads_with_verdicts_and_citations_intact(open_site: OpenSite, policy: PolicyDocument) -> None:
    async with open_site() as site:
        a = site.visitor()
        await a.start()
        mine = await ready_policy(a, policy)
        chat = await conversation(a, mine["policy_id"])
        questions = [
            "Is cataract surgery covered?",
            "What about the waiting period for it?",
            "Is cosmetic surgery covered?",
        ]
        streamed: list[tuple[str, dict[str, Any]]] = []
        for question in questions:
            found = await ask(a, chat, question)
            done = next(data for name, data in found if name == "done")
            streamed.append((done["message_id"], answer_of(found)))
        assert any(contract["citations"] for _, contract in streamed)

        read = await a.request("GET", f"{API}/conversations/{chat}")
        assert read.status_code == 200, read.text
        assert read.json()["title"] == questions[0]
        assert read.json()["policy_id"] == mine["policy_id"]

        body = await history(a, chat)
        assert body["next_cursor"] is None
        messages = body["items"]
        assert [m["role"] for m in messages] == ["user", "assistant"] * 3
        for index, question in enumerate(questions):
            asked, answered = messages[2 * index], messages[2 * index + 1]
            message_id, contract = streamed[index]
            assert asked["content"] == question and asked["answer"] is None
            assert answered["id"] == message_id
            assert answered["reply_to"] == asked["id"]
            # Exactly what the stream's answer event said: verdict, summary, conditions, citations, all of it.
            assert answered["answer"] == contract
            assert answered["content"] == contract["summary"]
            assert set(answered) == {"id", "role", "content", "answer", "reply_to", "created_at"}

        # Paged, oldest first, without repeats.
        seen: list[str] = []
        cursor = None
        while True:
            page = await history(a, chat, limit=4, **({"cursor": cursor} if cursor else {}))
            seen += [m["id"] for m in page["items"]]
            cursor = page["next_cursor"]
            if cursor is None:
                break
        assert seen == [m["id"] for m in messages]

        # Nothing the user shouldn't see is in the history: no policy ids, passages or prompts.
        raw = (await a.request("GET", f"{API}/conversations/{chat}/messages")).text
        assert "policy_ids" not in raw and "passages" not in raw and "downgraded" not in raw


async def test_history_survives_a_new_visit_with_the_same_session(open_site: OpenSite, policy: PolicyDocument) -> None:
    async with open_site() as site:
        a = site.visitor()
        await a.start()
        await ready_policy(a, policy)
        chat = await conversation(a)
        found = await ask(a, chat, "Is cataract surgery covered?")
        contract = answer_of(found)
        again = site.visitor()
        again.token = a.token
        body = await history(again, chat)
        assert body["items"][1]["answer"] == contract
        # A second session sees none of it.
        other = site.visitor()
        await other.start()
        assert (await other.request("GET", f"{API}/conversations/{chat}/messages")).status_code == 404
