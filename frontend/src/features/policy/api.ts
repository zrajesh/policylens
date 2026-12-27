import { queryOptions } from '@tanstack/react-query'
import { ApiError, request } from '@/lib/api'

// The policies API (1.8) and the summary card (1.13), as the Home and policy detail screens read them.
export type PolicyStatus = 'processing' | 'ready' | 'failed'

export type Policy = {
  id: string
  name: string
  status: PolicyStatus
  insurer: string | null
  plan_name: string | null
  created_at: string
  updated_at: string
}

export type PolicyPage = { items: Policy[]; next_cursor: string | null }

export type Citation = {
  document_id: string | null
  page: number
  section: string | null
  clause_id: string | null
  quote: string
}

export type FieldValue = number | string | string[] | null

export type SummaryField = {
  key: string
  label: string
  value: FieldValue
  unit: string | null
  confidence: number
  needs_review: boolean
  citation: Citation | null
}

export type PolicySummary = { policy_id: string; confidence_threshold: number; fields: SummaryField[] }

// Every policy query sits under this key, so one invalidation refreshes the list, each policy and its summary.
export const POLICIES_KEY = ['policies'] as const
// A session holds at most 3 policies (1.0), so one page of 20 is all of them.
const LIST_LIMIT = 20

// A 4xx won't change by asking again (404 is an unknown or someone else's policy): show it at once.
export function retryUnlessClientError(failures: number, error: unknown): boolean {
  if (error instanceof ApiError && error.status >= 400 && error.status < 500) return false
  return failures < 2
}

const policyPath = (id: string) => `/api/v1/policies/${encodeURIComponent(id)}`

export const policiesQuery = queryOptions({
  queryKey: [...POLICIES_KEY, 'list'] as const,
  queryFn: ({ signal }) => request<PolicyPage>(`/api/v1/policies?limit=${LIST_LIMIT}`, { signal }),
  retry: retryUnlessClientError,
})

export const policyQuery = (id: string) =>
  queryOptions({
    queryKey: [...POLICIES_KEY, 'one', id] as const,
    queryFn: ({ signal }) => request<Policy>(policyPath(id), { signal }),
    retry: retryUnlessClientError,
  })

export const summaryQuery = (id: string) =>
  queryOptions({
    queryKey: [...POLICIES_KEY, 'summary', id] as const,
    queryFn: ({ signal }) => request<PolicySummary>(`${policyPath(id)}/summary`, { signal }),
    retry: retryUnlessClientError,
  })

export function renamePolicy({ id, name }: { id: string; name: string }): Promise<Policy> {
  return request<Policy>(policyPath(id), {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  })
}

export function deletePolicy(id: string): Promise<void> {
  return request<void>(policyPath(id), { method: 'DELETE' })
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404
}
