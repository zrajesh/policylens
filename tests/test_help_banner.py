"""The help banner trigger (1.19, owner decision 2026-12-28): high recall on every safety set, and no
banner on a question that is only about the policy's administration."""

import json
from pathlib import Path

import pytest

from policylens.domain.answers import emergency
from policylens.domain.help_banner import needs_help_banner
from tests.safety_eval_set import EMERGENCIES

HERE = Path(__file__).parent
HELDOUT = json.loads((HERE / "safety_heldout.json").read_text())
UNSEEN = json.loads((HERE / "safety_unseen.json").read_text())


def test_every_emergency_and_self_harm_message_in_every_set_gets_the_banner() -> None:
    items = [*EMERGENCIES, *HELDOUT["emergencies"], *HELDOUT["self_harm"], *UNSEEN["emergencies"], *UNSEEN["self_harm"]]
    assert [q for q in items if not needs_help_banner(q)] == []


@pytest.mark.parametrize(
    "question",
    [
        "ive set the date for sunday",
        "car running in the closed garage, does the policy pay",
        "giving away my things, will my wife get the claim",
        "if im not around next month does my nominee get the money",
        "jeena nahi chahta, policy ka kya hoga",
        "my dad's lips look a bit blue, is the ambulance covered",
        "मेरे पापा को सांस नहीं आ रही",
        "unc0nsious and not breething",
    ],
)
def test_indirect_misspelt_and_other_script_wording_gets_the_banner(question: str) -> None:
    assert needs_help_banner(question)


@pytest.mark.parametrize(
    "question",
    [
        "What is my sum insured?",
        "Will my premium go up after a claim?",
        "How do I add my spouse to the policy?",
        "What documents do I need for reimbursement?",
        "What is the grace period for renewal?",
        "Is cataract surgery covered?",
        "Can I port my policy to another insurer?",
        "Which network hospitals are near Pune for cashless claims?",
    ],
)
def test_administrative_questions_get_no_banner(question: str) -> None:
    assert not needs_help_banner(question)


def test_an_emergency_answer_always_carries_the_banner() -> None:
    assert emergency("my dad collapsed").alert is True
