"""Conversations (1.16) beyond the acceptance tests: titles, the verdict cap, paging edge cases,
forged cursors, older answers, and what deleting a policy or the session leaves behind."""

import base64
import json
import uuid

import pytest

from policylens.repositories.resources import TITLE_MAX, conversation_title
from tests.policy_document import synthetic_policy
from tests.test_acceptance_1_15 import ask, conversation, ready_policy
from tests.visitors import API, OpenSite


@pytest.mark.parametrize(
    ("question", "title"),
    [
        ("Is cataract surgery covered?", "Is cataract surgery covered?"),
        ("  Is   cataract\n covered? ", "Is cataract covered?"),
        ("word " * 30, ("word " * 15).strip() + "…"),
        ("x" * 200, "x" * (TITLE_MAX - 1) + "…"),
    ],
)
def test_a_conversation_is_named_after_its_first_question_cut_at_a_word(question: str, title: str) -> None:
    made = conversation_title(question)
    assert made == title
    assert len(made) <= TITLE_MAX


@pytest.mark.integration
async def test_the_title_is_the_first_question_and_the_list_keeps_the_five_latest_verdicts(open_site: OpenSite) -> None:
    async with open_site() as site:
        a = site.visitor()
        await a.start()
        await ready_policy(a, synthetic_policy(target_pages=2))
        chat = await conversation(a)
        verdicts = []
        for n in range(6):
            found = await ask(a, chat, f"Question {n}: is cataract surgery covered?")
            verdicts.append(next(data for name, data in found if name == "answer")["answer"]["verdict"])
        listed = (await a.request("GET", f"{API}/conversations")).json()["items"][0]
        assert listed["title"] == "Question 0: is cataract surgery covered?"
        assert listed["verdicts"] == verdicts[1:]
        assert listed["updated_at"] > listed["created_at"]


@pytest.mark.integration
async def test_forged_or_foreign_cursors_are_refused_or_harmless(open_site: OpenSite) -> None:
    async with open_site() as site:
        a, b = site.visitor(), site.visitor()
        await a.start()
        await b.start()
        mine = [await conversation(a) for _ in range(3)]
        page = (await a.request("GET", f"{API}/conversations", params={"limit": 1})).json()
        # B replaying A's cursor sees only B's own (none), never A's.
        replay = await b.request("GET", f"{API}/conversations", params={"cursor": page["next_cursor"]})
        assert replay.status_code == 200 and replay.json()["items"] == []
        # Anything the server did not make is a 422: bad JSON, a naive time, bad characters, too long.
        for bad in (
            base64.urlsafe_b64encode(b'["not a time","x"]').decode().rstrip("="),
            base64.urlsafe_b64encode(json.dumps(["2026-01-01T00:00:00", mine[0]]).encode()).decode().rstrip("="),
            "%%%",
            "a" * 201,
        ):
            for path in ("/conversations", f"/conversations/{mine[0]}/messages"):
                r = await a.request("GET", f"{API}{path}", params={"cursor": bad})
                assert r.status_code == 422, (path, bad, r.text)
        for limit in (0, 101, -1, "x"):
            r = await a.request("GET", f"{API}/conversations/{mine[0]}/messages", params={"limit": limit})
            assert r.status_code == 422


@pytest.mark.integration
async def test_an_empty_conversation_has_an_empty_history_and_an_older_answer_has_no_contract(
    open_site: OpenSite,
) -> None:
    async with open_site() as site:
        a = site.visitor()
        await a.start()
        chat = await conversation(a)
        empty = (await a.request("GET", f"{API}/conversations/{chat}/messages")).json()
        assert empty == {"items": [], "next_cursor": None}
        user_id = await site.user_id(a)
        question = await site.scalar(
            "insert into messages (conversation_id, role, content) values (:c, 'user', 'Old question') returning id",
            c=uuid.UUID(chat),
        )
        await site.execute(
            "insert into messages (conversation_id, role, content, answer_json, created_at)"
            " values (:c, 'assistant', 'Old answer', cast(:j as jsonb), now() + interval '1 second')",
            c=uuid.UUID(chat),
            j=json.dumps({"reply_to": str(question), "sources": ["x.pdf"], "policy_ids": []}),
        )
        items = (await a.request("GET", f"{API}/conversations/{chat}/messages")).json()["items"]
        assert [(m["role"], m["content"], m["answer"]) for m in items] == [
            ("user", "Old question", None),
            ("assistant", "Old answer", None),
        ]
        assert items[1]["reply_to"] == str(question)
        assert "sources" not in items[1]
        assert user_id


@pytest.mark.integration
async def test_deleting_a_policy_removes_its_conversations_and_deleting_the_session_removes_all(
    open_site: OpenSite,
) -> None:
    async with open_site() as site:
        a = site.visitor()
        await a.start()
        mine = await ready_policy(a, synthetic_policy(target_pages=2))
        about = await conversation(a, mine["policy_id"])
        across = await conversation(a)
        await ask(a, about, "Is cataract surgery covered?")
        deleted = await a.request("DELETE", f"{API}/policies/{mine['policy_id']}")
        assert deleted.status_code == 204
        assert [c["id"] for c in (await a.request("GET", f"{API}/conversations")).json()["items"]] == [across]
        assert (await a.request("GET", f"{API}/conversations/{about}/messages")).status_code == 404
        by_policy = await a.request("GET", f"{API}/conversations", params={"policy_id": mine["policy_id"]})
        assert by_policy.status_code == 404

        token = a.token
        assert (await a.request("DELETE", f"{API}/session")).status_code == 204
        a.token = token
        assert (await a.request("GET", f"{API}/conversations")).status_code == 401
