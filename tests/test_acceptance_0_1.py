"""Acceptance tests for feature 0.1: backend restructure."""

import json
import logging

import pytest
from fastapi.testclient import TestClient

from tests.visitors import OpenSite


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("INNGEST_DEV", "1")
    import main

    return TestClient(main.app, raise_server_exceptions=False)


def test_health_reports_service_and_dependencies(client: TestClient) -> None:
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] in {"ok", "degraded"}
    assert body["service"] == "policylens"
    assert isinstance(body["dependencies"], dict)


def test_every_response_has_request_id(client: TestClient) -> None:
    r = client.get("/api/v1/health")
    assert r.headers["X-Request-ID"]
    r2 = client.get("/api/v1/health", headers={"X-Request-ID": "abc-123"})
    assert r2.headers["X-Request-ID"] == "abc-123"
    assert client.get("/api/v1/nope").headers["X-Request-ID"]


def test_log_lines_carry_request_id(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    client.get("/api/v1/health", headers={"X-Request-ID": "req-log-1"})
    lines = [r for r in caplog.records if getattr(r, "request_id", None) == "req-log-1"]
    assert lines, "no log record carried the request id"
    # structured JSON formatting
    from policylens.core.logging import JsonFormatter

    out = json.loads(JsonFormatter().format(lines[0]))
    assert out["request_id"] == "req-log-1"


def test_unhandled_error_uses_envelope_without_stack_trace(client: TestClient) -> None:
    from main import app

    @app.get("/api/v1/_boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    r = client.get("/api/v1/_boom")
    assert r.status_code == 500
    body = r.json()
    assert set(body["error"]) >= {"code", "message", "request_id"}
    assert body["error"]["request_id"] == r.headers["X-Request-ID"]
    assert "secret internal detail" not in r.text
    assert "Traceback" not in r.text


@pytest.mark.integration
async def test_http_and_validation_errors_use_envelope(open_site: OpenSite) -> None:
    # Since 1.0 every resource needs a session, so the visitor starts one first.
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        r = await visitor.request("POST", "/api/v1/query", json={"question": ""})
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "validation_error"
        r = await visitor.request("GET", "/api/v1/runs/bad id!")
        assert r.json()["error"]["code"]


def test_layers_exist() -> None:
    import policylens.adapters  # noqa: F401,E401
    from policylens.core.settings import Settings

    assert Settings().service_name == "policylens"
