import type { UseQueryResult } from '@tanstack/react-query'
import type { DocumentList } from '@/features/library/api'
import DocumentRow from '@/features/library/DocumentRow'
import { LibraryError, Refreshing } from '@/features/library/LibraryStates'
import TextLink from '@/features/shell/TextLink'

type Props = { policyId: string; documents: UseQueryResult<DocumentList> }

/** The policy's documents with where their reading is, live (1.11), and Retry for a failed reading. */
export default function PolicyDocuments({ policyId, documents }: Props) {
  const { data, error, isPending, isFetching, refetch } = documents
  if (data === undefined && error) return <LibraryError error={error} onRetry={() => void refetch()} />
  if (isPending || data === undefined)
    return (
      <div>
        <p className="text-small text-muted">Loading documents…</p>
        <span aria-hidden="true" className="skeleton mt-3 h-16 rounded-md" />
      </div>
    )
  const { items = [] } = data
  const mine = items.filter(({ policy_id: id }) => id === policyId)
  if (mine.length === 0)
    return (
      <p className="text-muted">
        This policy has no documents yet. <TextLink to="/policies">Add its PDF</TextLink>
      </p>
    )
  return (
    <div className="flex flex-col gap-3">
      <div className="h-0.5">{isFetching ? <Refreshing label="Updating documents" /> : null}</div>
      {error ? <LibraryError error={error} onRetry={() => void refetch()} /> : null}
      <ul className="flex flex-col gap-3">
        {mine.map((document) => (
          <li key={document.id} className="rounded-md border border-border bg-surface p-4">
            <DocumentRow document={document} />
          </li>
        ))}
      </ul>
    </div>
  )
}
