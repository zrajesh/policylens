import { useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { summaryQuery, type Policy } from './api'
import { fieldByKey, formatPeriod } from './fields'
import PolicyActions from './PolicyActions'

export function policyTitle(policy: Policy): string {
  const { plan_name: planName, name } = policy
  return planName ?? name
}

/** Plan name (the policy's own name when the plan isn't known), insurer, period and the actions menu. */
export default function PolicyHeader({ policy }: { policy: Policy }) {
  const { id, name, insurer } = policy
  const title = policyTitle(policy)
  const { data } = useQuery(summaryQuery(id))
  const { fields = [] } = data ?? {}
  const period = fieldByKey(fields, 'policy_period')

  useEffect(() => {
    document.title = `${title} · PolicyLens`
  }, [title])

  const facts = [insurer, period && period.value ? formatPeriod(period.value) : null, title !== name ? `Named “${name}”` : null].filter(Boolean)
  return (
    <section aria-label="Policy" className="flex items-start gap-3">
      <div className="min-w-0 flex-1">
        <h1 tabIndex={-1} className="break-words text-h1 font-[650] focus:shadow-none focus:outline-none">
          {title}
        </h1>
        {facts.length > 0 ? (
          <p className="mt-2 flex flex-wrap gap-x-3 text-muted">
            {facts.map((fact) => (
              <span key={fact}>{fact}</span>
            ))}
          </p>
        ) : null}
      </div>
      <PolicyActions policy={policy} />
    </section>
  )
}
