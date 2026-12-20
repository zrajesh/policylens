"""Chat completion: an OpenAI-compatible API (OpenAI or Azure OpenAI), and a simulator."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from policylens.adapters.providers._http import client, json_body, malformed
from policylens.adapters.resilience import Retry, RetryPolicy, check_status
from policylens.domain.errors import UpstreamUnavailable
from policylens.domain.ports import ChatMessage


class OpenAICompatibleLLM:
    """complete() is bounded by the policy timeout per attempt. stream() retries until the response
    starts, then bounds every gap between chunks by the same timeout, so long answers can stream."""

    provider = "openai"
    request_path = True

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        retry: Retry,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self._retry = retry
        self._transport = transport

    @property
    def policy(self) -> RetryPolicy:
        return self._retry.policy

    def _request(self, http: httpx.AsyncClient, body: dict[str, Any]) -> httpx.Request:
        return http.build_request(
            "POST", self._url, json={"model": self._model, **body}, headers={"Authorization": f"Bearer {self._api_key}"}
        )

    async def complete(self, messages: list[ChatMessage], max_tokens: int = 1024, temperature: float = 0.2) -> str:
        body = {"messages": messages, "max_tokens": max_tokens, "temperature": temperature}
        async with client(self._transport, self.policy.timeout_s) as http:

            async def attempt() -> str:
                data = json_body(check_status(await http.send(self._request(http, body))))
                try:
                    return str(data["choices"][0]["message"]["content"] or "").strip()
                except (KeyError, IndexError, TypeError) as exc:
                    raise malformed("choices[0].message.content") from exc

            return await self._retry.call("llm.complete", attempt)

    async def stream(
        self, messages: list[ChatMessage], max_tokens: int = 1024, temperature: float = 0.2
    ) -> AsyncIterator[str]:
        body = {"messages": messages, "max_tokens": max_tokens, "temperature": temperature, "stream": True}
        async with client(self._transport, self.policy.timeout_s) as http:

            async def open_stream() -> httpx.Response:
                response = await http.send(self._request(http, body), stream=True)
                try:
                    return check_status(response)
                except Exception:
                    await response.aclose()
                    raise

            response = await self._retry.call("llm.stream", open_stream)
            try:
                lines = response.aiter_lines()
                while True:
                    try:
                        async with asyncio.timeout(self.policy.timeout_s):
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
                    try:
                        piece = json.loads(payload)["choices"][0]["delta"].get("content") or ""
                    except (json.JSONDecodeError, KeyError, IndexError, TypeError, AttributeError) as exc:
                        raise UpstreamUnavailable("llm.stream sent an unexpected chunk") from exc
                    if piece:
                        yield piece
            finally:
                await response.aclose()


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
