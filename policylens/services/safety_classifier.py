"""The LLM safety classifier behind the LLM adapter (1.19, option a; prompts in domain/safety_judge.py).

Every failure is one error, `SafetyCheckFailed`: the model being down or slow, a timeout, or a reply that
isn't exactly the JSON asked for. The caller then withholds the model's text (fail closed). Nothing about
the question or the answer is logged.
"""

import asyncio
import logging

from policylens.domain.errors import UpstreamUnavailable
from policylens.domain.ports import LLM
from policylens.domain.safety_judge import (
    ItemFlag,
    Screen,
    Unreadable,
    judge_messages,
    parse_judge,
    parse_screen,
    screen_messages,
)

log = logging.getLogger("policylens.safety")

SAFETY_TIMEOUT_S = 8.0
SCREEN_MAX_TOKENS = 120
JUDGE_MAX_TOKENS = 600
CHECK_FAILED = "We couldn't check this answer for safety, so it isn't shown. Try asking again in a moment."


class SafetyCheckFailed(Exception):
    """The classifier gave no usable verdict."""


class LLMSafetyClassifier:
    def __init__(self, llm: LLM, timeout_s: float = SAFETY_TIMEOUT_S) -> None:
        self._llm = llm
        self._timeout_s = timeout_s

    async def _ask(self, operation: str, messages: list[dict[str, str]], max_tokens: int) -> str:
        try:
            async with asyncio.timeout(self._timeout_s):
                return "".join([p async for p in self._llm.stream(messages, max_tokens, 0.0)])
        except (TimeoutError, UpstreamUnavailable) as exc:
            reason = "ran out of time" if isinstance(exc, TimeoutError) else "provider unavailable"
            log.warning("safety check failed", extra={"operation": operation, "reason": reason})
            raise SafetyCheckFailed(operation) from exc

    async def screen(self, questions: list[str], passages: list[tuple[int, str]]) -> Screen:
        reply = await self._ask("safety.screen", screen_messages(questions, passages), SCREEN_MAX_TOKENS)
        try:
            return parse_screen(reply, {n for n, _ in passages})
        except Unreadable as exc:
            log.warning("safety check failed", extra={"operation": "safety.screen", "reason": "unreadable reply"})
            raise SafetyCheckFailed("safety.screen") from exc

    async def judge(self, questions: list[str], items: list[str], passages: list[tuple[int, str]]) -> list[ItemFlag]:
        if not items:
            return []
        reply = await self._ask("safety.judge", judge_messages(questions, items, passages), JUDGE_MAX_TOKENS)
        try:
            return parse_judge(reply, len(items))
        except Unreadable as exc:
            log.warning("safety check failed", extra={"operation": "safety.judge", "reason": "unreadable reply"})
            raise SafetyCheckFailed("safety.judge") from exc
