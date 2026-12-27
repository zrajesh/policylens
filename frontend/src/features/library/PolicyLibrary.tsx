import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { documentsQuery, type DocumentList, type DocumentStatus, type LibraryDocument } from './api'
import { LibraryEmpty, LibraryError, LibrarySkeleton, Refreshing } from './LibraryStates'
import PolicyCard from './PolicyCard'
import { byPolicy, finished } from './status'
import useDocumentStream from './useDocumentStream'

/** The policy library (1.11): every policy of the session with its documents and where their reading
 * is, kept live by the status stream. Loading, empty, error with Retry, data and refetching states. */
const NO_DOCUMENTS: LibraryDocument[] = []

export default function PolicyLibrary() {
  const { data, error, isPending, isFetching, refetch } = useQuery(documentsQuery)
  const { items = NO_DOCUMENTS } = data ?? {}
  useDocumentStream(data !== undefined)
  const announcement = useFinishedAnnouncement(data)

  let body
  if (data === undefined && error) body = <LibraryError error={error} onRetry={() => void refetch()} />
  else if (isPending) body = <LibrarySkeleton />
  else if (items.length === 0) body = <LibraryEmpty />
  else
    body = (
      <ul className="flex flex-col gap-3">
        {byPolicy(items).map((group) => (
          <PolicyCard key={group.policyId} group={group} />
        ))}
      </ul>
    )

  return (
    <section aria-labelledby="library-heading" aria-busy={isPending && !error} className="flex flex-col gap-3">
      <h2 id="library-heading" className="text-h3 font-semibold">
        Your library
      </h2>
      <div className="h-0.5">{data !== undefined && isFetching ? <Refreshing /> : null}</div>
      {data !== undefined && error ? <LibraryError error={error} onRetry={() => void refetch()} /> : null}
      {body}
      <p aria-live="polite" className="sr-only">
        {announcement}
      </p>
    </section>
  )
}

// Says when a document finishes reading (ready or failed), once, for screen readers.
function useFinishedAnnouncement(data: DocumentList | undefined) {
  const previous = useRef<Map<string, DocumentStatus> | null>(null)
  const [message, setMessage] = useState('')
  useEffect(() => {
    if (!data) return
    const { items = NO_DOCUMENTS } = data
    if (previous.current) {
      const said = finished(previous.current, items)
      if (said) setMessage(said)
    }
    previous.current = new Map(items.map(({ id, status }) => [id, status]))
  }, [data])
  return message
}
