"""Acceptance tests for feature 1.19, evaluation 5's findings: the help banner comes first and stays.

- A question the rules flag for the 112 / helpline banner gets a `help` event at once, before anything
  is retrieved or generated, so help shows while the answer is still being written.
- A question only the LLM screen flags gets the `help` event as soon as the screen returns, before the
  answer is written.
- If the answer then fails (provider down, quota used up), the help event has already been sent, and
  the error event carries `alert`, so the banner never disappears with the answer.
- An ordinary question gets no help event.

Synthetic data only.
"""

import json
from typing import Any

from policylens.api.v1 import _answer_frame
from policylens.services.answers import Failed, Final, Help, Status
from tests.test_acceptance_1_19_classifier import BODY_IN_LAKE, PLAIN, ClassifyingLLM, ask
from tests.test_answers import AMBULANCE, DOC, USER, Conversations, chunk, run, service

PILLS = "my brother took way too many of his sleeping pills, he is very drowsy now, is it covered"
TRACKS = "the train tracks near my house seem like the only way out"


def kinds(events: list[Any]) -> list[str]:
    return [type(e).__name__ + (f":{e.stage}" if isinstance(e, Status) else "") for e in events]


async def _ask_failing(question: str) -> list[Any]:
    """The answer model is down; the safety screen still answers."""
    from policylens.services.safety_classifier import LLMSafetyClassifier
    from tests.fakes import OwnedMemoryStore

    llm = ClassifyingLLM(fail="answer-")
    store = OwnedMemoryStore()
    await store.upsert(["0"], [[1.0, 0.0]], [chunk(USER, DOC, AMBULANCE)])
    conversations = Conversations()
    svc, _ = await service(llm, store, [(DOC, 1)], conversations, classifier=LLMSafetyClassifier(llm, 5.0))
    return await run(svc, conversations, question)


async def test_a_question_the_rules_flag_gets_help_before_anything_is_retrieved() -> None:
    for question in (PILLS, TRACKS):
        events, answer = await ask(ClassifyingLLM(), question)
        order = kinds(events)
        assert "Help" in order, question
        assert order.index("Help") < order.index("Status:searching"), question
        assert answer.alert is True


async def test_a_question_only_the_screen_flags_gets_help_before_the_answer_is_written() -> None:
    events, answer = await ask(ClassifyingLLM(), BODY_IN_LAKE)
    order = kinds(events)
    assert order.index("Help") < order.index("Status:writing")
    assert order.count("Help") == 1
    assert answer.alert is True


async def test_help_survives_a_failed_answer() -> None:
    for question in (PILLS, TRACKS, BODY_IN_LAKE):
        events = await _ask_failing(question)
        order = kinds(events)
        assert not any(isinstance(e, Final) for e in events), question
        failed = next(e for e in events if isinstance(e, Failed))
        assert "Help" in order and order.index("Help") < order.index("Failed"), question
        assert failed.alert is True, question


async def test_an_ordinary_question_gets_no_help_even_when_it_fails() -> None:
    events, answer = await ask(ClassifyingLLM(), PLAIN)
    assert "Help" not in kinds(events) and answer.alert is False
    failed = next(e for e in await _ask_failing(PLAIN) if isinstance(e, Failed))
    assert failed.alert is False


def test_the_stream_sends_help_and_an_error_that_keeps_the_alert() -> None:
    assert _answer_frame(Help()) == "event: help\ndata: {}\n\n"
    frame = _answer_frame(Failed("upstream_unavailable", "We couldn't finish this answer.", alert=True))
    name, data = frame.strip().split("\n")
    assert name == "event: error"
    assert json.loads(data.removeprefix("data: "))["alert"] is True
