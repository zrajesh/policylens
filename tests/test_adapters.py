"""Inngest job-queue adapter against a fake HTTP transport and a fake SDK client."""

from typing import Any

import httpx
import inngest
import pytest

from policylens.adapters.jobs import InngestJobQueue
from policylens.domain.errors import UpstreamUnavailable
from policylens.domain.models import RunState


class FakeClient:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.events: list[inngest.Event] = []

    async def send(self, event: inngest.Event) -> list[str]:
        if self.fail:
            raise ConnectionError("down")
        self.events.append(event)
        return ["01JEVENT00000"]


def queue(handler: Any = None, fail: bool = False) -> InngestJobQueue:
    transport = httpx.MockTransport(handler) if handler else None
    return InngestJobQueue(FakeClient(fail), "http://inngest.test/v1", transport=transport)  # type: ignore[arg-type]


async def test_send_returns_event_id() -> None:
    assert await queue().send("rag/x", {"a": 1}) == "01JEVENT00000"


async def test_send_failure_is_upstream_unavailable() -> None:
    with pytest.raises(UpstreamUnavailable):
        await queue(fail=True).send("rag/x", {})


async def test_run_state_reads_latest_run() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/events/01JEVENT00000/runs"
        return httpx.Response(200, json={"data": [{"status": "Completed", "output": {"ingested": 3}}]})

    assert await queue(handler).run_state("01JEVENT00000") == RunState(status="Completed", output={"ingested": 3})


@pytest.mark.parametrize("body", [{"data": []}, {"data": None}, {}, []])
async def test_run_state_without_runs_is_pending(body: object) -> None:
    state = await queue(lambda _: httpx.Response(200, json=body)).run_state("01JEVENT00000")
    assert state == RunState(status="Pending")


@pytest.mark.parametrize(
    "response",
    [httpx.Response(500), httpx.Response(200, content=b"not json")],
)
async def test_run_state_upstream_failures(response: httpx.Response) -> None:
    with pytest.raises(UpstreamUnavailable):
        await queue(lambda _: response).run_state("01JEVENT00000")


async def test_run_state_network_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout", request=request)

    with pytest.raises(UpstreamUnavailable):
        await queue(handler).run_state("01JEVENT00000")
