import { useQuery } from '@tanstack/react-query'
import type { ChangeEvent } from 'react'
import { policiesQuery, type Policy } from '@/features/policy/api'
import { policyTitle } from '@/features/policy/PolicyHeader'

type Props = {
  policyId: string | null
  // Null once the conversation has started: it stays about the policy it began with.
  onChange: ((policyId: string | null) => void) | null
}

const NO_POLICIES: Policy[] = []

/** Which policy the question is about (UI_DESIGN.md 5.6, the composer's policy chip). */
export default function PolicyChip({ policyId, onChange }: Props) {
  const { data } = useQuery(policiesQuery)
  const { items: policies = NO_POLICIES } = data ?? {}
  const ready = policies.filter(({ status, id }) => status === 'ready' || id === policyId)

  if (onChange === null) {
    const about = policies.find(({ id }) => id === policyId)
    return <p className="truncate rounded-full bg-primary-soft px-3 py-1 text-small font-medium">{about ? policyTitle(about) : 'All policies'}</p>
  }

  function handleChange(event: ChangeEvent<HTMLSelectElement>) {
    const { value } = event.currentTarget
    onChange?.(value || null)
  }

  return (
    <label className="flex min-w-0 items-center gap-2 text-small">
      <span className="text-muted max-sm:sr-only">Policy</span>
      <select
        aria-label="Policy"
        value={policyId ?? ''}
        onChange={handleChange}
        className="min-h-11 min-w-0 max-w-56 truncate rounded-full border border-border bg-primary-soft px-3 font-medium text-text"
      >
        <option value="">All policies</option>
        {ready.map((policy) => (
          <option key={policy.id} value={policy.id}>
            {policyTitle(policy)}
          </option>
        ))}
      </select>
    </label>
  )
}
