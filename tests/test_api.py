"""HTTP layer: error envelope codes and service error mapping, called with a live session."""

import uuid

import pytest

from tests.visitors import API, OpenSite

pytestmark = pytest.mark.integration


async def test_method_not_allowed_has_specific_code(open_site: OpenSite) -> None:
    async with open_site() as site:
        r = await site.visitor().request("DELETE", f"{API}/health")
        assert r.status_code == 405
        assert r.json()["error"]["code"] == "method_not_allowed"


async def test_malformed_json_points_at_body(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        r = await visitor.request(
            "POST", f"{API}/query", content=b"{not json", headers={"Content-Type": "application/json"}
        )
        assert r.status_code == 422
        assert r.json()["error"]["details"][0]["field"] == "body"


async def test_field_errors_name_the_field(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        r = await visitor.request("POST", f"{API}/query", json={"question": "ok", "top_k": 99})
        assert r.status_code == 422
        assert [d["field"] for d in r.json()["error"]["details"]] == ["top_k"]


async def test_bad_event_id_is_bad_request(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        r = await visitor.request("GET", f"{API}/runs/bad!")
        assert r.status_code == 400
        assert r.json()["error"]["code"] == "bad_request"


async def test_non_pdf_upload_is_rejected(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        r = await visitor.upload(name="a.txt", content=b"hello")
        assert r.status_code == 422
        assert r.json()["error"] == {
            "code": "not_a_pdf",
            "message": "Only PDF files can be added. Choose the policy document as a PDF.",
            "request_id": r.headers["X-Request-ID"],
        }


async def test_an_unauthenticated_upload_is_refused_before_the_body_is_read(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        r = await visitor.request(
            "POST",
            f"{API}/policies/{uuid.uuid4()}/documents",
            content=b"{not json",
            headers={"Content-Type": "application/json"},
        )
        assert r.status_code == 401
        # Malformed JSON from a caller without a session is a 401 too, never a validation error.
        r = await visitor.request(
            "POST", f"{API}/query", content=b"{not json", headers={"Content-Type": "application/json"}
        )
        assert r.status_code == 401


async def test_the_csrf_refusal_uses_the_envelope_and_a_request_id(open_site: OpenSite) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        for wrong in (None, "XMLHttpRequest", "policylens-evil"):
            headers = {"X-Requested-With": wrong} if wrong else {}
            r = await visitor.request(
                "POST", f"{API}/query", csrf=False, headers=headers, json={"question": "ok", "top_k": 1}
            )
            assert r.status_code == 403
            assert r.json()["error"]["code"] == "forbidden"
            assert r.json()["error"]["request_id"] == r.headers["X-Request-ID"]
        # Safe methods need no header.
        assert (await visitor.request("GET", f"{API}/session", csrf=False)).status_code == 200


async def test_rate_limited_responses_carry_retry_after(open_site: OpenSite) -> None:
    async with open_site(RATE_QUESTIONS_PER_SESSION="1") as site:
        visitor = site.visitor()
        await visitor.start()
        assert (await visitor.ask()).status_code == 202
        r = await visitor.ask()
        assert r.status_code == 429
        assert r.json()["error"]["code"] == "rate_limited"
        assert "Try again in" in r.json()["error"]["message"]
        assert 0 < int(r.headers["Retry-After"]) <= 3600


async def test_the_client_ip_comes_from_forwarded_for_only_behind_a_trusted_proxy(open_site: OpenSite) -> None:
    # Without TRUST_PROXY a client can't dodge per-IP limits by inventing X-Forwarded-For values.
    async with open_site(TRUST_PROXY="0", RATE_SESSIONS_PER_IP="2") as site:
        statuses = []
        for _ in range(3):
            r = await site.visitor().request("POST", f"{API}/session")
            statuses.append(r.status_code)
        assert 429 in statuses, statuses
