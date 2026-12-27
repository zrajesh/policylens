import { useQueries, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { LibraryError, Refreshing } from '@/features/library/LibraryStates'
import { policiesQuery, summaryQuery, type Policy } from '@/features/policy/api'
import useReadingUpdates from '@/features/policy/useReadingUpdates'
import PrivacyNotice from '@/features/session/PrivacyNotice'
import Page from '@/features/shell/Page'
import AskBar from './AskBar'
import HeadsUpStrip from './HeadsUpStrip'
import HomePolicyCard from './HomePolicyCard'
import { HomeEmpty, PoliciesSkeleton } from './HomeStates'

const NO_POLICIES: Policy[] = []

export function greeting(now: Date): string {
  const hour = now.getHours()
  if (hour < 5 || hour >= 17) return 'Good evening'
  if (hour < 12) return 'Good morning'
  return 'Good afternoon'
}

/** Home (UI_DESIGN.md 5.4): greeting, Ask bar, heads-up strip and policy cards, kept live while
 * policies are read. Recent conversations join with conversations (1.16). */
export default function HomeScreen() {
  const { data, error, isPending, isFetching, refetch } = useQuery(policiesQuery)
  const { items: policies = NO_POLICIES } = data ?? {}
  useReadingUpdates()
  // Read once per visit; heads-ups count whole days, so a stale minute doesn't matter.
  const [today] = useState(() => new Date())
  // Only a ready policy has a summary to read.
  const summaries = useQueries({
    queries: policies.map((policy) => {
      const { id, status } = policy
      return { ...summaryQuery(id), enabled: status === 'ready' }
    }),
  }).map((result, index) => (policies[index]?.status === 'ready' ? result : null))

  let body
  if (data === undefined && error) body = <LibraryError error={error} onRetry={() => void refetch()} />
  else if (isPending) body = <PoliciesSkeleton />
  else if (policies.length === 0) body = <HomeEmpty />
  else
    body = (
      <ul className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
        {policies.map((policy, index) => {
          const { id } = policy
          return <HomePolicyCard key={id} policy={policy} summary={summaries[index] ?? null} today={today} />
        })}
      </ul>
    )

  return (
    <Page title="Home" description={`${greeting(today)}. Ask anything about your policy. Every answer shows the clause it comes from.`}>
      <AskBar policies={policies} />
      {policies.length > 0 ? <HeadsUpStrip policies={policies} summaries={summaries} today={today} /> : null}
      <section aria-labelledby="home-policies-heading" aria-busy={isPending && !error} className="flex flex-col gap-3">
        <h2 id="home-policies-heading" className="text-h3 font-semibold">
          Your policies
        </h2>
        <div className="h-0.5">{data !== undefined && isFetching ? <Refreshing /> : null}</div>
        {data !== undefined && error ? <LibraryError error={error} onRetry={() => void refetch()} /> : null}
        {body}
      </section>
      <PrivacyNotice />
    </Page>
  )
}
