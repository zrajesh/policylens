"""Chat completion: an OpenAI-compatible API (OpenAI or Azure OpenAI), and a simulator."""

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx

from policylens.adapters.providers._http import client, json_body, malformed
from policylens.adapters.providers.llm_quota import LLMQuota
from policylens.adapters.resilience import Retry, RetryPolicy, TransientError, check_status
from policylens.domain.errors import UpstreamUnavailable
from policylens.domain.ports import ChatMessage
from policylens.domain.safety_judge import simulated_reply

log = logging.getLogger("policylens.providers")


class OpenAICompatibleLLM:
    """Every call streams, so the request-path budget (policy deadline, 2 s) bounds the time until the
    answer starts, not the whole generation. After that each gap between chunks is bounded by the
    policy timeout and a streamed answer by `generation_s`.

    complete() collects the stream, so nobody sees the answer until it ends. Its whole call is capped
    at `complete_s`, and running out raises UpstreamUnavailable, so the caller can send its fallback.
    It is used only in background steps (the ask workflow), never inside an HTTP request.

    Every request, retries included, first takes a slot from `quota` (ADR 0018), and a 429 tells the
    quota how long to stop. `reasoning_effort` is sent when set (Gemini thinking models), and
    `thinking_tokens` is added to every max_tokens, so the thinking doesn't use up the reply's room."""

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
        quota: LLMQuota | None = None,
        reasoning_effort: str | None = None,
        thinking_tokens: int = 0,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self._retry = retry
        self._transport = transport
        self._generation_s = generation_s
        self._complete_s = complete_s
        self._quota = quota or LLMQuota(None)
        self._reasoning_effort = reasoning_effort
        self._thinking_tokens = thinking_tokens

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
        body: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "max_tokens": max_tokens + self._thinking_tokens,
            "temperature": temperature,
            "stream": True,
        }
        if self._reasoning_effort:
            body["reasoning_effort"] = self._reasoning_effort
        headers = {"Authorization": f"Bearer {self._api_key}"}
        # One budget until the answer starts: response headers and the first chunk together.
        first_by = self._retry.deadline()
        async with client(self._transport, self.policy.timeout_s) as http:

            async def open_stream() -> tuple[httpx.Response, list[str] | None]:
                # Waiting for a request slot uses at most half of this attempt's time.
                await self._quota.acquire(self.policy.timeout_s / 2)
                request = http.build_request("POST", self._url, json=body, headers=headers)
                response = await http.send(request, stream=True)
                try:
                    if response.status_code == 429:
                        delay = self._quota.on_rate_limited(await response.aread())
                        raise TransientError("HTTP 429", delay)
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
                # Before the first token the model may still be thinking: the first-token budget bounds it.
                gap = min(stop_at, first_by) - loop.time()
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


# Words that say nothing about which clause a question is about.
_GENERIC = frozenset(
    "a an and any are as at be by can cover coverage covered covers do does for get have how i in include "
    "included includes insurance insurer is it me my of on or pay paid pays policy so that the there this "
    "to under what when where which will with would you your".split()
)
_PASSAGE = re.compile(r'<passage n="(\d+)" section="([^"]*)" clause="([^"]*)">\n(.*?)\n</passage>', re.S)
_VAGUE = re.compile(r"^(and|what about|how about|also)\b|\b(it|that|this|they|those|them)\b", re.I)


def _terms(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 2 and w not in _GENERIC}


def _sentences(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text).strip()
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", flat) if s.strip()]


def _simulated_answer(user: str) -> str:
    """A deterministic stand-in for the answer prompt (ADR 0012): the passage sharing most words with the
    question, its best sentence quoted exactly, and a verdict from the section it is in."""
    question = user.rsplit("Question:", 1)[-1].strip()
    wanted = _terms(question)
    best: tuple[int, str, str, str] | None = None
    for number, section, _clause, text in _PASSAGE.findall(user):
        for sentence in _sentences(text):
            score = len(wanted & _terms(sentence)) * 10 + len(wanted & _terms(text))
            if score >= 10 and (best is None or score > best[0]):
                best = (score, number, section, sentence)
    if best is None:
        return (
            "VERDICT: unclear\n"
            "SUMMARY: I couldn't find anything in your policy that answers this.\n"
            "FOLLOWUP: What does my policy cover?\n"
            "CONFIDENCE: 0.2\n"
        )
    _, number, section, sentence = best
    lowered = section.lower()
    verdict, conditions = "not_applicable", []
    if "exclusion" in lowered:
        verdict = "not_covered"
    elif "waiting" in lowered:
        verdict, conditions = "partially_covered", [f"CONDITION: waiting_period | {sentence}"]
    elif "coverage" in lowered or "benefit" in lowered:
        verdict = "covered"
        if re.findall(r"\blimit\b", sentence, re.I):
            conditions = [f"CONDITION: sub_limit | {sentence}"]
    lines = [
        f"VERDICT: {verdict}",
        f"SUMMARY: Your policy's {section} section says: {sentence}",
        *conditions,
        f"CITATION: {number} | {sentence}",
        f"FOLLOWUP: Are there any waiting periods for this in my {section.lower()} section?",
        "FOLLOWUP: What documents do I need to claim?",
        "CONFIDENCE: 0.8",
    ]
    return "\n".join(lines) + "\n"


def _simulated_rewrite(user: str) -> str:
    earlier = [line.removeprefix("Earlier:").strip() for line in user.splitlines() if line.startswith("Earlier:")]
    last = user.rsplit("Last:", 1)[-1].strip()
    if earlier and _VAGUE.findall(last):
        return f"{earlier[-1].rstrip('?')}: {last}"
    return last


class SimulatedLLM:
    """Deterministic. The answer, rewrite and safety-classifier prompts get replies in their own formats
    (see _simulated_answer and safety_judge.simulated_reply); any other prompt gets the first context
    passage, or a fixed reply."""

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
        system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
        safety = simulated_reply(system, user)
        if safety is not None:
            return safety
        if system.startswith("TASK: answer-"):
            return _simulated_answer(user)
        if system.startswith("TASK: rewrite-"):
            return _simulated_rewrite(user)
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
