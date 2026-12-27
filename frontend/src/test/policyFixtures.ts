// Synthetic policies and summaries for screen tests (shapes from GET /policies and /summary).
import type { Policy, PolicySummary, SummaryField } from '@/features/policy/api'

export function policy(overrides: Partial<Policy> = {}): Policy {
  return {
    id: '11111111-1111-4111-8111-111111111111',
    name: 'arogya-shield',
    status: 'ready',
    insurer: 'Synthetic Health Insurance Ltd',
    plan_name: 'Arogya Shield Gold',
    created_at: '2026-12-27T10:00:00+00:00',
    updated_at: '2026-12-27T10:00:00+00:00',
    ...overrides,
  }
}

const cite = (section: string, clause: string | null, quote: string) => ({ document_id: 'doc-1', page: 1, section, clause_id: clause, quote })

function field(key: string, label: string, value: SummaryField['value'], unit: string | null, quote: string, clause: string | null, section = 'Schedule of Benefits'): SummaryField {
  return { key, label, value, unit, confidence: 0.9, needs_review: false, citation: cite(section, clause, quote) }
}

const iso = (date: Date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`

/** A full card; the period ends `renewsInDays` after `today`. */
export function summaryFields(today: Date, renewsInDays = 30): SummaryField[] {
  const end = new Date(today.getFullYear(), today.getMonth(), today.getDate() + renewsInDays)
  const start = new Date(end.getFullYear() - 1, end.getMonth(), end.getDate())
  return [
    field('insurer', 'Insurer', 'Synthetic Health Insurance Ltd', null, 'Insurer: Synthetic Health Insurance Ltd', null, 'Preamble'),
    field('plan_name', 'Plan name', 'Arogya Shield Gold', null, 'Plan name: Arogya Shield Gold', null, 'Preamble'),
    field('policy_period', 'Policy period', `${iso(start)}/${iso(end)}`, null, 'Policy period: …', null, 'Preamble'),
    field('sum_insured', 'Sum insured', 500000, 'INR', 'Sum insured: Rs. 5,00,000', null, 'Preamble'),
    field('deductible', 'Deductible', 0, 'INR', 'There is no deductible.', '5.3'),
    field('co_pay', 'Co-pay', 10, 'percent', 'A co-payment of 10% applies to every admissible claim.', '5.2'),
    field('room_rent_limit', 'Room rent limit', '1% of sum insured per day', null, 'Room rent is covered up to 1% of the sum insured per day.', '2.2', 'Coverage'),
    field('initial_waiting_period', 'Initial waiting period', 30, 'days', 'Claims in the first 30 days are not paid.', '3.1', 'Waiting Periods'),
    field('ped_waiting_period', 'Pre-existing disease waiting period', 36, 'months', 'Covered after 36 months.', '3.2', 'Waiting Periods'),
    field('specific_disease_waiting_period', 'Specific disease waiting period', 24, 'months', 'Covered after 24 months.', '3.3', 'Waiting Periods'),
    field('restoration_benefit', 'Restoration benefit', '100% of sum insured', null, 'We restore 100% of the sum insured.', '2.3', 'Coverage'),
    field('no_claim_bonus', 'No-claim bonus', '10% per claim-free year, up to 50%', null, 'Increases by 10%.', '2.4', 'Coverage'),
    field('key_sub_limits', 'Key sub-limits', ['Cataract: 40000'], null, 'Cataract treatment is limited to Rs. 40,000 per eye.', '5.1'),
    field('top_exclusions', 'Top exclusions', ['Cosmetic treatment', 'Obesity treatment', 'Dental care'], null, 'Cosmetic treatment.', '4.1', 'Exclusions'),
  ]
}

export function summary(id: string, fields: SummaryField[]): PolicySummary {
  return { policy_id: id, confidence_threshold: 0.75, fields }
}
