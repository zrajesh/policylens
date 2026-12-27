import type { UseQueryResult } from '@tanstack/react-query'
import type { Policy, PolicySummary } from '@/features/policy/api'

export type CardStatus = 'ready' | 'processing' | 'review' | 'failed'

export const CARD_STATUS_LABEL: Record<CardStatus, string> = {
  ready: 'Ready',
  processing: 'Processing',
  review: 'Needs review',
  failed: "Couldn't read",
}

/** A policy card's status: Ready, Processing, Needs review (some key number wasn't read for sure) or failed. */
export function cardStatus(policy: Policy, summary: PolicySummary | undefined): CardStatus {
  const { status } = policy
  if (status !== 'ready') return status
  const { fields = [] } = summary ?? {}
  return fields.some(({ needs_review: needsReview }) => needsReview) ? 'review' : 'ready'
}

export type SummaryResult = UseQueryResult<PolicySummary>
