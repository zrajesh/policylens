"""The fields of a policy's summary card (PRD F3, feature 1.13): keys in card order, labels, units, and
the confidence below which a value is shown as "needs review"."""

CONFIDENCE_THRESHOLD = 0.75

LABELS = {
    "insurer": "Insurer",
    "plan_name": "Plan name",
    "policy_period": "Policy period",
    "sum_insured": "Sum insured",
    "deductible": "Deductible",
    "co_pay": "Co-pay",
    "room_rent_limit": "Room rent limit",
    "initial_waiting_period": "Initial waiting period",
    "ped_waiting_period": "Pre-existing disease waiting period",
    "specific_disease_waiting_period": "Specific disease waiting period",
    "restoration_benefit": "Restoration benefit",
    "no_claim_bonus": "No-claim bonus",
    "key_sub_limits": "Key sub-limits",
    "top_exclusions": "Top exclusions",
}
FIELD_KEYS = tuple(LABELS)
UNITS = {
    "sum_insured": "INR",
    "deductible": "INR",
    "co_pay": "percent",
    "initial_waiting_period": "days",
    "ped_waiting_period": "months",
    "specific_disease_waiting_period": "months",
}
