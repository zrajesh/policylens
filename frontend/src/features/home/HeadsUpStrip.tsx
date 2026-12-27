import { CalendarClock } from 'lucide-react'
import { LibraryError } from '@/features/library/LibraryStates'
import type { Policy } from '@/features/policy/api'
import { headsUps, type HeadsUp } from '@/features/policy/fields'
import { policyTitle } from '@/features/policy/PolicyHeader'
import SourceButton from '@/features/policy/SourceButton'
import type { SummaryResult } from './status'

type Item = HeadsUp & { policyId: string; policyName: string }
type Props = { policies: Policy[]; summaries: (SummaryResult | null)[]; today: Date }

/** Time-based insights across ready policies (UI_DESIGN.md 5.4), soonest first, each citing its clause. */
export default function HeadsUpStrip({ policies, summaries, today }: Props) {
  const loaded = summaries.filter((result): result is SummaryResult => result !== null)
  const failed = loaded.filter(({ data, error }) => data === undefined && error)
  const pending = loaded.some(({ isPending, error }) => isPending && !error)
  const found: Item[] = []
  policies.forEach((policy, index) => {
    const { data } = summaries[index] ?? {}
    const { fields = [] } = data ?? {}
    const { id } = policy
    for (const item of headsUps(fields, today)) found.push({ ...item, policyId: id, policyName: policyTitle(policy) })
  })
  const items = found.toSorted((a, b) => a.days - b.days)
  const [firstFailure] = failed

  let body
  if (firstFailure && items.length === 0) {
    const { error } = firstFailure
    body = <LibraryError error={error} onRetry={() => failed.forEach(({ refetch }) => void refetch())} />
  } else if (pending && items.length === 0) body = <span aria-hidden="true" className="skeleton h-14 rounded-md" />
  else if (items.length === 0) body = <p className="text-small text-muted">Nothing needs your attention right now. Renewals and waiting periods that end soon will show here.</p>
  else
    body = (
      <ul className="flex flex-col gap-2 md:flex-row md:flex-wrap">
        {items.map(({ key, policyId, policyName, text, citation }) => (
          <li key={`${policyId}-${key}`} className="flex min-w-0 items-center gap-3 rounded-md border border-border border-l-4 border-l-primary bg-surface px-3 py-2 md:flex-1 md:basis-72">
            <CalendarClock size={20} aria-hidden="true" className="shrink-0 text-primary" />
            <span className="min-w-0 flex-1">
              <span className="block font-medium">{text}</span>
              <span className="block truncate text-caption text-muted">{policyName}</span>
            </span>
            {citation ? <SourceButton label={`${text} (${policyName})`} citation={citation} /> : null}
          </li>
        ))}
      </ul>
    )

  return (
    <section aria-labelledby="heads-up-heading" aria-busy={pending} className="flex flex-col gap-3">
      <h2 id="heads-up-heading" className="text-h3 font-semibold">
        Heads-up
      </h2>
      {body}
    </section>
  )
}
