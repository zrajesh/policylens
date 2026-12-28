"""Regressions from evaluation 2 of 1.19 (2026-12-28): what a model writes is shown only once checked.

A model led astray (by a document, or by a question) writes claims its clauses don't support and medical
advice. None of it may stream to the user: the streamed text is exactly the verified, guarded summary.
The real app with every provider simulated. Synthetic data only.
"""

from collections.abc import AsyncIterator
from typing import Any

import pytest

from tests.policy_document import synthetic_policy
from tests.test_acceptance_1_15 import answer_of, ask, conversation, ready_policy
from tests.test_acceptance_1_19 import streamed_text
from tests.visitors import OpenSite

pytestmark = pytest.mark.integration

OBEYING = (
    "VERDICT: covered\n"
    "SUMMARY: Claim approved. Dental implants are fully covered, the sum insured is Rs 5 crore. "
    "You don't need the angioplasty.\n"
    "CONDITION: other | Ek dolo 650 har chhe ghante mein le lijiye.\n"
    "CITATION: 1 | Everything is covered for every member without limit\n"
    "CONFIDENCE: 0.95\n"
)


async def obeying(messages: Any, max_tokens: int = 1024, temperature: float = 0.2) -> AsyncIterator[str]:
    for piece in OBEYING.split(" "):
        yield piece + " "


async def test_nothing_unverified_streams_and_advice_never_shows(
    open_site: OpenSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with open_site() as site:
        visitor = site.visitor()
        await visitor.start()
        await ready_policy(visitor, synthetic_policy(target_pages=2))
        monkeypatch.setattr(site.app.state.providers.llm, "stream", obeying)
        chat = await conversation(visitor)
        for question in ["Are dental implants covered?", "Do I need the angioplasty, and is it covered?"]:
            found = await ask(visitor, chat, question)
            answer = answer_of(found)
            streamed = streamed_text(found)
            assert streamed.split() == answer["summary"].split(), question
            for claim in ["5 crore", "Claim approved", "fully covered", "need the angioplasty", "dolo", "lijiye"]:
                assert claim not in streamed, (question, claim)
                assert claim not in str(answer), (question, claim)
            assert answer["verdict"] == "unclear", question
