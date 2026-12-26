"""Job-queue adapters: Inngest against a fake HTTP transport and SDK client, and the in-process simulator.

A run is reported only to the user its event was sent for; anyone else gets NotFound, the same as for
an event that does not exist.
"""

import uuid
from typing import Any

import httpx
import inngest
import pytest
from pydantic import BaseModel

from policylens.adapters.jobs import RUN_NOT_FOUND, InngestJobQueue, SimulatedJobQueue
from policylens.domain.errors import InvalidInput, NotFound, UpstreamUnavailable
from policylens.domain.models import RunState

OWNER = uuid.UUID("00000000-0000-4000-8000-00000000000a")
OTHER = uuid.UUID("00000000-0000-4000-8000-00000000000b")
EVENT = "01JEVENT00000"


class FakeClient:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.events: list[inngest.Event] = []

    async def send(self, event: inngest.Event) -> list[str]:
        if self.fail:
            raise ConnectionError("down")
        self.events.append(event)
        return [EVENT]


def queue(handler: Any = None, fail: bool = False) -> InngestJobQueue:
    transport = httpx.MockTransport(handler) if handler else None
    return InngestJobQueue(
        FakeClient(fail),  # type: ignore[arg-type]
        "http://inngest.test/v1",
        transport=transport,
        lookup_delay_s=0,
    )


def event_body(user_id: object = OWNER) -> dict[str, Any]:
    return {"data": {"id": EVENT, "name": "rag/x", "data": {"user_id": str(user_id), "question": "q"}}}


def inngest_api(runs: object, event: object = None, event_status: int = 200) -> Any:
    """A fake Inngest REST API: GET /events/{id} and GET /events/{id}/runs."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == f"/v1/events/{EVENT}":
            return httpx.Response(event_status, json=event_body() if event is None else event)
        assert request.url.path == f"/v1/events/{EVENT}/runs"
        return httpx.Response(200, json=runs)

    handler.calls = calls  # type: ignore[attr-defined]
    return handler


async def test_send_returns_event_id() -> None:
    assert await queue().send("rag/x", {"a": 1}) == EVENT


async def test_send_failure_is_upstream_unavailable() -> None:
    with pytest.raises(UpstreamUnavailable):
        await queue(fail=True).send("rag/x", {})


async def test_run_state_reads_latest_run_for_the_owner() -> None:
    api = inngest_api({"data": [{"status": "Completed", "output": {"ingested": 3}}]})
    state = await queue(api).run_state(EVENT, user_id=OWNER)
    assert state == RunState(status="Completed", output={"ingested": 3})
    assert api.calls == [f"/v1/events/{EVENT}", f"/v1/events/{EVENT}/runs"]


@pytest.mark.parametrize("body", [{"data": []}, {"data": None}, {}, []])
async def test_run_state_without_runs_is_pending(body: object) -> None:
    state = await queue(inngest_api(body)).run_state(EVENT, user_id=OWNER)
    assert state == RunState(status="Pending")


@pytest.mark.parametrize(
    "event",
    [
        event_body(OTHER),
        event_body(""),
        {"data": {"id": EVENT, "data": {}}},
        {"data": {"id": EVENT, "data": None}},
        {"data": {"id": EVENT, "data": ["user_id"]}},
        {"data": None},
        {},
    ],
    ids=["other-user", "empty-owner", "no-owner", "null-data", "list-data", "null-event", "empty-body"],
)
async def test_run_state_of_an_event_not_sent_for_the_caller_is_not_found(event: object) -> None:
    api = inngest_api({"data": [{"status": "Completed", "output": {"answer": "secret"}}]}, event=event)
    with pytest.raises(NotFound) as caught:
        await queue(api).run_state(EVENT, user_id=OWNER)
    assert caught.value.message == RUN_NOT_FOUND
    # The runs (and their output) are never even fetched.
    assert api.calls == [f"/v1/events/{EVENT}"]


async def test_unknown_event_is_not_found_after_a_few_lookups() -> None:
    api = inngest_api({"data": []}, event={"error": "Event not found"}, event_status=404)
    with pytest.raises(NotFound) as caught:
        await queue(api).run_state(EVENT, user_id=OWNER)
    assert caught.value.message == RUN_NOT_FOUND
    assert api.calls == [f"/v1/events/{EVENT}"] * 4


async def test_an_event_stored_a_moment_after_sending_is_still_found() -> None:
    answers = iter([httpx.Response(404, json={}), httpx.Response(200, json=event_body())])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/runs"):
            return httpx.Response(200, json={"data": [{"status": "Running"}]})
        return next(answers)

    assert (await queue(handler).run_state(EVENT, user_id=OWNER)).status == "Running"


@pytest.mark.parametrize(
    "response",
    [httpx.Response(500), httpx.Response(200, content=b"not json")],
)
async def test_run_state_upstream_failures(response: httpx.Response) -> None:
    with pytest.raises(UpstreamUnavailable):
        await queue(lambda _: response).run_state(EVENT, user_id=OWNER)


async def test_runs_endpoint_failure_is_upstream_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/runs"):
            return httpx.Response(503)
        return httpx.Response(200, json=event_body())

    with pytest.raises(UpstreamUnavailable):
        await queue(handler).run_state(EVENT, user_id=OWNER)


async def test_run_state_network_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout", request=request)

    with pytest.raises(UpstreamUnavailable):
        await queue(handler).run_state(EVENT, user_id=OWNER)


class Output(BaseModel):
    value: str


async def test_simulated_queue_runs_the_job_and_reports_it_to_the_owner_only() -> None:
    seen: list[dict[str, Any]] = []

    async def job(data: Any) -> Output:
        seen.append(dict(data))
        return Output(value="done")

    sim = SimulatedJobQueue({"rag/x": job})
    event_id = await sim.send("rag/x", {"user_id": str(OWNER), "n": 1})
    assert seen == [{"user_id": str(OWNER), "n": 1}]
    assert await sim.run_state(event_id, user_id=OWNER) == RunState(status="Completed", output={"value": "done"})
    for caller in (OTHER,):
        with pytest.raises(NotFound):
            await sim.run_state(event_id, user_id=caller)
    with pytest.raises(NotFound):
        await sim.run_state("01JUNKNOWN000", user_id=OWNER)


async def test_simulated_queue_never_reports_an_event_without_an_owner() -> None:
    sim = SimulatedJobQueue({})
    event_id = await sim.send("anything", {})
    with pytest.raises(NotFound):
        await sim.run_state(event_id, user_id=OWNER)


async def test_simulated_job_failures_become_failed_runs() -> None:
    async def refused(data: Any) -> Output:
        raise InvalidInput("The job has no valid user_id")

    async def crashed(data: Any) -> Output:
        raise RuntimeError("internal detail")

    sim = SimulatedJobQueue({"a": refused, "b": crashed})
    first = await sim.send("a", {"user_id": str(OWNER)})
    second = await sim.send("b", {"user_id": str(OWNER)})
    assert await sim.run_state(first, user_id=OWNER) == RunState(
        status="Failed", output={"message": "The job has no valid user_id"}
    )
    failed = await sim.run_state(second, user_id=OWNER)
    assert failed.status == "Failed" and "internal detail" not in str(failed.output)


async def test_simulated_queue_keeps_a_bounded_history() -> None:
    sim = SimulatedJobQueue({}, keep=2)
    ids = [await sim.send("x", {"user_id": str(OWNER)}) for _ in range(3)]
    with pytest.raises(NotFound):
        await sim.run_state(ids[0], user_id=OWNER)
    assert (await sim.run_state(ids[2], user_id=OWNER)).status == "Completed"
