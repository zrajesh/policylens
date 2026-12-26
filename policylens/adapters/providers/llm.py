"""Chat completion: an OpenAI-compatible API (OpenAI or Azure OpenAI), and a simulator."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx

from policylens.adapters.providers._http import client, json_body, malformed
from policylens.adapters.resilience import Retry, RetryPolicy, check_status
from policylens.domain.errors import UpstreamUnavailable
from policylens.domain.ports import ChatMessage

log = logging.getLogger("policylens.providers")


class OpenAICompatibleLLM:
    """Every call streams, so the request-path budget (policy deadline, 2 s) bounds the time until the
    answer starts, not the whole generation. After that each gap between chunks is bounded by the
    policy timeout and a streamed answer by `generation_s`.

    complete() collects the stream, so nobody sees the answer until it ends. Its whole call is capped
    at `complete_s`, and running out raises UpstreamUnavailable, so the caller can send its fallback.
    It is used only in background steps (the ask workflow), never inside an HTTP request."""

    provider = "openai"
    request_path = True

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        retry: Retry,
        transport: httpx.AsyncBaseTransport | None = None,
        generation_s: float = 60.0,
        complete_s: float = 20.0,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self._retry = retry
        self._transport = transport
        self._generation_s = generation_s
        self._complete_s = complete_s

    @property
    def policy(self) -> RetryPolicy:
        return self._retry.policy

    async def complete(self, messages: list[ChatMessage], max_tokens: int = 1024, temperature: float = 0.2) -> str:
        try:
            async with asyncio.timeout(self._complete_s):
                pieces = [piece async for piece in self.stream(messages, max_tokens, temperature)]
        except TimeoutError as exc:
            log.warning("provider call gave up", extra={"operation": "llm.complete", "reason": "ran out of time"})
            raise UpstreamUnavailable("llm.complete ran out of time") from exc
        return "".join(pieces).strip()

    async def stream(
        self, messages: list[ChatMessage], max_tokens: int = 1024, temperature: float = 0.2
    ) -> AsyncIterator[str]:
        body = {
            "model": self._model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": True,
        }
        headers = {"Authorization": f"Bearer {self._api_key}"}
        # One budget until the answer starts: response headers and the first chunk together.
        first_by = self._retry.deadline()
        async with client(self._transport, self.policy.timeout_s) as http:

            async def open_stream() -> tuple[httpx.Response, list[str] | None]:
                request = http.build_request("POST", self._url, json=body, headers=headers)
                response = await http.send(request, stream=True)
                try:
                    check_status(response)
                    if "text/event-stream" in response.headers.get("content-type", ""):
                        return response, None
                    # A server that ignores "stream" answers with one JSON body: read it within the attempt.
                    await response.aread()
                    return response, [_message_content(json_body(response))]
                except Exception:
                    await response.aclose()
                    raise

            response, whole = await self._retry.call("llm.stream", open_stream, deadline_at=first_by)
            try:
                if whole is not None:
                    for piece in whole:
                        if piece:
                            yield piece
                    return
                async for piece in self._pieces(response, first_by):
                    yield piece
            finally:
                await response.aclose()

    async def _pieces(self, response: httpx.Response, first_by: float | None) -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        stop_at = loop.time() + self._generation_s
        lines = response.aiter_lines()
        started = False
        while True:
            gap = min(self.policy.timeout_s, stop_at - loop.time())
            if not started and first_by is not None:
                gap = min(gap, first_by - loop.time())
            try:
                if gap <= 0:
                    raise TimeoutError
                async with asyncio.timeout(gap):
                    line = await anext(lines)
            except StopAsyncIteration:
                return
            except (TimeoutError, httpx.HTTPError) as exc:
                raise UpstreamUnavailable("llm.stream was interrupted") from exc
            if not line.startswith("data:"):
                continue
            payload = line.removeprefix("data:").strip()
            if payload == "[DONE]":
                return
            piece = _delta_content(payload)
            if piece:
                started = True
                yield piece


def _delta_content(payload: str) -> str | None:
    """The text of one streamed chunk, or None when the chunk carries none."""
    try:
        piece = json.loads(payload)["choices"][0]["delta"].get("content")
    except (json.JSONDecodeError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise UpstreamUnavailable("llm.stream sent an unexpected chunk") from exc
    if piece is not None and not isinstance(piece, str):
        raise UpstreamUnavailable("llm.stream sent an unexpected chunk")
    return piece


def _message_content(data: Any) -> str:
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise malformed("choices[0].message.content") from exc
    if content is None:
        return ""
    if not isinstance(content, str):
        raise malformed("choices[0].message.content is not text")
    return content


class SimulatedLLM:
    """Deterministic: answers with the first context passage it was given, or a fixed reply."""

    provider = "simulator"
    request_path = True

    def __init__(self, retry: Retry) -> None:
        self._retry = retry

    @property
    def policy(self) -> RetryPolicy:
        return self._retry.policy

    @staticmethod
    def _reply(messages: list[ChatMessage]) -> str:
        user = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")
        if "Context:" in user:
            block = user.split("Context:", 1)[1].split("Question:", 1)[0]
            passages = [line.removeprefix("- ").strip() for line in block.splitlines() if line.strip()]
            if passages:
                return f"According to your policy: {passages[0][:500]}"
        return "This is a simulated answer. Add a provider key to get real answers."

    async def complete(self, messages: list[ChatMessage], max_tokens: int = 1024, temperature: float = 0.2) -> str:
        return self._reply(messages)

    async def stream(
        self, messages: list[ChatMessage], max_tokens: int = 1024, temperature: float = 0.2
    ) -> AsyncIterator[str]:
        words = self._reply(messages).split(" ")
        for i, word in enumerate(words):
            yield word if i == len(words) - 1 else f"{word} "
