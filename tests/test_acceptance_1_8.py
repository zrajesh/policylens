"""Acceptance tests for feature 1.8: the policies API.

1. User B gets 404 for user A's policy on every endpoint.
2. List uses cursor pagination and is stable under inserts.
3. Every mutation writes an audit log entry with the request ID.

In the MVP a "user" is an anonymous session (feature 1.0). These tests drive the real app over HTTP with
real Postgres, Qdrant and Redis (tests/visitors.py).
"""

import uuid
from typing import Any

import httpx
import pytest

from tests.visitors import API, OpenSite, Site, Visitor

pytestmark = pytest.mark.integration

POLICIES = f"{API}/policies"


async def create(visitor: Visitor, name: str = "Family floater") -> dict[str, Any]:
    r = await visitor.request("POST", POLICIES, json={"name": name})
    assert r.status_code == 201, r.text
    body: dict[str, Any] = r.json()
    return body


async def list_all(visitor: Visitor, limit: int) -> list[str]:
    seen: list[str] = []
    cursor: str | None = None
    for _ in range(50):
        params: dict[str, str | int] = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        r = await visitor.request("GET", POLICIES, params=params)
        assert r.status_code == 200, r.text
        page = r.json()
        assert len(page["items"]) <= limit
        seen.extend(item["id"] for item in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            return seen
    raise AssertionError("pagination never ended")


async def audit_rows(site: Site, resource_id: str) -> list[dict[str, Any]]:
    async with site.db.connect() as conn:
        from sqlalchemy import text

        rows = await conn.execute(
            text(
                "select actor_id, action, resource_type, resource_id, request_id from audit_log "
                "where resource_id = :r order by id"
            ),
            {"r": resource_id},
        )
        return [dict(row._mapping) for row in rows]


# The contract.


async def test_create_get_rename_list_and_delete(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        made = await create(visitor, "  Star Health   Comprehensive ")
        assert made["name"] == "Star Health Comprehensive"
        assert {"id", "name", "status", "created_at", "updated_at"} <= set(made)

        got = await visitor.request("GET", f"{POLICIES}/{made['id']}")
        assert got.status_code == 200
        assert got.json()["id"] == made["id"]

        renamed = await visitor.request("PATCH", f"{POLICIES}/{made['id']}", json={"name": "Parents' policy"})
        assert renamed.status_code == 200, renamed.text
        assert renamed.json()["name"] == "Parents' policy"

        listed = (await visitor.request("GET", POLICIES)).json()
        assert [item["id"] for item in listed["items"]] == [made["id"]]
        assert listed["items"][0]["name"] == "Parents' policy"
        assert listed["next_cursor"] is None

        gone = await visitor.request("DELETE", f"{POLICIES}/{made['id']}")
        assert gone.status_code == 204
        assert (await visitor.request("GET", f"{POLICIES}/{made['id']}")).status_code == 404
        assert (await visitor.request("GET", POLICIES)).json()["items"] == []


async def test_an_uploaded_policy_is_listed_with_its_file_name(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        r = await visitor.upload(name="Care Supreme wording.pdf")
        assert r.status_code == 202, r.text
        listed = (await visitor.request("GET", POLICIES)).json()["items"]
        assert [item["id"] for item in listed] == [r.json()["policy_id"]]
        assert listed[0]["name"] == "Care Supreme wording"


@pytest.mark.parametrize("name", ["", "   ", "x" * 121, None, 7])
async def test_a_bad_name_is_refused(open_site: OpenSite, name: object) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        r = await visitor.request("POST", POLICIES, json={"name": name})
        assert r.status_code == 422, r.text
        assert r.json()["error"]["code"] == "validation_error"
        made = await create(visitor)
        r = await visitor.request("PATCH", f"{POLICIES}/{made['id']}", json={"name": name})
        assert r.status_code == 422, r.text


async def test_creating_respects_the_session_cap(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        for i in range(3):
            await create(visitor, f"Policy {i}")
        r = await visitor.request("POST", POLICIES, json={"name": "One too many"})
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "policy_limit_reached"


async def test_deleting_a_policy_removes_its_files_vectors_and_rows_and_frees_its_slot(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        user = await site.user_id(visitor)
        r = await visitor.upload("Cataract surgery is covered up to 40000 rupees per eye.")
        assert r.status_code == 202, r.text
        ids = r.json()
        assert (await visitor.run(ids["event_id"])).json()["status"] == "Completed"
        assert await site.vector_count(user) > 0
        assert site.files()

        gone = await visitor.request("DELETE", f"{POLICIES}/{ids['policy_id']}")
        assert gone.status_code == 204
        assert await site.vector_count(user) == 0
        assert site.files() == []
        counts = await site.rows_owned_by(user)
        assert (counts["policies"], counts["documents"]) == (0, 0)
        assert (await visitor.answer())["num_contexts"] == 0
        assert (await visitor.request("GET", f"{API}/session")).json()["policy_count"] == 0
        # Deleting again is the same as an id that never existed.
        assert (await visitor.request("DELETE", f"{POLICIES}/{ids['policy_id']}")).status_code == 404


# 1. User B gets 404 for user A's policy on every endpoint.


async def test_session_b_gets_404_for_session_a_policy_on_every_endpoint(open_site: OpenSite) -> None:
    async with open_site() as site:
        a, b = site.visitor(), site.visitor()
        await a.start()
        await b.start()
        mine = await create(a, "A's policy")
        unknown = str(uuid.uuid4())
        calls: list[tuple[str, dict[str, Any]]] = [
            ("GET", {}),
            ("PATCH", {"json": {"name": "Taken over"}}),
            ("DELETE", {}),
        ]
        for method, kwargs in calls:
            theirs = await b.request(method, f"{POLICIES}/{mine['id']}", **kwargs)
            nobody = await b.request(method, f"{POLICIES}/{unknown}", **kwargs)
            assert theirs.status_code == 404, f"{method}: {theirs.status_code}"
            assert nobody.status_code == 404
            assert theirs.json()["error"] == nobody.json()["error"] | {
                "request_id": theirs.json()["error"]["request_id"]
            }
        # B's list never shows A's policy, and A's policy is untouched.
        assert (await b.request("GET", POLICIES)).json()["items"] == []
        still = await a.request("GET", f"{POLICIES}/{mine['id']}")
        assert still.status_code == 200
        assert still.json()["name"] == "A's policy"


async def test_a_malformed_id_is_also_a_plain_404(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        r = await visitor.request("GET", f"{POLICIES}/not-a-uuid")
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "not_found"


async def test_policies_need_a_session(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        for method, path in [("GET", POLICIES), ("POST", POLICIES), ("GET", f"{POLICIES}/{uuid.uuid4()}")]:
            r = await visitor.request(method, path, cookie=False, json={"name": "x"} if method == "POST" else None)
            assert r.status_code == 401, f"{method} {path}"


# 2. List uses cursor pagination and is stable under inserts.


async def test_pages_walk_every_policy_once_newest_first(open_site: OpenSite) -> None:
    async with open_site(SESSION_POLICY_LIMIT="20") as site:
        visitor = site.visitor()
        await visitor.start()
        made = [(await create(visitor, f"Policy {i}"))["id"] for i in range(7)]
        assert await list_all(visitor, limit=3) == list(reversed(made))


async def test_pagination_is_stable_under_inserts(open_site: OpenSite) -> None:
    async with open_site(SESSION_POLICY_LIMIT="20") as site:
        visitor = site.visitor()
        await visitor.start()
        made = [(await create(visitor, f"Policy {i}"))["id"] for i in range(5)]
        first = (await visitor.request("GET", POLICIES, params={"limit": 2})).json()
        assert [p["id"] for p in first["items"]] == [made[4], made[3]]
        # New policies arrive between page requests: later pages neither repeat nor skip anything.
        await create(visitor, "Arrived later 1")
        rest: list[str] = []
        cursor = first["next_cursor"]
        while cursor:
            page = (await visitor.request("GET", POLICIES, params={"limit": 2, "cursor": cursor})).json()
            rest.extend(p["id"] for p in page["items"])
            await create(visitor, "Arrived later")
            cursor = page["next_cursor"]
        assert rest == [made[2], made[1], made[0]]


async def test_policies_created_at_the_same_instant_are_neither_repeated_nor_skipped(open_site: OpenSite) -> None:
    async with open_site(SESSION_POLICY_LIMIT="20") as site:
        visitor = site.visitor()
        await visitor.start()
        user = await site.user_id(visitor)
        same = []
        for i in range(5):
            same.append(
                str(
                    await site.scalar(
                        "insert into policies (user_id, name, created_at) "
                        "values (:u, :n, timestamptz '2026-12-01 10:00:00+00') returning id",
                        u=user,
                        n=f"Tied {i}",
                    )
                )
            )
        seen = await list_all(visitor, limit=2)
        assert sorted(seen) == sorted(same)
        assert len(seen) == len(set(seen))


@pytest.mark.parametrize(
    "params",
    [{"limit": 0}, {"limit": 101}, {"limit": "many"}, {"cursor": "not-a-cursor"}, {"cursor": "A" * 600}],
)
async def test_bad_page_parameters_are_refused(open_site: OpenSite, params: dict[str, Any]) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        r = await visitor.request("GET", POLICIES, params=params)
        assert r.status_code == 422, r.text
        assert r.json()["error"]["code"] == "validation_error"


# 3. Every mutation writes an audit log entry with the request ID.


def rid(response: httpx.Response) -> str:
    value = response.headers["X-Request-ID"]
    assert value
    return value


async def test_every_mutation_is_audited_with_its_request_id(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        user = await site.user_id(visitor)
        created = await visitor.request(
            "POST", POLICIES, json={"name": "Audited"}, headers={"X-Request-ID": "req-create-1"}
        )
        policy_id = created.json()["id"]
        renamed = await visitor.request("PATCH", f"{POLICIES}/{policy_id}", json={"name": "Audited again"})
        deleted = await visitor.request("DELETE", f"{POLICIES}/{policy_id}")
        uploaded = await visitor.upload()
        # An upload is three requests (1.9): create the policy, declare the file, complete it.
        made_for_upload = visitor.responses[-3]
        upload_policy = uploaded.json()["policy_id"]

        assert await audit_rows(site, policy_id) == [
            {
                "actor_id": user,
                "action": "policy.create",
                "resource_type": "policy",
                "resource_id": policy_id,
                "request_id": "req-create-1",
            },
            {
                "actor_id": user,
                "action": "policy.rename",
                "resource_type": "policy",
                "resource_id": policy_id,
                "request_id": rid(renamed),
            },
            {
                "actor_id": user,
                "action": "policy.delete",
                "resource_type": "policy",
                "resource_id": policy_id,
                "request_id": rid(deleted),
            },
        ]
        assert await audit_rows(site, upload_policy) == [
            {
                "actor_id": user,
                "action": "policy.create",
                "resource_type": "policy",
                "resource_id": upload_policy,
                "request_id": rid(made_for_upload),
            },
        ]


async def test_audit_entries_hold_no_names(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        made = await create(visitor, "Secret Plan Name")
        await visitor.request("PATCH", f"{POLICIES}/{made['id']}", json={"name": "Another Secret"})
        rows = await audit_rows(site, made["id"])
        assert rows
        assert "Secret" not in repr(rows)


async def test_refused_and_failed_mutations_write_no_audit_entry(open_site: OpenSite) -> None:
    async with open_site() as site:
        a, b = site.visitor(), site.visitor()
        await a.start()
        await b.start()
        mine = await create(a)
        await b.request("PATCH", f"{POLICIES}/{mine['id']}", json={"name": "Taken over"})
        await b.request("DELETE", f"{POLICIES}/{mine['id']}")
        await a.request("PATCH", f"{POLICIES}/{mine['id']}", json={"name": ""})
        assert [row["action"] for row in await audit_rows(site, mine["id"])] == ["policy.create"]
