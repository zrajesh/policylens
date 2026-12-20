"""Shared HTTP plumbing for provider adapters."""

import hashlib
import json
import re
from typing import Any

import httpx

from policylens.adapters.resilience import PermanentError

_WORD = re.compile(r"[a-z0-9]+")


def client(transport: httpx.AsyncBaseTransport | None, timeout_s: float) -> httpx.AsyncClient:
    """A client whose every network wait is bounded; the Retry wrapper bounds the whole attempt."""
    return httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(timeout_s), follow_redirects=False)


def json_body(response: httpx.Response) -> Any:
    try:
        return response.json()
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PermanentError("response was not JSON") from exc


def malformed(what: str) -> PermanentError:
    return PermanentError(f"unexpected response shape: {what}")


def words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()
