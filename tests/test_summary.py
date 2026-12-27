"""Summary extraction (1.13): value parsing, sources and confidence. Pure; synthetic data only."""

import uuid
from datetime import date

import pytest

from policylens.services.structure import structure
from policylens.services.summary import (
    CONFIDENCE_THRESHOLD,
    FIELD_KEYS,
    amount,
    dates,
    days,
    months,
    percent,
    statements,
    stored,
    summarize,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Rs. 5,00,000", 500000),
        ("INR 5 lakh", 500000),
        ("Rs. 1.5 lakh", 150000),
        ("\u20b925,00,000", 2500000),
        ("40,000 rupees per eye", 40000),
        ("INR 1 crore", 10000000),
        ("Rs.50000", 50000),
        ("no amount here", None),
    ],
)
def test_amounts_in_rupees(text: str, expected: int | None) -> None:
    assert amount(text) == expected


def test_percent_days_months_and_dates() -> None:
    assert percent("a co-pay of 20% applies") == 20
    assert percent("none") is None
    assert months("after 36 months") == 36 and months("after 3 years") == 36 and months("30 days") is None
    assert days("first 30 days") == 30 and days("first 1 month") == 30
    assert dates("1 April 2026 to 31 March 2027") == [date(2026, 4, 1), date(2027, 3, 31)]
    assert dates("01/04/2026 - 31/03/2027") == [date(2026, 4, 1), date(2027, 3, 31)]
    assert dates("31 February 2026") == []


def card(*lines: str) -> dict[str, object]:
    return {f.key: f for f in summarize(structure(["\n".join(lines)], "w.pdf"))}


def test_preamble_fields_and_their_sources() -> None:
    fields = card(
        "Health Shield Gold - Policy Wording",
        "Insurer: Synthetic Assurance Ltd",
        "Policy period: 1 April 2026 to 1 April 2027",
        "Sum insured: Rs. 5,00,000",
    )
    insurer = fields["insurer"]
    assert insurer.value == "Synthetic Assurance Ltd" and not insurer.needs_review  # type: ignore[attr-defined]
    assert insurer.citation.section == "Preamble" and insurer.citation.clause_id is None  # type: ignore[attr-defined]
    assert fields["policy_period"].value == "2026-04-01/2027-04-01"  # type: ignore[attr-defined]
    assert fields["sum_insured"].value == 500000  # type: ignore[attr-defined]
    # The plan name is only guessed from the title line: below the threshold.
    plan = fields["plan_name"]
    assert plan.value == "Health Shield Gold" and plan.needs_review  # type: ignore[attr-defined]


def test_none_statements_read_as_zero_or_not_covered() -> None:
    fields = card(
        "Section 2: Schedule of Benefits",
        "2.1 Co-payment. No co-payment applies under this plan.",
        "2.2 Deductible. There is no deductible.",
        "2.3 Restoration benefit. Restoration of the sum insured is not available under this plan.",
        "2.4 Room rent. There is no limit on room rent.",
    )
    assert fields["co_pay"].value == 0  # type: ignore[attr-defined]
    assert fields["deductible"].value == 0  # type: ignore[attr-defined]
    assert fields["restoration_benefit"].value == "Not covered"  # type: ignore[attr-defined]
    assert fields["room_rent_limit"].value == "No limit"  # type: ignore[attr-defined]


def test_definitions_are_not_read_as_waiting_periods() -> None:
    fields = card(
        "Section 1: Definitions",
        '1.1 Pre-existing Disease. "Pre-existing Disease" means a condition diagnosed in the 48 months before.',
        "Section 3: Waiting Periods",
        "3.1 Pre-existing diseases. Covered after a waiting period of 36 months.",
    )
    ped = fields["ped_waiting_period"]
    assert ped.value == 36 and ped.citation.clause_id == "3.1" and not ped.needs_review  # type: ignore[attr-defined]


def test_sub_limits_and_exclusions_are_lists_with_a_source() -> None:
    fields = card(
        "Section 4: Exclusions",
        *[f"4.{i} Exclusion {i}. Exclusion {i} is not covered." for i in range(1, 8)],
        "Section 5: Schedule of Benefits",
        "5.1 Cataract sub-limit. Cataract treatment is limited to Rs. 40,000 per eye.",
        "5.2 Room rent. Room rent is limited to 1% of the sum insured per day.",
    )
    assert fields["top_exclusions"].value == [f"Exclusion {i}" for i in range(1, 6)]  # type: ignore[attr-defined]
    assert fields["key_sub_limits"].value == ["Cataract: 40000"]  # type: ignore[attr-defined]
    assert fields["key_sub_limits"].citation.clause_id == "5.1"  # type: ignore[attr-defined]
    assert fields["room_rent_limit"].value == "1% of sum insured per day"  # type: ignore[attr-defined]


def test_an_empty_policy_has_every_field_missing_and_needing_review() -> None:
    fields = summarize(structure([], "w.pdf"))
    assert [f.key for f in fields] == list(FIELD_KEYS)
    assert all(f.value is None and f.citation is None and f.needs_review for f in fields)


def test_a_quote_never_runs_past_its_page() -> None:
    pages = ["Section 2: Schedule of Benefits\n2.1 Co-payment. A co-payment of", "20% applies to every claim."]
    [s] = [s for s in statements(structure(pages, "w.pdf")) if "co-payment of" in s.text]
    assert s.page == 1 and "20%" not in s.text


def test_stored_fields_cite_the_document_and_keep_the_threshold() -> None:
    document = uuid.uuid4()
    fields = stored(
        summarize(structure(["Section 2: Schedule of Benefits\n2.1 Co-pay. A co-pay of 10% applies."], "w")), document
    )
    co_pay = next(f for f in fields if f.key == "co_pay")
    assert co_pay.citation is not None and co_pay.citation.document_id == document
    assert co_pay.unit == "percent" and co_pay.confidence >= CONFIDENCE_THRESHOLD and not co_pay.needs_review
