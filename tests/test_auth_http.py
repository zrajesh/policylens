"""The CSRF header rule, the client address, the session cookie and the new settings, without a database."""

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient

from policylens.api.auth import clear_session_cookie, client_ip, set_session_cookie
from policylens.core.errors import install_error_handlers
from policylens.core.middleware import RequestIdMiddleware, RequireRequestedWith
from policylens.core.settings import ConfigError, Settings


def app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequireRequestedWith)
    app.add_middleware(RequestIdMiddleware)
    install_error_handlers(app)

    for path in ("/api/v1/thing", "/api/inngest", "/api/v1x/thing"):
        for method in ("GET", "POST", "PUT", "PATCH", "DELETE"):
            app.add_api_route(path, lambda: {"ok": True}, methods=[method])
    return app


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_unsafe_api_requests_need_the_header(method: str) -> None:
    client = TestClient(app())
    refused = client.request(method, "/api/v1/thing")
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "forbidden"
    assert client.request(method, "/api/v1/thing", headers={"X-Requested-With": "policylens"}).status_code == 200
    assert client.request(method, "/api/v1/thing", headers={"X-Requested-With": "PolicyLens "}).status_code == 200
    assert client.request(method, "/api/v1/thing", headers={"X-Requested-With": "XMLHttpRequest"}).status_code == 403


def test_safe_requests_and_other_paths_are_not_affected() -> None:
    client = TestClient(app())
    assert client.get("/api/v1/thing").status_code == 200
    # Inngest calls its own endpoint without our header; that path is outside /api/v1.
    assert client.post("/api/inngest").status_code == 200
    assert client.put("/api/v1x/thing").status_code == 200


def request_with(headers: dict[str, str], host: str | None = "10.1.1.1") -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": (host, 1234) if host else None,
    }
    return Request(scope)


def test_client_ip_uses_forwarded_for_only_behind_a_trusted_proxy() -> None:
    forwarded = {"X-Forwarded-For": "203.0.113.5, 198.51.100.7"}
    assert client_ip(request_with(forwarded), trust_proxy=False) == "10.1.1.1"
    # The last entry is the one our proxy added; earlier ones are whatever the client sent.
    assert client_ip(request_with(forwarded), trust_proxy=True) == "198.51.100.7"
    assert client_ip(request_with({}), trust_proxy=True) == "10.1.1.1"
    assert client_ip(request_with({"X-Forwarded-For": " , "}), trust_proxy=True) is None
    assert client_ip(request_with({}, host=None), trust_proxy=False) is None


def test_the_session_cookie_is_httponly_secure_lax_and_scoped_to_the_api() -> None:
    response = Response()
    set_session_cookie(response, "t" * 43)
    header = response.headers["set-cookie"]
    assert header.startswith("pl_session=" + "t" * 43 + ";")
    for part in ("HttpOnly", "Secure", "SameSite=lax", "Path=/api", "Max-Age=604800"):
        assert part in header
    cleared = Response()
    clear_session_cookie(cleared)
    assert "Max-Age=0" in cleared.headers["set-cookie"] and "Path=/api" in cleared.headers["set-cookie"]


def test_rate_limit_settings_have_the_documented_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "RATE_WINDOW_S",
        "RATE_UPLOADS_PER_SESSION",
        "RATE_UPLOADS_PER_IP",
        "RATE_QUESTIONS_PER_SESSION",
        "RATE_QUESTIONS_PER_IP",
        "RATE_SESSIONS_PER_IP",
        "SESSION_POLICY_LIMIT",
        "TRUST_PROXY",
        "JOBS_PROVIDER",
    ):
        monkeypatch.delenv(name, raising=False)
    s = Settings()
    limits = s.rate_limits
    assert (limits.window_s, limits.uploads_per_session, limits.uploads_per_ip) == (3600, 10, 30)
    assert (limits.questions_per_session, limits.questions_per_ip, limits.sessions_per_ip) == (60, 200, 20)
    assert (s.session_policy_limit, s.trust_proxy, s.jobs_provider, s.redis_timeout_s) == (3, False, "inngest", 0.5)


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"JOBS_PROVIDER": "celery"}, "JOBS_PROVIDER"),
        ({"JOBS_PROVIDER": "simulator", "APP_ENV": "production"}, "only for development and test"),
        ({"RATE_UPLOADS_PER_IP": "0"}, "RATE_"),
        ({"SESSION_POLICY_LIMIT": "0"}, "SESSION_POLICY_LIMIT"),
    ],
)
def test_unsafe_session_settings_fail_at_startup(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], message: str
) -> None:
    monkeypatch.setenv("INNGEST_DEV", "1")
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ConfigError, match=message):
        Settings().validate()
