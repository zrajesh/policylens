"""Run the real server (uvicorn CLI, default config) and check every line it writes."""

import json
import os
import socket
import subprocess
import sys
import time

import httpx


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_every_server_log_line_is_json_with_the_request_id() -> None:
    port = _free_port()
    env = {**os.environ, "INNGEST_DEV": "1", "HEALTH_TIMEOUT_S": "0.2", "PYTHONUNBUFFERED": "1"}
    proc = subprocess.Popen(  # noqa: S603 - fixed argv, test only
        [sys.executable, "-m", "uvicorn", "main:app", "--port", str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
        text=True,
    )
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                httpx.get(f"{base}/api/v1/health", timeout=1)
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        for rid in ("log-check-1", "log-check-2"):
            httpx.get(f"{base}/api/v1/health", headers={"X-Request-ID": rid}, timeout=5)
        httpx.get(f"{base}/api/v1/nope", headers={"X-Request-ID": "log-check-3"}, timeout=5)
    finally:
        proc.terminate()
        out, _ = proc.communicate(timeout=10)

    lines = [line for line in out.splitlines() if line.strip()]
    assert lines
    records = []
    for line in lines:
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            raise AssertionError(f"plain-text log line: {line!r}") from None
    for rid in ("log-check-1", "log-check-2", "log-check-3"):
        assert [r for r in records if r.get("request_id") == rid], rid
    request_lines = [r for r in records if r.get("path")]
    assert all(r["request_id"] for r in request_lines)
