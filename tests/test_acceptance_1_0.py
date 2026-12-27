"""Acceptance tests for feature 1.0: anonymous sessions (no accounts in the MVP).

1. Opening the app with no cookie creates a session and the app works without any sign-in screen.
2. Session B gets 404 for session A's policy, document, conversation and chunks on every endpoint.
3. Requests without a valid session cookie to /api/v1 resources return 401; the token never appears in
   logs, URLs or client storage.
4. A sweep deletes files, vectors, rows and caches of sessions older than 7 days, and "Delete my data"
   removes everything for the session immediately.
5. Uploads and questions are rate limited per session and per IP (429 with Retry-After), and a session
   is capped at 3 policies.
6. The UI says plainly: no account needed, files are deleted after 7 days, data is private to this browser.

The browser half (no sign-in screen, httpOnly cookie, client storage, the notice) is in
frontend/e2e/session.spec.ts. These tests drive the real app over HTTP with real Postgres, Qdrant and
Redis (tests/visitors.py).
"""

import asyncio
import hashlib
import json
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.routing import APIRoute, iter_route_contexts

from tests.visitors import API, OpenSite, Site, Visitor, session_cookie, token_hash

pytestmark = pytest.mark.integration

WEEK_S = 7 * 24 * 3600
# Routes anyone may call without a session: the health check and starting a session.
PUBLIC = {("GET", f"{API}/health"), ("POST", f"{API}/session")}


def api_routes(site: Site) -> list[tuple[str, str]]:
    """Every (method, path) the app serves under /api/v1, including routes of included routers."""
    found: list[tuple[str, str]] = []
    for route in iter_route_contexts(site.app.routes):
        path = route.path or ""
        if isinstance(route.original_route, APIRoute) and path.startswith(API):
            found.extend((method, path) for method in sorted((route.methods or set()) - {"HEAD", "OPTIONS"}))
    assert len(found) >= 6
    return found


def fill(path: str, ids: dict[str, str]) -> str:
    def value(match: re.Match[str]) -> str:
        name = match.group(1)
        assert name in ids, f"{path}: add an id for {{{name}}} to the cross-session tests"
        return ids[name]

    return re.sub(r"\{(\w+)(?::\w+)?\}", value, path)


def body_for(method: str, path: str) -> dict[str, Any]:
    if path.endswith("/documents"):
        # A direct-upload declaration (1.9) of a file nobody has added yet.
        digest = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
        return {"json": {"filename": "p.pdf", "size_bytes": 1000, "sha256": digest, "content_type": "application/pdf"}}
    if path.endswith("/messages"):
        return {"json": {"question": "Is it covered?"}}
    if method == "PATCH" and "/policies/" in path:
        return {"json": {"name": "Renamed policy"}}
    if method in {"POST", "PUT", "PATCH"}:
        return {"json": {"question": "Is it covered?", "top_k": 1}}
    return {}


CATARACT = "Cataract surgery is covered up to 40000 rupees per eye."


async def uploaded(visitor: Visitor, text: str = CATARACT) -> dict[str, str]:
    r = await visitor.upload(text)
    assert r.status_code == 202, r.text
    body: dict[str, str] = r.json()
    assert set(body) == {"event_id", "policy_id", "document_id"}
    return body


# 1. A session on first visit, and the app works with nothing else.


async def test_first_visit_creates_a_session_with_a_secure_cookie(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        r = await visitor.request("POST", f"{API}/session", cookie=False)
        assert r.status_code == 201, r.text
        cookie = session_cookie(r)
        assert cookie is not None
        token, header = cookie
        attributes = {part.strip().split("=")[0].lower(): part.strip() for part in header.split(";")[1:]}
        assert {"httponly", "secure", "samesite", "path", "max-age"} <= set(attributes)
        assert attributes["samesite"].lower() == "samesite=lax"
        assert attributes["path"] == "Path=/api"
        assert attributes["max-age"] == f"Max-Age={WEEK_S}"
        # 256 random bits, URL-safe base64.
        assert re.fullmatch(r"[A-Za-z0-9_-]{43,}", token)

        body = r.json()
        assert set(body) == {"expires_at", "retention_days", "policy_count", "policy_limit"}
        assert (body["retention_days"], body["policy_count"], body["policy_limit"]) == (7, 0, 3)
        expires = datetime.fromisoformat(body["expires_at"])
        assert abs(expires - (datetime.now(UTC) + timedelta(days=7))) < timedelta(minutes=1)

        row = await site.session_row(token)
        assert row is not None, "the session is looked up by the sha256 of the token"
        assert token not in json.dumps({k: str(v) for k, v in row.items()})
        assert await site.scalar("select is_anonymous from users where id = :u", u=row["user_id"]) is True


async def test_a_returning_visitor_keeps_the_same_session(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        first = await visitor.start()
        token = visitor.token
        again = await visitor.request("POST", f"{API}/session")
        assert again.status_code == 200
        assert session_cookie(again) is None
        assert visitor.token == token
        current = await visitor.request("GET", f"{API}/session")
        assert current.status_code == 200
        assert current.json() == first.json()


async def test_the_app_works_with_only_the_session_cookie(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        ids = await uploaded(visitor)
        run = await visitor.run(ids["event_id"])
        assert run.status_code == 200
        assert run.json()["status"] == "Completed"
        output = await visitor.answer()
        assert output["num_contexts"] > 0
        assert output["sources"] == ["policy.pdf"]
        info = (await visitor.request("GET", f"{API}/session")).json()
        assert info["policy_count"] == 1


# 2. Nothing of session A is reachable from session B.


async def test_session_b_gets_404_for_session_a_resources_on_every_endpoint(open_site: OpenSite) -> None:
    async with open_site() as site:
        a, b = site.visitor(), site.visitor()
        await a.start()
        await b.start()
        ids = await uploaded(a)
        user_a = await site.user_id(a)
        ids["conversation_id"] = str(
            await site.scalar(
                "insert into conversations (user_id, policy_id) values (:u, :p) returning id",
                u=user_a,
                p=uuid.UUID(ids["policy_id"]),
            )
        )
        unknown = {name: (str(uuid.uuid4()) if name != "event_id" else "01JUNKNOWNEVENT000000000000") for name in ids}

        checked = 0
        for method, path in api_routes(site):
            if "{" not in path:
                continue
            checked += 1
            theirs = await b.request(method, fill(path, ids), **body_for(method, path))
            nobody = await b.request(method, fill(path, unknown), **body_for(method, path))
            assert theirs.status_code == 404, f"{method} {path}: {theirs.status_code}"
            assert theirs.json()["error"]["code"] == "not_found"
            # Indistinguishable from an id that does not exist: no existence leak.
            assert theirs.json()["error"]["message"] == nobody.json()["error"]["message"]
            assert nobody.status_code == 404
            mine = await a.request(method, fill(path, ids), **body_for(method, path))
            assert mine.status_code < 400, f"{method} {path} refused the owner: {mine.status_code}"
        assert checked >= 1


async def test_session_b_never_retrieves_session_a_chunks(open_site: OpenSite) -> None:
    async with open_site() as site:
        a, b = site.visitor(), site.visitor()
        await a.start()
        await b.start()
        await uploaded(a, "Cataract surgery is covered up to 40000 rupees per eye.")
        theirs = await b.answer("Is cataract surgery covered?")
        assert theirs["num_contexts"] == 0
        assert theirs["sources"] == []
        assert "40000" not in theirs["answer"]

        # B's file with the same name must not overwrite A's chunks either.
        before = await site.vector_count(await site.user_id(a))
        await uploaded(b, "Dental treatment is not covered.")
        assert await site.vector_count(await site.user_id(a)) == before > 0
        mine = await a.answer("Is cataract surgery covered?")
        assert mine["num_contexts"] > 0
        assert "40000" in mine["answer"]


# 3. No valid session, no access; the token stays out of logs and URLs.


async def test_every_api_route_except_health_and_start_requires_a_session(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        expired = site.visitor()
        await expired.start()
        assert expired.token
        await site.execute(
            "update anon_sessions set created_at = now() - interval '8 days', expires_at = now() - interval '1 day' "
            "where token_hash = :h",
            h=token_hash(expired.token),
        )
        ids = {"event_id": "01JUNKNOWNEVENT000000000000"}
        for name in ("policy_id", "document_id", "conversation_id"):
            ids[name] = str(uuid.uuid4())
        for method, path in api_routes(site):
            url = fill(path, ids)
            if (method, path) in PUBLIC:
                r = await visitor.request(method, url, cookie=False)
                assert r.status_code not in {401, 403}, f"{method} {path} must stay public"
                continue
            for who, cookie in (("no cookie", None), ("unknown token", "x" * 43), ("expired", expired.token)):
                visitor.token = cookie
                r = await visitor.request(method, url, **body_for(method, path))
                assert r.status_code == 401, f"{method} {path} with {who}: {r.status_code}"
                assert r.json()["error"]["code"] == "unauthenticated"
            visitor.token = None


async def test_unsafe_requests_need_the_requested_with_header(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        r = await visitor.request("POST", f"{API}/query", csrf=False, json={"question": "Covered?", "top_k": 1})
        assert r.status_code == 403
        r = await visitor.request("DELETE", f"{API}/session", csrf=False)
        assert r.status_code == 403
        assert (await visitor.request("GET", f"{API}/session")).status_code == 200


async def test_the_token_never_appears_in_logs_or_urls(open_site: OpenSite) -> None:
    records: list[logging.LogRecord] = []

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    async with open_site() as site:
        from policylens.core.logging import JsonFormatter

        handler = Collect(level=logging.DEBUG)
        root = logging.getLogger()
        previous = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        try:
            visitor = site.visitor()
            await visitor.start()
            token = visitor.token
            assert token
            await visitor.request("GET", f"{API}/session")
            await uploaded(visitor)
            await visitor.answer()
            await visitor.upload(name="x.txt", content=b"no")
            await visitor.request("GET", f"{API}/runs/bad!")
            assert (await visitor.request("DELETE", f"{API}/session")).status_code == 204
            visitor.token = token
            assert (await visitor.request("GET", f"{API}/session")).status_code == 401
        finally:
            root.removeHandler(handler)
            root.setLevel(previous)

        assert records
        formatter = JsonFormatter()
        for record in records:
            assert token not in formatter.format(record)
            assert token not in repr(record.__dict__)
        # What an access log would print for each request: method, URL and status.
        for response in visitor.responses:
            request = response.request
            target = request.url.raw_path.decode()
            access_line = f'{visitor.ip} - "{request.method} {target} HTTP/1.1" {response.status_code}'
            assert token not in access_line
            assert token not in str(request.url)
            assert token not in response.headers.get("location", "")
            assert token not in response.text


# 4. Old sessions are swept; "Delete my data" removes everything at once.


async def _used(site: Site) -> tuple[Visitor, uuid.UUID, str]:
    visitor = site.visitor()
    await visitor.start()
    await uploaded(visitor)
    await visitor.answer()
    user_id = await site.user_id(visitor)
    assert visitor.token
    row = await site.session_row(visitor.token)
    assert row is not None
    return visitor, user_id, str(row["id"])


async def _age(site: Site, user_id: uuid.UUID, days: int) -> None:
    await site.execute(
        "update users set created_at = now() - make_interval(days => :d) where id = :u", d=days, u=user_id
    )
    await site.execute(
        "update anon_sessions set created_at = now() - make_interval(days => :d), "
        "expires_at = now() - make_interval(days => :d) + interval '7 days' where user_id = :u",
        d=days,
        u=user_id,
    )


async def _assert_gone(site: Site, visitor: Visitor, user_id: uuid.UUID, session_id: str, keys: list[str]) -> None:
    assert await site.rows_owned_by(user_id) == {
        "policies": 0,
        "documents": 0,
        "conversations": 0,
        "users": 0,
        "anon_sessions": 0,
    }
    assert not set(keys) & set(site.files()), "stored files remain"
    assert await site.vector_count(user_id) == 0, "vectors remain"
    assert await site.redis_keys_mentioning(session_id) == [], "cache keys remain"
    assert (await visitor.request("GET", f"{API}/session")).status_code == 401


async def test_sweep_deletes_everything_of_sessions_older_than_7_days(open_site: OpenSite) -> None:
    async with open_site() as site:
        old, old_user, old_session = await _used(site)
        young, young_user, young_session = await _used(site)
        await _age(site, old_user, 8)
        await _age(site, young_user, 6)
        old_keys, young_keys = await site.storage_keys(old_user), await site.storage_keys(young_user)
        assert old_keys and set(old_keys) <= set(site.files())
        assert await site.vector_count(old_user) > 0
        assert await site.redis_keys_mentioning(old_session), "rate-limit keys exist before the sweep"

        sessions = getattr(site.app.state, "sessions", None)
        assert sessions is not None, "the app exposes its session service (used by the sweep job)"
        await sessions.sweep(datetime.now(UTC))

        await _assert_gone(site, old, old_user, old_session, old_keys)
        # A 6-day-old session is untouched (its question started a conversation).
        assert await site.rows_owned_by(young_user) == {
            "policies": 1,
            "documents": 1,
            "conversations": 1,
            "users": 1,
            "anon_sessions": 1,
        }
        assert set(young_keys) <= set(site.files())
        assert await site.vector_count(young_user) > 0
        assert await site.redis_keys_mentioning(young_session)
        assert (await young.request("GET", f"{API}/session")).status_code == 200


async def test_delete_my_data_removes_everything_immediately(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor, user_id, session_id = await _used(site)
        other, other_user, _ = await _used(site)
        keys = await site.storage_keys(user_id)
        token = visitor.token

        r = await visitor.request("DELETE", f"{API}/session")
        assert r.status_code == 204
        cleared = session_cookie(r)
        assert cleared is not None and "max-age=0" in cleared[1].lower()
        visitor.token = token
        await _assert_gone(site, visitor, user_id, session_id, keys)
        # Someone else's data is not touched.
        assert (await site.rows_owned_by(other_user))["documents"] == 1
        assert await site.vector_count(other_user) > 0

        # The same browser starts fresh.
        visitor.token = None
        fresh = await visitor.start()
        assert fresh.json()["policy_count"] == 0
        assert visitor.token != token
        assert (await other.request("GET", f"{API}/session")).status_code == 200


# 5. Limits per session and per IP, and at most 3 policies per session.


def _retry_after(r: Any) -> int:
    assert r.status_code == 429, r.text
    assert r.json()["error"]["code"] == "rate_limited"
    seconds = int(r.headers["Retry-After"])
    assert 0 < seconds <= 3600
    return seconds


async def test_uploads_are_limited_per_session(open_site: OpenSite) -> None:
    async with open_site(RATE_UPLOADS_PER_SESSION="2") as site:
        visitor = site.visitor()
        await visitor.start()
        await uploaded(visitor)
        await uploaded(visitor)
        _retry_after(await visitor.upload())


async def test_uploads_are_limited_per_ip(open_site: OpenSite) -> None:
    async with open_site(RATE_UPLOADS_PER_IP="2") as site:
        a = site.visitor()
        b = site.visitor(ip=a.ip)
        elsewhere = site.visitor()
        for v in (a, b, elsewhere):
            await v.start()
        await uploaded(a)
        await uploaded(b)
        _retry_after(await a.upload())
        await uploaded(elsewhere)


async def test_questions_are_limited_per_session(open_site: OpenSite) -> None:
    async with open_site(RATE_QUESTIONS_PER_SESSION="3") as site:
        visitor = site.visitor()
        await visitor.start()
        for _ in range(3):
            assert (await visitor.ask()).status_code == 202
        _retry_after(await visitor.ask())


async def test_questions_are_limited_per_ip(open_site: OpenSite) -> None:
    async with open_site(RATE_QUESTIONS_PER_IP="2") as site:
        a = site.visitor()
        b = site.visitor(ip=a.ip)
        await a.start()
        await b.start()
        assert (await a.ask()).status_code == 202
        assert (await b.ask()).status_code == 202
        _retry_after(await b.ask())


async def test_session_creation_is_limited_per_ip(open_site: OpenSite) -> None:
    async with open_site(RATE_SESSIONS_PER_IP="2") as site:
        ip = site.visitor().ip
        for _ in range(2):
            await site.visitor(ip=ip).start()
        _retry_after(await site.visitor(ip=ip).request("POST", f"{API}/session"))


async def test_a_session_is_capped_at_3_policies(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        for _ in range(3):
            await uploaded(visitor)
        files = site.files()
        r = await visitor.upload()
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "policy_limit_reached"
        assert "3" in r.json()["error"]["message"]
        assert site.files() == files, "the refused upload leaves no file behind"
        assert (await visitor.request("GET", f"{API}/session")).json()["policy_count"] == 3


async def test_the_policy_cap_holds_under_concurrent_uploads(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        results = await asyncio.gather(*(visitor.upload(f"Clause number {i}.") for i in range(6)))
        statuses = sorted(r.status_code for r in results)
        assert statuses == [202, 202, 202, 409, 409, 409]
        assert await site.scalar("select count(*) from policies where user_id = :u", u=await site.user_id(visitor)) == 3
