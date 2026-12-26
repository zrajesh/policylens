"""Job queues: Inngest (send events, read run state from its REST API) and an in-process simulator.

A run is only ever reported to the user its event was sent for: run_state checks the event's
data.user_id and answers NotFound, the same as for an unknown event, to anyone else.
"""

import asyncio
import logging
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import httpx
import inngest
from pydantic import BaseModel

from policylens.domain.errors import NotFound, ServiceError, UpstreamUnavailable
from policylens.domain.models import RunState

log = logging.getLogger("policylens.jobs")

RUN_NOT_FOUND = "We couldn't find that run."
# Inngest stores an event a little after accepting it, so a lookup right after sending can miss it.
_EVENT_LOOKUPS = 4
_EVENT_LOOKUP_DELAY_S = 0.15


def _owned_by(data: Mapping[str, Any] | None, user_id: uuid.UUID) -> bool:
    return isinstance(data, Mapping) and str(data.get("user_id") or "") == str(user_id)


class InngestJobQueue:
    def __init__(
        self,
        client: inngest.Inngest,
        api_base: str,
        timeout_s: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
        lookup_delay_s: float = _EVENT_LOOKUP_DELAY_S,
    ) -> None:
        self._client = client
        self._api_base = api_base
        self._timeout_s = timeout_s
        self._transport = transport
        self._lookup_delay_s = lookup_delay_s

    async def send(self, name: str, data: dict[str, Any]) -> str:
        try:
            ids = await self._client.send(inngest.Event(name=name, data=data))
        except Exception as exc:  # the SDK raises several types; any failure means the queue is unreachable
            log.warning("job queue send failed", extra={"event_name": name, "error_type": type(exc).__name__})
            raise UpstreamUnavailable("Could not reach the job queue") from None
        return ids[0]

    async def _event_data(self, http: httpx.AsyncClient, event_id: str) -> Mapping[str, Any] | None:
        for attempt in range(_EVENT_LOOKUPS):
            res = await http.get(f"{self._api_base}/events/{event_id}")
            if res.status_code != 404:
                res.raise_for_status()
                event = (res.json() or {}).get("data") or {}
                data = event.get("data") if isinstance(event, dict) else None
                return data if isinstance(data, Mapping) else None
            if attempt + 1 < _EVENT_LOOKUPS:
                await asyncio.sleep(self._lookup_delay_s)
        return None

    async def run_state(self, event_id: str, *, user_id: uuid.UUID) -> RunState:
        try:
            async with httpx.AsyncClient(timeout=self._timeout_s, transport=self._transport) as http:
                data = await self._event_data(http, event_id)
                if not _owned_by(data, user_id):
                    raise NotFound(RUN_NOT_FOUND)
                res = await http.get(f"{self._api_base}/events/{event_id}/runs")
                res.raise_for_status()
            body = res.json()
        except (httpx.HTTPError, ValueError, AttributeError) as exc:
            log.warning("job queue status failed", extra={"event_id": event_id, "error_type": type(exc).__name__})
            raise UpstreamUnavailable("Could not reach the job queue") from None
        runs = (body.get("data") or []) if isinstance(body, dict) else []
        if not runs:
            return RunState(status="Pending")
        latest = runs[0]
        return RunState(status=latest.get("status", "Unknown"), output=latest.get("output"))


Job = Callable[[Mapping[str, Any]], Awaitable[BaseModel]]


class SimulatedJobQueue:
    """Runs each job in-process as soon as it is sent (development and test only, JOBS_PROVIDER=simulator),
    so an upload is indexed by the time its request returns. Run states live in memory."""

    provider = "simulator"

    def __init__(self, jobs: Mapping[str, Job], keep: int = 10_000) -> None:
        self._jobs = jobs
        self._keep = keep
        self._runs: OrderedDict[str, tuple[str, RunState]] = OrderedDict()
        self._sent: OrderedDict[str, tuple[str, dict[str, Any]]] = OrderedDict()

    def history(self) -> list[tuple[str, dict[str, Any], RunState]]:
        """(event name, event data, run state) of every job still kept, oldest first: what Inngest
        would hold. Tests check it carries only ids, counts and statuses."""
        return [(name, data, self._runs[event_id][1]) for event_id, (name, data) in self._sent.items()]

    async def send(self, name: str, data: dict[str, Any]) -> str:
        event_id = uuid.uuid4().hex.upper()
        job = self._jobs.get(name)
        if job is None:
            state = RunState(status="Completed", output=None)
        else:
            try:
                state = RunState(status="Completed", output=(await job(data)).model_dump(mode="json"))
            except ServiceError as exc:
                state = RunState(status="Failed", output={"message": exc.message})
            except Exception as exc:  # a job failure is the run's result, not the sender's error
                log.warning("simulated job failed", extra={"event_name": name, "error_type": type(exc).__name__})
                state = RunState(status="Failed", output={"message": "The job failed."})
        self._runs[event_id] = (str(data.get("user_id") or ""), state)
        self._sent[event_id] = (name, dict(data))
        while len(self._runs) > self._keep:
            self._runs.popitem(last=False)
            self._sent.popitem(last=False)
        return event_id

    async def run_state(self, event_id: str, *, user_id: uuid.UUID) -> RunState:
        owner, state = self._runs.get(event_id, ("", RunState(status="Pending")))
        if not owner or owner != str(user_id):
            raise NotFound(RUN_NOT_FOUND)
        return state
