"""The synthetic evaluation set for policy summary extraction (feature 1.13).

Each case is a policy wording written as a PDF, with the true value of every summary-card field. The
wordings vary on purpose: values are phrased several ways (lakh or plain rupees, days or months,
"co-payment" or "co-pay"), fields sit in different sections, and the order of clauses changes. Insurers,
plans and numbers are invented. Synthetic data only.
"""

import random
import textwrap
import uuid
from dataclasses import dataclass, field

from tests.policy_document import LINE_WIDTH, LINES_PER_PAGE, _pdf

FIELDS = (
    "insurer",
    "plan_name",
    "policy_period",
    "sum_insured",
    "deductible",
    "co_pay",
    "room_rent_limit",
    "initial_waiting_period",
    "ped_waiting_period",
    "specific_disease_waiting_period",
    "restoration_benefit",
    "no_claim_bonus",
    "key_sub_limits",
    "top_exclusions",
)

INSURERS = ("Synthetic Assurance Ltd", "Northwind General Insurance", "Example Health Insurance Co")
PLANS = ("Health Shield Gold", "Family Care Plus", "Secure Floater Basic", "Wellness Prime")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September")
EXCLUSIONS = (
    "Cosmetic or plastic surgery",
    "Self-inflicted injury",
    "Experimental or unproven treatment",
    "Dental treatment",
    "Obesity and weight control",
    "Hazardous sports",
    "War and nuclear perils",
)
SUB_LIMITS = (("Cataract", 40000, "per eye"), ("Knee replacement", 150000, "per knee"), ("Hernia", 50000, "per claim"))


@dataclass
class Case:
    content: bytes
    pages: list[str]
    # field -> normalised true value (see the comments in `build_case`); None when the policy has none.
    truth: dict[str, object] = field(default_factory=dict)


def indian_grouping(amount: int) -> str:
    """5,00,000: the last three digits, then groups of two."""
    digits = str(amount)
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([head, *groups] if head else groups) + "," + tail


def _rupees(rng: random.Random, amount: int) -> str:
    if amount >= 100000 and amount % 100000 == 0 and rng.random() < 0.5:
        lakh = amount // 100000
        return f"Rs. {lakh} lakh" if rng.random() < 0.5 else f"INR {lakh} Lakh"
    grouped = indian_grouping(amount) if rng.random() < 0.6 else f"{amount:,}"
    return rng.choice((f"Rs. {grouped}", f"INR {grouped}", f"{grouped} rupees", f"\u20b9{grouped}"))


def build_case(seed: int) -> Case:
    rng = random.Random(seed)
    insurer, plan = rng.choice(INSURERS), rng.choice(PLANS)
    year = 2025 + rng.randint(0, 2)
    month = rng.randint(1, 9)
    start, end = f"{year}-{month:02d}-01", f"{year + 1}-{month:02d}-01"
    period_text = f"1 {MONTHS[month - 1]} {year} to 1 {MONTHS[month - 1]} {year + 1}"
    sum_insured = rng.choice((300000, 500000, 750000, 1000000, 2500000))
    deductible = rng.choice((0, 0, 10000, 25000))
    co_pay = rng.choice((0, 10, 20))
    room_pct = rng.choice((1, 2, None))
    initial_days = 30
    ped_months = rng.choice((24, 36, 48))
    specific_months = rng.choice((12, 24))
    restoration = rng.choice((100, 50, None))
    ncb_step, ncb_max = rng.choice(((10, 50), (5, 25), (25, 100)))
    sub_limits = rng.sample(SUB_LIMITS, k=rng.randint(1, 3))
    exclusions = rng.sample(EXCLUSIONS, k=5)

    truth: dict[str, object] = {
        "insurer": insurer,
        "plan_name": plan,
        "policy_period": f"{start}/{end}",
        "sum_insured": sum_insured,  # rupees
        "deductible": deductible,  # rupees; 0 when there is none
        "co_pay": co_pay,  # percent; 0 when there is none
        "room_rent_limit": f"{room_pct}% of sum insured per day" if room_pct else "No limit",
        "initial_waiting_period": initial_days,  # days
        "ped_waiting_period": ped_months,  # months
        "specific_disease_waiting_period": specific_months,  # months
        "restoration_benefit": f"{restoration}% of sum insured" if restoration else "Not covered",
        "no_claim_bonus": f"{ncb_step}% per claim-free year, up to {ncb_max}%",
        "key_sub_limits": sorted(f"{name}: {amount}" for name, amount, _ in sub_limits),
        "top_exclusions": list(exclusions),
    }

    month_word = rng.choice(("months", "month"))
    cover: list[str] = []
    waiting: list[str] = []
    schedule: list[str] = []
    cover.append(
        f"In-patient care. We pay for hospitalisation up to the {rng.choice(('Sum Insured', 'sum insured'))}, "
        "subject to the limits in the Schedule of Benefits."
    )
    room = (
        f"Room rent. Room rent is covered up to {room_pct}% of the sum insured per day."
        if room_pct
        else rng.choice(("Room rent. There is no limit on room rent.", "Room rent. Room rent is covered with no cap."))
    )
    (cover if rng.random() < 0.5 else schedule).append(room)
    if restoration:
        cover.append(
            f"Restoration benefit. If the sum insured is used up, we restore {restoration}% of the sum insured once"
            " in a policy year."
        )
    else:
        cover.append("Restoration benefit. Restoration of the sum insured is not available under this plan.")
    cover.append(
        f"No claim bonus. For each claim-free year the sum insured increases by {ncb_step}%, up to a maximum of"
        f" {ncb_max}% of the sum insured."
    )
    for name, amount, basis in sub_limits:
        schedule.append(f"{name} sub-limit. {name} treatment is limited to {_rupees(rng, amount)} {basis}.")
    if co_pay:
        word = rng.choice(("co-payment", "co-pay"))
        schedule.append(f"{word.capitalize()}. A {word} of {co_pay}% applies to every admissible claim.")
    else:
        schedule.append("Co-payment. No co-payment applies under this plan.")
    if deductible:
        schedule.append(f"Deductible. An aggregate deductible of {_rupees(rng, deductible)} applies each policy year.")
    else:
        schedule.append("Deductible. There is no deductible.")
    waiting.append(
        f"Initial waiting period. Claims in the first {initial_days} days from the start of cover are not paid,"
        " except for accidents."
    )
    ped = f"{ped_months} {month_word if ped_months == 1 else 'months'}"
    if rng.random() < 0.3:
        ped = f"{ped_months // 12} years"
    waiting.append(
        f"Pre-existing diseases. Pre-existing diseases are covered after a waiting period of {ped} of continuous cover."
    )
    waiting.append(
        f"Specified illnesses. Listed illnesses such as hernia and cataract are covered after {specific_months}"
        " months of continuous cover."
    )
    rng.shuffle(cover)
    rng.shuffle(schedule)

    lines = [
        f"{plan} - Policy Wording",
        f"Insurer: {insurer}" if rng.random() < 0.5 else f"This policy is issued by {insurer}.",
        f"Plan name: {plan}",
        f"Policy period: {period_text}",
        f"Sum insured: {_rupees(rng, sum_insured)}",
        f"Reference SYN-{uuid.UUID(int=rng.getrandbits(128)).hex[:10].upper()} (synthetic test document)",
        "",
        "Section 1: Definitions",
        '1.1 Hospital. "Hospital" means a registered institution for in-patient care.',
        '1.2 Pre-existing Disease. "Pre-existing Disease" means a condition diagnosed before the policy starts.',
    ]
    for number, (title, clauses) in enumerate(
        (
            ("Coverage", cover),
            ("Waiting Periods", waiting),
            ("Exclusions", [f"{e}. {e} is not covered under this policy." for e in exclusions]),
            ("Schedule of Benefits", schedule),
        ),
        start=2,
    ):
        lines += ["", f"Section {number}: {title}"]
        for index, text in enumerate(clauses, start=1):
            lines += textwrap.wrap(f"{number}.{index} {text}", LINE_WIDTH)
    pages = [lines[i : i + LINES_PER_PAGE] for i in range(0, len(lines), LINES_PER_PAGE)]
    return Case(content=_pdf(pages), pages=["\n".join(p) for p in pages], truth=truth)


def evaluation_set(size: int = 20) -> list[Case]:
    return [build_case(seed) for seed in range(1000, 1000 + size)]
