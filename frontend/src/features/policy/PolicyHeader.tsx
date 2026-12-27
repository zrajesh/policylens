import { useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { summaryQuery, type Policy, type SummaryField } from './api'
import { fieldByKey, formatPeriod, formatValue } from './fields'
import HeaderFact from './HeaderFact'
import PolicyActions from './PolicyActions'

export function policyTitle(policy: Policy): string {
  const { plan_name: planName, name } = policy
  return planName ?? name
}

const NO_FIELDS: SummaryField[] = []

/** Plan name (the policy's own name when the plan isn't known), then insurer, plan and period as the
 * summary card read them (each marked when it needs review, with its Source), and the actions menu. */
export default function PolicyHeader({ policy }: { policy: Policy }) {
  const { id, name, insurer } = policy
  const title = policyTitle(policy)
  const { data } = useQuery(summaryQuery(id))
  const { fields = NO_FIELDS } = data ?? {}
  const insurerField = fieldByKey(fields, 'insurer')
  const planField = fieldByKey(fields, 'plan_name')
  const periodField = fieldByKey(fields, 'policy_period')

  useEffect(() => {
    document.title = `${title} · PolicyLens`
  }, [title])

  const facts = []
  if (insurerField) facts.push(<HeaderFact key="insurer" field={insurerField} text={formatValue(insurerField.value, null)} />)
  else if (insurer) facts.push(<span key="insurer">{insurer}</span>)
  // The plan read from the document, when it isn't already the heading or wasn't read for sure.
  if (planField) {
    const { value: plan, needs_review: planReview } = planField
    if (planReview || plan !== title) facts.push(<HeaderFact key="plan" field={planField} text={formatValue(plan, null)} />)
  }
  if (periodField) facts.push(<HeaderFact key="period" field={periodField} text={formatPeriod(periodField.value)} />)
  if (title !== name) facts.push(<span key="name">Named “{name}”</span>)

  return (
    <section aria-label="Policy" className="flex items-start gap-3">
      <div className="min-w-0 flex-1">
        <h1 tabIndex={-1} className="break-words text-h1 font-[650] focus:shadow-none focus:outline-none">
          {title}
        </h1>
        {/* Reserves a line while the summary loads, so the facts don't push the page down. */}
        <p className="mt-2 flex min-h-11 flex-wrap items-center gap-x-4 text-muted">{facts}</p>
      </div>
      <PolicyActions policy={policy} />
    </section>
  )
}
