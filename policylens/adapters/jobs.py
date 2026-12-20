"""Job queue backed by Inngest: send events and read run state from the Inngest REST API."""

import logging
from typing import Any

import httpx
import inngest

from policylens.domain.errors import UpstreamUnavailable
from policylens.domain.models import RunState

log = logging.getLogger("policylens.jobs")


class InngestJobQueue:
    def __init__(
        self,
        client: inngest.Inngest,
        api_base: str,
        timeout_s: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = client
        self._api_base = api_base
        self._timeout_s = timeout_s
        self._transport = transport

    async def send(self, name: str, data: dict[str, Any]) -> str:
        try:
            ids = await self._client.send(inngest.Event(name=name, data=data))
        except Exception as exc:  # the SDK raises several types; any failure means the queue is unreachable
            log.warning("job queue send failed", extra={"event_name": name, "error_type": type(exc).__name__})
            raise UpstreamUnavailable("Could not reach the job queue") from None
        return ids[0]

    async def run_state(self, event_id: str) -> RunState:
        try:
            async with httpx.AsyncClient(timeout=self._timeout_s, transport=self._transport) as http:
                res = await http.get(f"{self._api_base}/events/{event_id}/runs")
                res.raise_for_status()
            body = res.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("job queue status failed", extra={"event_id": event_id, "error_type": type(exc).__name__})
            raise UpstreamUnavailable("Could not reach the job queue") from None
        runs = (body.get("data") or []) if isinstance(body, dict) else []
        if not runs:
            return RunState(status="Pending")
        latest = runs[0]
        return RunState(status=latest.get("status", "Unknown"), output=latest.get("output"))
