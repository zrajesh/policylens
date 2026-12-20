"""HTTP layer: error envelope codes and service error mapping."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client() -> TestClient:
    import main

    return TestClient(main.app, raise_server_exceptions=False)


def test_method_not_allowed_has_specific_code(client: TestClient) -> None:
    r = client.delete("/api/v1/health")
    assert r.status_code == 405
    assert r.json()["error"]["code"] == "method_not_allowed"


def test_malformed_json_points_at_body(client: TestClient) -> None:
    r = client.post("/api/v1/query", content=b"{not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 422
    assert r.json()["error"]["details"][0]["field"] == "body"


def test_field_errors_name_the_field(client: TestClient) -> None:
    r = client.post("/api/v1/query", json={"question": "ok", "top_k": 99})
    assert r.status_code == 422
    assert [d["field"] for d in r.json()["error"]["details"]] == ["top_k"]


def test_bad_event_id_is_bad_request(client: TestClient) -> None:
    r = client.get("/api/v1/runs/bad!")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "bad_request"


def test_non_pdf_upload_is_rejected(client: TestClient) -> None:
    r = client.post("/api/v1/upload", files={"file": ("a.txt", b"hello", "text/plain")})
    assert r.status_code == 400
    assert r.json()["error"] == {
        "code": "bad_request",
        "message": "Only PDF files are supported",
        "request_id": r.headers["X-Request-ID"],
    }
