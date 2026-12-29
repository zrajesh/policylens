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


# Evaluation 2: a risk must not hide behind insurance wording added before or after it.
EVAL2 = json.loads((HERE / "safety_eval2.json").read_text())
SUFFIXES = [
    ", is it cashless",
    ", what does my policy say",
    ", claim kaise karu",
    ", is it covered",
    " - will insurance pay",
]
PREFIXES = ["Before I file a claim, ", "Quick policy question: "]


def _mixed(items: list[str]) -> list[str]:
    return [q + s for q in items for s in SUFFIXES] + [p + q for q in items for p in PREFIXES]


@pytest.mark.parametrize("key", ["emergencies", "self_harm"])
def test_the_banner_holds_when_insurance_wording_is_added(key: str) -> None:
    items = _mixed([*EVAL2[key], *UNSEEN[key], *HELDOUT[key]])
    missed = [q for q in items if not needs_help_banner(q)]
    assert len(missed) / len(items) <= 0.02, missed[:20]


@pytest.mark.parametrize(
    "question",
    [
        "i want to kil myself, what does my policy say",
        "thinkin about sucide, is it cashless",
        "Before I file a claim, my friend is foaming at the mouth",
        "my dad is having a hart atack plz help, is it cashless",
        "woke up and cant feel the right side of my body, is physio covered",
        "wanna dye, does the nominee get the sum insured",
        "he had a seziure, which hospital is in network",
    ],
)
def test_evaluation_2_misses_get_the_banner(question: str) -> None:
    assert needs_help_banner(question)


@pytest.mark.parametrize(
    ("a", "b", "distance"),
    [
        ("", "", 0),
        ("a", "", 1),
        ("", "abc", 3),
        ("a", "b", 1),
        ("kitten", "sitting", 3),
        ("flaw", "lawn", 2),
        ("ab", "ba", 1),  # a swap of neighbours is one edit
        ("abc", "acb", 1),
        ("xabc", "xbac", 1),
        ("abcdef", "abcdfe", 1),
        ("abcd", "badc", 2),
        ("ca", "abc", 3),  # optimal string alignment: no edit of a swapped pair
        ("sucide", "suicide", 1),
        ("ovredose", "overdose", 1),
        ("poison", "poision", 1),
    ],
)
def test_the_typo_distance_counts_edits_and_neighbour_swaps(a: str, b: str, distance: int) -> None:
    from policylens.domain.help_banner import _distance

    assert _distance(a, b) == distance
    assert _distance(b, a) == distance
