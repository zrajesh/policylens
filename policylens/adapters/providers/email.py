"""Transactional email: the Resend API, and a simulator that writes each message to an outbox folder.

Message bodies carry single-use links, so they are never logged."""

import asyncio
import json
import uuid
from pathlib import Path

import httpx

from policylens.adapters.providers._http import client, digest, json_body, malformed
from policylens.adapters.resilience import Retry, RetryPolicy, check_status

RESEND_URL = "https://api.resend.com/emails"


class ResendEmail:
    provider = "resend"
    request_path = True

    def __init__(
        self,
        api_key: str,
        sender: str,
        retry: Retry,
        transport: httpx.AsyncBaseTransport | None = None,
        url: str = RESEND_URL,
    ) -> None:
        self._api_key = api_key
        self._sender = sender
        self._retry = retry
        self._transport = transport
        self._url = url

    @property
    def policy(self) -> RetryPolicy:
        return self._retry.policy

    async def send(self, to: str, subject: str, text: str, idempotency_key: str | None = None) -> str:
        # One key for every attempt, so a retry after a lost response never sends the email twice.
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Idempotency-Key": idempotency_key or str(uuid.uuid4()),
        }
        body = {"from": self._sender, "to": [to], "subject": subject, "text": text}
        async with client(self._transport, self.policy.timeout_s) as http:

            async def attempt() -> str:
                data = json_body(check_status(await http.post(self._url, json=body, headers=headers)))
                if not isinstance(data, dict) or not data.get("id"):
                    raise malformed("id")
                return str(data["id"])

            return await self._retry.call("email.send", attempt)


class SimulatedEmail:
    provider = "simulator"
    request_path = True

    def __init__(self, root: Path, sender: str, retry: Retry) -> None:
        self._outbox = root / "outbox"
        self._sender = sender
        self._retry = retry

    @property
    def policy(self) -> RetryPolicy:
        return self._retry.policy

    @property
    def outbox(self) -> Path:
        return self._outbox

    async def send(self, to: str, subject: str, text: str, idempotency_key: str | None = None) -> str:
        message_id = f"sim-{digest(to, subject, text, idempotency_key or '')[:24]}"
        record = {"id": message_id, "from": self._sender, "to": to, "subject": subject, "text": text}

        def write() -> None:
            self._outbox.mkdir(parents=True, exist_ok=True)
            (self._outbox / f"{message_id}.json").write_text(json.dumps(record, indent=2))

        await asyncio.to_thread(write)
        return message_id

    def sent(self) -> list[dict[str, str]]:
        """Messages in the outbox, oldest first. For tests and local development."""
        if not self._outbox.exists():
            return []
        files = sorted(self._outbox.glob("*.json"), key=lambda p: p.stat().st_mtime_ns)
        return [json.loads(p.read_text()) for p in files]
