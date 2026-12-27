import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { LibraryError, Refreshing } from '@/features/library/LibraryStates'
import { summaryQuery, type PolicyStatus, type SummaryField } from './api'
import { SummaryEmpty, TilesSkeleton } from './SummaryStates'

type Props = { policyId: string; status: PolicyStatus; children: (fields: SummaryField[]) => ReactNode }

/** The summary card's data, in all five states: loading skeleton, error with Retry, empty (still
 * being read, or failed), data, and refetching (the old content stays with a slim bar). */
export default function SummarySurface({ policyId, status, children }: Props) {
  const { data, error, isPending, isFetching, refetch } = useQuery(summaryQuery(policyId))
  const retry = () => void refetch()

  let body
  if (data === undefined && error) body = <LibraryError error={error} onRetry={retry} />
  else if (isPending || data === undefined) body = <TilesSkeleton />
  else {
    const { fields = [] } = data
    body = fields.length === 0 ? <SummaryEmpty status={status} /> : children(fields)
  }

  return (
    <div aria-busy={isPending && !error} className="flex flex-col gap-3">
      <div className="h-0.5">{data !== undefined && isFetching ? <Refreshing label="Updating the summary" /> : null}</div>
      {data !== undefined && error ? <LibraryError error={error} onRetry={retry} /> : null}
      {body}
    </div>
  )
}
