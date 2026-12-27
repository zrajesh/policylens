// A synthetic policy wording as a multi-line PDF, worded the way the summary extractor reads it (ADR 0010),
// so e2e tests get a real summary card. Dates are relative to today so time-based heads-ups show.
// Synthetic data only: no real insurer, person or policy.
import { syntheticPdfLines } from './pdf'

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']

function words(date: Date): string {
  return `${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]} ${date.getUTCFullYear()}`
}

export type PolicyOptions = { renewsInDays?: number; planNameLine?: boolean; tag?: string }

// Starts a year before it ends; ends `renewsInDays` from today (default 30).
export function policyPdf({ renewsInDays = 30, planNameLine = true, tag = Math.random().toString(36).slice(2, 10) }: PolicyOptions = {}): Buffer {
  const today = new Date()
  const end = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() + renewsInDays))
  const start = new Date(Date.UTC(end.getUTCFullYear() - 1, end.getUTCMonth(), end.getUTCDate()))
  const lines = [
    'Arogya Shield Gold - Policy Wording',
    'Insurer: Synthetic Health Insurance Ltd',
    ...(planNameLine ? ['Plan name: Arogya Shield Gold'] : []),
    `Policy period: ${words(start)} to ${words(end)}`,
    'Sum insured: Rs. 5,00,000',
    `Reference SYN-${tag.toUpperCase()} (synthetic test document)`,
    '',
    'Section 1: Definitions',
    '1.1 Hospital. "Hospital" means a registered institution for in-patient care.',
    '',
    'Section 2: Coverage',
    '2.1 In-patient care. We pay for hospitalisation up to the sum insured.',
    '2.2 Room rent. Room rent is covered up to 1% of the sum insured per day.',
    '2.3 Restoration benefit. If the sum insured is used up, we restore 100% of the sum insured once in a policy year.',
    '2.4 No claim bonus. For each claim-free year the sum insured increases by 10%, up to a maximum of 50% of the sum insured.',
    '',
    'Section 3: Waiting Periods',
    '3.1 Initial waiting period. Claims in the first 30 days from the start of cover are not paid, except for accidents.',
    '3.2 Pre-existing diseases. Pre-existing diseases are covered after a waiting period of 36 months of continuous cover.',
    '3.3 Specified illnesses. Listed illnesses such as hernia and cataract are covered after 12 months of continuous cover.',
    '',
    'Section 4: Exclusions',
    '4.1 Cosmetic treatment. Cosmetic treatment is not covered under this policy.',
    '4.2 Obesity treatment. Obesity treatment is not covered under this policy.',
    '4.3 Experimental therapy. Experimental therapy is not covered under this policy.',
    '4.4 Dental care. Dental care is not covered under this policy.',
    '4.5 Self-inflicted injury. Self-inflicted injury is not covered under this policy.',
    '',
    'Section 5: Schedule of Benefits',
    '5.1 Cataract sub-limit. Cataract treatment is limited to Rs. 40,000 per eye.',
    '5.2 Co-payment. A co-payment of 10% applies to every admissible claim.',
    '5.3 Deductible. There is no deductible.',
  ]
  return syntheticPdfLines(lines)
}
